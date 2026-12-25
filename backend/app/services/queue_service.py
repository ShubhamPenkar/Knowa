"""Live customer queue: upload current customers, rank them, hold some back, act, learn."""

from __future__ import annotations

import csv
import io
import os
import random
from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Dataset, Decision, Project, ProjectPrediction, ScoringRun
from app.insights.changes import BIG_RISE, clocks, differences
from app.insights.findings import main_sign, details, outcome_words, reasons, signs
from app.insights.people import guess_name_column, name_parts, names
from app.insights.problems import repeats
from app.ml.feature_validation import MAX_BLANK_FRACTION
from app.recommendations.responses import SPLIT_BY_SIGN, response
from app.recommendations.action_catalog import check_conditions, reason_columns
from app.services.decision_service import VALID_INTERVALS, DecisionService
from app.services.lift_service import LiftService
from app.services.dataset_service import DatasetService
from app.services.project.base import _json_safe
from app.services.project.training import UNSEEN_SCORES
from app.services.project_service import ProjectService

OPEN = ("committed", "checking")
MAX_BULK_COMMIT = 500


NOT_SURE = (
    "Knowa can't tell who to contact from this data yet. More customers, or more details about each one, may help."
)


def assign_arms(order: list[int], holdout_fraction: float, rng: random.Random) -> dict[int, str]:
    """Systematic random split of an ordered list.

    Each customer has exactly ``holdout_fraction`` chance of being held out, and
    neighbours in the list (same action, similar risk) are spread evenly between
    the two groups.
    """
    start = rng.random()
    arms = {}
    for i, key in enumerate(order):
        crossed = int(start + (i + 1) * holdout_fraction) > int(start + i * holdout_fraction)
        arms[key] = "holdout" if crossed else "treat"
    return arms


def guess_id_column(df: pd.DataFrame) -> Optional[str]:
    """A column with a different, non-blank value on every row, preferring ID-like names."""
    ids = [c for c in df.columns if df[c].notna().all() and df[c].is_unique]
    # Two people can share a name, so a name is the last thing to tell customers apart by
    calls = set(name_parts(df, guess_name_column(df)))
    ids = [c for c in ids if c not in calls] or ids
    named = [c for c in ids if any(w in str(c).lower() for w in ("id", "member", "customer", "account", "email"))]
    return (named or ids or [None])[0]


def clean_id(value: Any) -> Optional[str]:
    """Customer IDs as text. A blank cell makes pandas read 1001 as 1001.0, so undo that."""
    if pd.isna(value):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()[:100] or None


class QueueService:
    def __init__(self, db: Session, org_id: str):
        self.db = db
        self.org_id = org_id
        self.projects = ProjectService(db, org_id)
        self.lift = LiftService(db, org_id)

    def project(self, project_id: str) -> Project:
        project = self.projects.get_project(project_id)
        if not project:
            raise LookupError("Project not found")
        return project

    def run(self, project_id: str, run_id: str) -> ScoringRun:
        run = (
            self.db.query(ScoringRun)
            .filter(
                ScoringRun.id == run_id,
                ScoringRun.project_id == project_id,
                ScoringRun.organization_id == self.org_id,
            )
            .first()
        )
        if not run:
            raise LookupError("List not found")
        return run

    # ------------------------------------------------------------------ create

    def create_run_from_first_file(
        self,
        project_id: str,
        *,
        id_column: Optional[str] = None,
        name_column: Optional[str] = None,
        capacity: Optional[int] = None,
        holdout_fraction: float = 0.1,
        outcome_window_days: int = 60,
        user_id: Optional[str] = None,
    ) -> ScoringRun:
        """Rank the people in the file Knowa learned from who haven't left."""
        project = self.project(project_id)
        df = DatasetService(self.db, self.org_id).load_dataframe(project.dataset_id)
        id_column = id_column or guess_id_column(df)
        if not id_column or id_column not in df.columns:
            raise ValueError("Couldn't tell which column identifies each customer. Choose one.")
        return self.create_run(
            project_id,
            df,
            name=f"{'Still with you' if outcome_words(project)['past'] == 'left' else 'From your first file'}, {datetime.utcnow():%d %b %Y}",
            id_column=id_column,
            name_column=name_column,
            value_column=project.value_column if project.value_column in df.columns else None,
            capacity=capacity,
            holdout_fraction=holdout_fraction,
            outcome_window_days=outcome_window_days,
            user_id=user_id,
        )

    def first_file_columns(self, project_id: str) -> dict[str, Any]:
        """What the owner needs to rank from the first file: its columns and an ID guess."""
        project = self.project(project_id)
        df = DatasetService(self.db, self.org_id).load_dataframe(project.dataset_id)
        target = df[project.target_column]
        left = (target.astype(str) == str(project.target_positive_label)) & target.notna()
        return {
            "columns": [c for c in df.columns if c != project.target_column],
            "id_guess": guess_id_column(df),
            "name_guess": guess_name_column(df.drop(columns=[project.target_column])),
            # Someone who paid late once can do it again, so nobody is set aside
            "still_customers": len(df) if repeats(project) else int((~left).sum()),
            "repeats": repeats(project),
        }

    def check_file(self, project_id: str, df: pd.DataFrame) -> dict[str, Any]:
        """What's in a file, so the owner can confirm which column is which."""
        self.project(project_id)
        return {
            "rows": len(df),
            "columns": [str(c) for c in df.columns],
            "sheet": df.attrs.get("sheet"),
            "id_guess": guess_id_column(df),
            "name_guess": guess_name_column(df),
        }

    def create_run(
        self,
        project_id: str,
        df: pd.DataFrame,
        *,
        name: str,
        id_column: str,
        name_column: Optional[str] = None,
        value_column: Optional[str] = None,
        capacity: Optional[int] = None,
        holdout_fraction: float = 0.1,
        outcome_window_days: int = 60,
        user_id: Optional[str] = None,
        seed: Optional[int] = None,
    ) -> ScoringRun:
        project = self.project(project_id)
        if project.problem_type == "regression" or project.outcome_direction != "prevent":
            raise ValueError("Customer lists need a yes/no outcome that you want to prevent")
        if not 0 <= holdout_fraction <= 0.5:
            raise ValueError("The holdout share must be between 0% and 50%")
        if outcome_window_days not in VALID_INTERVALS:
            raise ValueError("The outcome window must be 30, 60 or 90 days")
        if capacity is not None and capacity < 1:
            raise ValueError("Capacity must be at least 1")
        if self.projects.too_unsure_to_rank(project_id):
            raise ValueError(NOT_SURE)

        features = list(project.feature_columns or [])
        n_rows = len(df)
        warnings: list[str] = []
        df = self._clean(project, df, features, id_column, value_column, warnings)
        ids = df["_id"].tolist()
        called = names(df, name_column)
        if name_column and not name_parts(df, name_column):
            warnings.append(f"This file has no '{name_column}' column, so the list shows customer IDs instead of names.")
        values = self._values(df, value_column, warnings)
        scores, trained = self.projects.score_frame(project, df)
        scores = self._unseen(project, trained, df, id_column, scores, warnings)
        plans = self._plan(project, df[features], scores, values)
        if seed is None:
            seed = random.SystemRandom().randrange(2**31)
        arms, fresh = self._split(project.id, ids, plans, capacity, holdout_fraction, seed)
        if not arms and value_column and any(p["code"] and p["priority"] <= 0 for p in plans):
            warnings.append(
                f"Nobody is worth contacting: every action costs more than it would save, going by "
                f"'{value_column}'. If that is a monthly amount, use what a customer is worth over "
                "a year. Otherwise lower the action costs."
            )

        run = ScoringRun(
            organization_id=self.org_id,
            project_id=project.id,
            name=(name or "").strip()[:150] or f"Customers {datetime.utcnow():%d %b %Y}",
            model_version=trained.version,
            n_rows=n_rows,
            n_scored=len(df),
            n_skipped=n_rows - len(df),
            warnings=warnings,
            capacity=capacity,
            holdout_fraction=holdout_fraction,
            outcome_window_days=outcome_window_days,
            seed=seed,
            created_by_user_id=user_id,
        )
        self.db.add(run)
        self.db.flush()

        ranked = sorted(range(len(df)), key=lambda i: plans[i]["priority"], reverse=True)
        rank_of = {i: r for r, i in enumerate(ranked, start=1)}
        before = df["_before"].tolist() if "_before" in df.columns else [False] * len(df)
        for i, (row, score, plan) in enumerate(
            zip(df[features].to_dict("records"), scores, plans)
        ):
            self.db.add(
                ProjectPrediction(
                    project_id=project.id,
                    scoring_run_id=run.id,
                    model_version=trained.version,
                    entity_id=ids[i],
                    entity_name=called[i],
                    features=_json_safe(row),
                    probability=score.prediction,
                    risk_level=self.projects._get_risk_level(score.prediction),
                    low_confidence=score.low_confidence,
                    shap_values={
                        "_knowa_trust": {
                            "confidence_interval": score.as_interval_dict(),
                            "abstention_reason": score.abstention_reason,
                            "low_confidence": score.low_confidence,
                            "happened_before": bool(before[i]),
                        }
                    },
                    customer_value=values[i],
                    planned_action_code=plan["code"],
                    expected_lift=plan["lift"],
                    expected_net_value=plan["net"],
                    priority_rank=rank_of[i],
                    arm=arms.get(i, "none"),
                    newly_randomized=i in fresh,
                )
            )
        if value_column:
            project.value_column = value_column
        self.db.commit()
        self.db.refresh(run)
        return run

    @staticmethod
    def _clean(
        project: Project,
        df: pd.DataFrame,
        features: list[str],
        id_column: str,
        value_column: Optional[str],
        warnings: list[str],
    ) -> pd.DataFrame:
        """Drop unusable rows, saying how many and why."""
        limit = get_settings().max_scoring_rows
        if len(df) > limit:
            raise ValueError(f"The file has {len(df):,} rows. The limit is {limit:,}")
        needed = [id_column, *features, *([value_column] if value_column else [])]
        absent = [c for c in needed if c not in df.columns]
        if absent:
            raise ValueError(f"The file is missing these columns: {', '.join(absent)}")
        if project.target_column in df.columns:
            # The same file the model learned from works: people who already left are
            # set aside, and what's predicted is never an input
            left = df[project.target_column].astype(str) == str(project.target_positive_label)
            left &= df[project.target_column].notna()
            past = outcome_words(project)["past"]
            if repeats(project):
                df = df.assign(_before=left)
                left[:] = False
                if df["_before"].any():
                    warnings.append(
                        f"{int(df['_before'].sum()):,} of these customers {past} before. Your file can't show "
                        "if it happens again, so record that for them yourself."
                    )
            elif left.any():
                warnings.append(
                    f"{int(left.sum()):,} customers in this file already {past}, so they aren't on the list."
                )
            df = df[~left].drop(columns=[project.target_column]).reset_index(drop=True)
            if df.empty:
                raise ValueError(f"Everyone in this file has already {past}")

        df = df.assign(_id=df[id_column].map(clean_id))
        blank_id = df["_id"].isna()
        repeated = df["_id"].duplicated() & ~blank_id
        sparse = (df[features].isna().mean(axis=1) > MAX_BLANK_FRACTION) & ~blank_id & ~repeated
        for mask, reason in (
            (blank_id, "had no customer ID"),
            (repeated, "repeated a customer ID, so only the first was kept"),
            (sparse, "had more than half of their fields blank"),
        ):
            if mask.any():
                warnings.append(f"{int(mask.sum())} row(s) {reason}.")
        df = df[~(blank_id | repeated | sparse)].reset_index(drop=True)
        if df.empty:
            raise ValueError("No usable rows were found in the file")
        return df

    def _unseen(
        self,
        project: Project,
        trained: Any,
        df: pd.DataFrame,
        id_column: str,
        scores: list[Any],
        warnings: list[str],
    ) -> list[Any]:
        """Honest scores for customers the model learned from.

        A customer who was in the training file was learned as someone who stayed, so
        the final model rates them too safe. Training kept, for each such row, a score
        from models that never saw it; those replace the final model's.
        """
        from app.ml.model_loader import load_routed_model

        learned = DatasetService(self.db, self.org_id).load_dataframe(project.dataset_id)
        if id_column not in learned.columns:
            return scores
        learned = learned[learned[project.target_column].notna()].reset_index(drop=True)
        learned_ids = learned[id_column].map(clean_id)
        path = os.path.join(trained.model_path, UNSEEN_SCORES)
        model = load_routed_model(trained.model_path, problem_type=project.problem_type)
        if not os.path.exists(path) or not hasattr(model, "uncertainty_from_outputs"):
            shared = int(df["_id"].isin(set(learned_ids.dropna())).sum())
            if shared:
                warnings.append(
                    f"{shared:,} of these customers were also in the data Knowa learned from, as "
                    "customers who stayed, so their risk may look lower than it is. Train Knowa "
                    "again to fix this."
                )
            return scores

        saved = pd.read_parquet(path)
        keys = learned_ids.iloc[saved["row"].to_numpy()].reset_index(drop=True)
        outputs = saved.drop(columns="row").to_numpy()
        # A repeated ID can't say which training row it was, so it keeps its normal score
        usable = keys.notna() & ~keys.duplicated(keep=False)
        lookup = {k: i for i, k in keys[usable].items()}
        hits = [(pos, lookup[x]) for pos, x in enumerate(df["_id"]) if x in lookup]
        if hits:
            kept = self._moved(
                project,
                trained,
                model,
                outputs[[j for _, j in hits]],
                then=learned.iloc[saved["row"].to_numpy()[[j for _, j in hits]]],
                now=df.iloc[[pos for pos, _ in hits]],
            )
            fresh = model.uncertainty_from_outputs(kept)
            scores = list(scores)
            for (pos, _), u in zip(hits, fresh):
                scores[pos] = u
        return scores

    @staticmethod
    def _moved(project, trained, model, kept, *, then: pd.DataFrame, now: pd.DataFrame):
        """Bring a kept score up to date when the customer's details have changed since.

        The kept score belongs to their details at training. It moves by as much as the
        final model says the change matters, and never past what that model says now.
        """
        from app.ml.pipelines.feature_pipeline import FeatureTransformer

        if not os.path.exists(os.path.join(trained.model_path, "feature_transformer.joblib")):
            return kept
        transformer = FeatureTransformer()
        transformer.load(trained.model_path)
        columns = list(project.feature_columns or [])

        def outputs(rows):
            return model._base_outputs(model.models, transformer.transform(rows[columns].reset_index(drop=True)))

        old, new = outputs(then), outputs(now)
        moved = kept + (new - old)
        return np.where(
            new >= old,
            np.minimum(moved, np.maximum(kept, new)),
            np.maximum(moved, np.minimum(kept, new)),
        )

    @staticmethod
    def _values(
        df: pd.DataFrame, column: Optional[str], warnings: list[str]
    ) -> list[Optional[float]]:
        if not column:
            return [None] * len(df)
        cleaned = df[column].astype(str).str.replace(r"[^0-9.\-]", "", regex=True)
        values = pd.to_numeric(cleaned, errors="coerce")
        values = values.where(values >= 0)
        gaps = int(values.isna().sum())
        if gaps == len(values):
            raise ValueError(f"'{column}' has no usable amounts")
        if gaps:
            warnings.append(f"{gaps} customer(s) had no usable value, so the median was used.")
        return [float(v) for v in values.fillna(values.median())]

    def _plan(
        self,
        project: Project,
        rows: pd.DataFrame,
        scores: list[Any],
        values: list[Optional[float]],
    ) -> list[dict[str, Any]]:
        """Pick each customer's best action before anyone is assigned to a group."""
        actions = self.lift.actions(project)
        plans = []
        for row, score, value in zip(rows.to_dict("records"), scores, values):
            row = {k: (None if pd.isna(v) else v) for k, v in row.items()}
            best = {"code": None, "lift": 0.0, "net": None, "priority": float("-inf")}
            for a in actions:
                applies, _ = check_conditions(a["action"], row, score.prediction)
                if not applies:
                    continue
                lift = score.prediction * a["expected_reduction"]
                # Without customer values there is no money to compare, so rank by effect
                net = None if value is None else lift * value - a["unit_cost"]
                priority = lift if net is None else net
                if priority > best["priority"]:
                    best = {
                        "code": a["action_code"],
                        "lift": lift,
                        "net": net,
                        "priority": priority,
                    }
            plans.append(best)
        return plans

    def _split(
        self,
        project_id: str,
        ids: list[str],
        plans: list[dict[str, Any]],
        capacity: Optional[int],
        holdout_fraction: float,
        seed: int,
    ) -> tuple[dict[int, str], set[int]]:
        """Choose who is worth contacting, then flip coins among them."""
        carried = self._open_assignments(project_id)
        busy = self._busy_customers(project_id)
        arms: dict[int, str] = {}
        eligible = []
        for i, entity in enumerate(ids):
            if entity in carried:
                # Still being measured from an earlier list: never flip the coin twice
                arms[i], plans[i]["code"] = carried[entity]
            elif entity not in busy and plans[i]["code"] and plans[i]["priority"] > 0:
                eligible.append(i)
        eligible.sort(key=lambda i: plans[i]["priority"], reverse=True)
        if capacity is not None:
            # People still waiting from an earlier list use up places first, so a weekly
            # list never grows. Then enough that about that many are left after the holdout.
            waiting = sum(1 for i, arm in arms.items() if arm == "treat" and ids[i] not in busy)
            places = max(0, capacity - waiting)
            eligible = eligible[: int(round(places / (1 - holdout_fraction), 6))]
        eligible.sort(key=lambda i: (plans[i]["code"], plans[i]["lift"]))
        arms.update(assign_arms(eligible, holdout_fraction, random.Random(seed)))
        return arms, set(eligible)

    def _open_assignments(self, project_id: str) -> dict[str, tuple[str, str]]:
        """Customers whose outcome window from an earlier list is still running."""
        P, now = ProjectPrediction, datetime.utcnow()
        rows = (
            self.db.query(
                P.entity_id,
                P.arm,
                P.planned_action_code,
                ScoringRun.created_at,
                ScoringRun.outcome_window_days,
            )
            .join(ScoringRun, ScoringRun.id == P.scoring_run_id)
            .filter(
                P.project_id == project_id,
                P.newly_randomized.is_(True),
                P.actual_outcome.is_(None),
            )
        )
        return {
            entity: (arm, code)
            for entity, arm, code, created, days in rows
            if created + timedelta(days=days) > now
        }

    def _busy_customers(self, project_id: str) -> set[str]:
        """Customers someone is already following up with."""
        rows = self.db.query(Decision.entity_id).filter(
            Decision.project_id == project_id, Decision.status.in_(OPEN)
        )
        return {entity for (entity,) in rows}

    # -------------------------------------------------------------------- read

    def list_runs(self, project_id: str) -> list[dict[str, Any]]:
        self.project(project_id)
        runs = (
            self.db.query(ScoringRun)
            .filter(
                ScoringRun.project_id == project_id, ScoringRun.organization_id == self.org_id
            )
            .order_by(ScoringRun.created_at.desc())
            .limit(50)
        )
        return [self.describe(r) for r in runs]

    def describe(self, run: ScoringRun) -> dict[str, Any]:
        P = ProjectPrediction
        groups = {arm: {"customers": 0, "outcomes": 0} for arm in ("treat", "holdout", "none")}
        for arm, n, known in (
            self.db.query(P.arm, func.count(P.id), func.count(P.actual_outcome))
            .filter(P.scoring_run_id == run.id)
            .group_by(P.arm)
        ):
            groups[arm] = {"customers": n, "outcomes": known}
        acted = (
            self.db.query(func.count(func.distinct(Decision.prediction_id)))
            .join(P, P.id == Decision.prediction_id)
            .filter(P.scoring_run_id == run.id, Decision.status != "cancelled")
            .scalar()
        )
        ends = run.created_at + timedelta(days=run.outcome_window_days)
        return {
            "id": run.id,
            "name": run.name,
            "model_version": run.model_version,
            "n_rows": run.n_rows,
            "n_scored": run.n_scored,
            "n_skipped": run.n_skipped,
            "warnings": run.warnings or [],
            "capacity": run.capacity,
            "holdout_fraction": run.holdout_fraction,
            "outcome_window_days": run.outcome_window_days,
            "created_at": run.created_at.isoformat(),
            "window_ends_at": ends.isoformat(),
            "window_closed": ends <= datetime.utcnow(),
            "groups": groups,
            "acted_on": acted,
        }

    def _not_started(self, run: ScoringRun) -> list[Any]:
        """Conditions for people to contact whom nobody has started on."""
        P, D = ProjectPrediction, Decision
        started = self.db.query(D.id).filter(
            D.project_id == run.project_id,
            or_(
                and_(D.entity_id == P.entity_id, D.status.in_(OPEN)),
                and_(D.prediction_id == P.id, D.status != "cancelled"),
            ),
        )
        return [P.arm == "treat", P.actual_outcome.is_(None), ~started.exists()]

    def groups(self, run: ScoringRun) -> list[dict[str, Any]]:
        """The people still to contact, grouped by the response that suits them.

        A response that has to fit the person is split by the main warning sign people
        share, so one message can suit each part. The group with the most urgent person
        comes first.
        """
        project = self.project(run.project_id)
        actions = {a["action_code"]: a["action"] for a in self.lift.actions(project)}
        found: dict[str, dict[str, Any]] = {}
        for _, code, finding in self._sorted_out(run, project):
            key = self._group_key(code, finding)
            if key in found:
                found[key]["left"] += 1
                continue
            action, r = actions.get(code), response(code, project.target_description)
            found[key] = {
                "key": key,
                "action_code": code,
                "action_name": action.name if action else code,
                "shared": f"{finding['label']}: {finding['highest']['text']}" if finding else None,
                "how": r.how or (action.description if action else None),
                "together": r.together or finding is not None,
                "message": r.message,
                "left": 1,
            }
        return list(found.values())

    def _sorted_out(self, run: ScoringRun, project: Project):
        """Everyone not started, most urgent first: id, response, and the sign that splits it."""
        P = ProjectPrediction
        rows = self.db.query(P.id, P.planned_action_code).filter(
            P.scoring_run_id == run.id, *self._not_started(run)
        )
        findings = self._findings(project)
        features = dict(
            self.db.query(P.id, P.features).filter(
                P.scoring_run_id == run.id,
                P.planned_action_code.in_(SPLIT_BY_SIGN),
                *self._not_started(run),
            )
        )
        for pid, code in rows.order_by(P.priority_rank):
            yield pid, code, main_sign(features[pid], findings) if pid in features else None

    @staticmethod
    def _group_key(code: str, finding: Optional[dict[str, Any]]) -> str:
        return f"{code}:{finding['column']}" if finding else code

    def _in_response_group(self, run: ScoringRun, key: str):
        """A condition for the people still waiting in one group."""
        P = ProjectPrediction
        code = key.split(":", 1)[0]
        if code not in SPLIT_BY_SIGN:
            return P.planned_action_code == key
        project = self.project(run.project_id)
        return P.id.in_(
            [pid for pid, c, f in self._sorted_out(run, project) if self._group_key(c, f) == key]
        )

    def customers(
        self,
        run: ScoringRun,
        *,
        arm: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        todo: bool = False,
        search: Optional[str] = None,
        group: Optional[str] = None,
    ) -> dict[str, Any]:
        """One page of a list. ``todo`` keeps only people to contact whom nobody has started on."""
        P = ProjectPrediction
        query = self.db.query(P).filter(P.scoring_run_id == run.id)
        if arm:
            query = query.filter(P.arm == arm)
        if todo:
            query = query.filter(*self._not_started(run))
        if group:
            query = query.filter(self._in_response_group(run, group))
        if search and search.strip():
            words = search.strip()
            query = query.filter(
                or_(P.entity_id.icontains(words, autoescape=True), P.entity_name.icontains(words, autoescape=True))
            )
        rows = (
            query.order_by(P.priority_rank)
            .offset(max(0, offset))
            .limit(min(max(1, limit), 200))
            .all()
        )
        project = self.project(run.project_id)
        actions = {a["action_code"]: a["action"] for a in self.lift.actions(project)}
        names = {code: a.name for code, a in actions.items()}
        findings = self._findings(project)
        again = [f"{outcome_words(project)['past'].capitalize()} before"]
        follow_ups = {
            d.entity_id: {"id": d.id, "status": d.status, "assignee_user_id": d.assignee_user_id}
            for d in self.db.query(Decision).filter(
                Decision.project_id == run.project_id,
                Decision.entity_id.in_([r.entity_id for r in rows]),
                Decision.status.in_(OPEN),
            )
        }
        return {
            "total": query.count(),
            "customers": [
                {
                    "prediction_id": r.id,
                    "entity_id": r.entity_id,
                    "entity_name": r.entity_name,
                    "rank": r.priority_rank,
                    "probability": r.probability,
                    "signs": (again if self._before(r) else [])
                    + signs(
                        r.features,
                        findings,
                        first=self._behind_advice(actions.get(r.planned_action_code), r),
                    ),
                    "low_confidence": bool(r.low_confidence),
                    "customer_value": r.customer_value,
                    "expected_lift": r.expected_lift,
                    "expected_net_value": r.expected_net_value,
                    "action_code": r.planned_action_code,
                    "action_name": names.get(r.planned_action_code, r.planned_action_code),
                    "action_description": getattr(actions.get(r.planned_action_code), "description", None),
                    "arm": r.arm,
                    "carried_over": r.arm in ("treat", "holdout") and not r.newly_randomized,
                    "actual_outcome": r.actual_outcome,
                    "follow_up": follow_ups.get(r.entity_id),
                }
                for r in rows
            ],
        }

    @staticmethod
    def _before(row: ProjectPrediction) -> bool:
        return bool(((row.shap_values or {}).get("_knowa_trust") or {}).get("happened_before"))

    def getting_worse(self, project_id: str, limit: int = 20) -> dict[str, Any]:
        """Customers whose risk rose a lot since the list before, and what is different.

        People left alone for comparison are not named: contacting them would spoil it.
        """
        project = self.project(project_id)
        P = ProjectPrediction
        runs = (
            self.db.query(ScoringRun)
            .filter(ScoringRun.project_id == project.id)
            .order_by(ScoringRun.created_at.desc())
            .limit(2)
            .all()
        )
        nothing = {"total": 0, "since": None, "customers": []}
        # A retrained model scores differently, which isn't a change in the customer
        if len(runs) < 2 or runs[0].model_version != runs[1].model_version:
            return nothing
        now, then = (
            {
                e: (pid, p, arm, known)
                for pid, e, p, arm, known in self.db.query(
                    P.id, P.entity_id, P.probability, P.arm, P.actual_outcome
                ).filter(P.scoring_run_id == run.id)
            }
            for run in runs
        )
        both = [e for e in now if e in then]
        rose = [
            e
            for e in both
            if now[e][1] - then[e][1] >= BIG_RISE and now[e][2] != "holdout" and not now[e][3]
        ]
        rose.sort(key=lambda e: then[e][1] - now[e][1])
        rose = rose[:200]
        if not rose:
            return {**nothing, "since": runs[1].created_at.isoformat()}

        wanted = [*rose, *both[:200]]
        ids = {x[e][0] for e in wanted for x in (now, then)}
        ids = list(ids)
        details_of, name_of = {}, {}
        for i in range(0, len(ids), 400):
            for pid, features, called in self.db.query(P.id, P.features, P.entity_name).filter(
                P.id.in_(ids[i : i + 400])
            ):
                details_of[pid], name_of[pid] = features, called
        pair = lambda e: (details_of[then[e][0]] or {}, details_of[now[e][0]] or {})  # noqa: E731
        skip = clocks([pair(e) for e in both[:200]])
        first = [f["column"] for f in self._findings(project)]
        out = []
        for e in rose:
            changed = differences(*pair(e), first=first, skip=skip)
            if changed:
                out.append(
                    {
                        "prediction_id": now[e][0],
                        "entity_id": e,
                        "entity_name": name_of[now[e][0]],
                        "before": then[e][1],
                        "now": now[e][1],
                        "changed": changed[:2],
                    }
                )
        return {
            "total": len(out),
            "since": runs[1].created_at.isoformat(),
            "customers": out[:limit],
        }

    def track_record(self, project_id: str) -> Optional[dict[str, Any]]:
        """Did the people we ranked riskiest really do it? From the latest finished list.

        Only customers nobody contacted count, since contacting someone can change what
        they do. None until enough is known to say anything.
        """
        project = self.project(project_id)
        P = ProjectPrediction
        contacted = {
            e
            for (e,) in self.db.query(Decision.entity_id).filter(
                Decision.project_id == project.id, Decision.status != "cancelled"
            )
        }
        runs = (
            self.db.query(ScoringRun)
            .filter(ScoringRun.project_id == project.id)
            .order_by(ScoringRun.created_at.desc())
            .limit(30)
        )
        for run in runs:
            if run.created_at + timedelta(days=run.outcome_window_days) > datetime.utcnow():
                continue
            rows = [
                r
                for r in self.db.query(P.entity_id, P.probability, P.actual_outcome, P.shap_values).filter(
                    P.scoring_run_id == run.id
                )
                if r.entity_id not in contacted and not self._before(r)
            ]
            known = [r for r in rows if r.actual_outcome in ("positive", "negative")]
            happened = sum(r.actual_outcome == "positive" for r in known)
            # Leaving is often recorded before staying is, so a half-filled list would mislead
            if len(known) < 50 or happened < 5 or len(known) < 0.8 * len(rows):
                continue
            known.sort(key=lambda r: r.probability, reverse=True)
            n = len(known) // 5
            top = sum(r.actual_outcome == "positive" for r in known[:n]) / n
            rest = (happened - top * n) / (len(known) - n)
            rate = happened / len(known)
            error = (rate * (1 - rate) * (1 / n + 1 / (len(known) - n))) ** 0.5
            if 0 <= top - rest <= 2 * error:
                return None  # could be luck, so there is nothing to say yet
            return {
                "list": run.name,
                "made_on": run.created_at.isoformat(),
                "customers": len(known),
                "riskiest": top,
                "rest": rest,
                "verdict": "right" if top > rest else "wrong",
            }
        return None

    def export_to_contact(self, run: ScoringRun, group: Optional[str] = None) -> str:
        """The people to contact as a CSV, to print or load into another tool.

        With a group, only the people in it who are still waiting.
        """
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["Customer", "Name", "Chance in 100", "Warning signs", "What to do", "Status"])
        offset = 0
        while True:
            page = self.customers(
                run, arm="treat", limit=200, offset=offset, group=group, todo=bool(group)
            )["customers"]
            for c in page:
                status = "Done" if c["actual_outcome"] else "Started" if c["follow_up"] else "Not started"
                cells = [c["entity_id"], c["entity_name"], round(c["probability"] * 100), "; ".join(c["signs"]), c["action_name"], status]
                # A cell starting with one of these would run as a formula in Excel
                writer.writerow([f"'{x}" if isinstance(x, str) and x[:1] in "=+-@\t\r" and x else x for x in cells])
            if len(page) < 200:
                return out.getvalue()
            offset += 200

    def _findings(self, project: Project) -> list[dict[str, Any]]:
        trained = self.projects.get_active_model(project.id)
        return ((trained.evaluation if trained else None) or {}).get("findings") or []

    @staticmethod
    def _behind_advice(action, row: ProjectPrediction) -> list[str]:
        return reason_columns(action, row.features or {}) if action else []

    def customer(self, project_id: str, prediction_id: str) -> dict[str, Any]:
        """One customer: how likely, why, what to do, and where the follow-up stands."""
        project = self.project(project_id)
        r = (
            self.db.query(ProjectPrediction)
            .filter(
                ProjectPrediction.id == prediction_id,
                ProjectPrediction.project_id == project.id,
            )
            .first()
        )
        if not r:
            raise LookupError("Customer not found")
        follow_up = (
            self.db.query(Decision)
            .filter(Decision.project_id == project.id, Decision.prediction_id == r.id)
            .order_by(Decision.committed_at.desc())
            .first()
        )
        actions = {a["action_code"]: a["action"] for a in self.lift.actions(project)}
        action = actions.get(follow_up.action_code if follow_up else r.planned_action_code)
        return {
            "prediction_id": r.id,
            "entity_id": r.entity_id,
            "entity_name": r.entity_name,
            "project_id": project.id,
            "list_id": r.scoring_run_id,
            "words": outcome_words(project),
            "probability": r.probability,
            "low_confidence": bool(r.low_confidence),
            "happened_before": self._before(r),
            "arm": r.arm,
            "customer_value": r.customer_value,
            "reasons": reasons(
                r.features, self._findings(project), first=self._behind_advice(action, r)
            ),
            "details": details(r.features),
            "action": {"name": action.name, "description": action.description} if action else None,
            "actual_outcome": r.actual_outcome,
            "follow_up": follow_up
            and {
                "id": follow_up.id,
                "open": follow_up.status in OPEN,
                "check_back": follow_up.recheck_at.isoformat() if follow_up.recheck_at else None,
                "assignee_user_id": follow_up.assignee_user_id,
                "notes": follow_up.outcome_notes,
            },
        }

    # --------------------------------------------------------------------- act

    def commit(
        self,
        run: ScoringRun,
        *,
        prediction_ids: Optional[list[str]] = None,
        top_n: Optional[int] = None,
        group: Optional[str] = None,
        assignee_user_id: Optional[str] = None,
        actor_user_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Open follow-ups for chosen customers, a whole response group, or the next ``top_n``.

        Holdout customers are never included here.
        """
        P = ProjectPrediction
        query = self.db.query(P).filter(
            P.scoring_run_id == run.id, P.arm == "treat", P.actual_outcome.is_(None)
        )
        if prediction_ids is not None:
            if len(prediction_ids) > MAX_BULK_COMMIT:
                raise ValueError(f"Choose at most {MAX_BULK_COMMIT} customers at a time")
            query = query.filter(P.id.in_(prediction_ids))
        if group:
            query = query.filter(self._in_response_group(run, group), *self._not_started(run))
        busy = self._busy_customers(run.project_id)
        todo = [r for r in query.order_by(P.priority_rank) if r.entity_id not in busy]
        todo = todo[: min(top_n or MAX_BULK_COMMIT, MAX_BULK_COMMIT)]

        ledger = DecisionService(self.db, self.org_id)
        for r in todo:
            ledger.create_from_case(
                run.project_id,
                action_code=r.planned_action_code,
                prediction_id=r.id,
                expected_lift=-(r.expected_lift or 0.0),
                recheck_interval_days=run.outcome_window_days,
                assignee_user_id=assignee_user_id,
                actor_user_id=actor_user_id,
            )
        requested = len(prediction_ids) if prediction_ids is not None else len(todo)
        return {
            "created": len(todo),
            "skipped": requested - len(todo),
            "prediction_ids": [r.id for r in todo],
        }

    def undo_commit(
        self, run: ScoringRun, prediction_ids: list[str], *, actor_user_id: Optional[str] = None
    ) -> dict[str, int]:
        """Put people back on the list. Anyone with notes or a result since then stays put."""
        D = Decision
        fresh = (
            self.db.query(D.id)
            .join(ProjectPrediction, ProjectPrediction.id == D.prediction_id)
            .filter(
                D.project_id == run.project_id,
                ProjectPrediction.scoring_run_id == run.id,
                D.prediction_id.in_(prediction_ids[:MAX_BULK_COMMIT]),
                D.status == "committed",
                func.coalesce(D.checkin_count, 0) == 0,
            )
            .all()
        )
        ledger = DecisionService(self.db, self.org_id)
        for (decision_id,) in fresh:
            ledger.undo(run.project_id, decision_id, actor_user_id=actor_user_id)
        return {"undone": len(fresh), "kept": len(set(prediction_ids)) - len(fresh)}

    # ---------------------------------------------------------------- outcomes

    def record_outcomes(
        self, run: ScoringRun, df: pd.DataFrame, *, id_column: str, outcome_column: str
    ) -> dict[str, Any]:
        """Log what happened to everyone on the list, including the holdout."""
        for column in (id_column, outcome_column):
            if column not in df.columns:
                raise ValueError(f"The file has no '{column}' column")
        project = self.project(run.project_id)

        raw = df[outcome_column].map(clean_id)
        labels = {value: self._label(project, value) for value in raw.dropna().unique()}
        unrecognised = sorted(v for v, label in labels.items() if label is None)
        if not {"positive", "negative"} & set(labels.values()):
            raise ValueError(
                f"None of the values in '{outcome_column}' were understood: "
                f"{', '.join(unrecognised[:5]) or 'the column is empty'}. "
                f"Use '{project.target_positive_label}' for customers it happened to, "
                "or Yes and No."
            )
        outcomes = {
            clean_id(entity): labels[value]
            for entity, value in zip(df[id_column], raw)
            if value is not None and labels.get(value) in ("positive", "negative")
        }
        outcomes.pop(None, None)

        P, now = ProjectPrediction, datetime.utcnow()
        on_list = {r.entity_id: r for r in self.db.query(P).filter(P.scoring_run_id == run.id)}
        matched = {e: o for e, o in outcomes.items() if e in on_list}
        # The same customer may still be open on an earlier list
        earlier = self.db.query(P).filter(
            P.project_id == project.id,
            P.scoring_run_id.isnot(None),
            P.scoring_run_id != run.id,
            P.created_at <= run.created_at,
            P.actual_outcome.is_(None),
        )
        for r in [*on_list.values(), *earlier]:
            if r.entity_id in matched:
                r.actual_outcome = matched[r.entity_id]
                r.feedback_date = now
        self.db.commit()
        return {
            "matched": len(matched),
            "not_on_list": len(outcomes) - len(matched),
            "unrecognised_values": unrecognised[:10],
            "follow_ups_closed": self.close_follow_ups(project.id, matched),
            "run": self.describe(run),
        }

    def close_follow_ups(self, project_id: str, outcomes: dict[str, str]) -> int:
        """Close open follow-ups for customers whose outcome is now known."""
        ledger = DecisionService(self.db, self.org_id)
        follow_ups = (
            self.db.query(Decision.id, Decision.entity_id)
            .filter(
                Decision.project_id == project_id,
                Decision.status.in_(OPEN),
                Decision.prediction_id.isnot(None),
            )
            .all()
        )
        done = [(d, outcomes[entity]) for d, entity in follow_ups if entity in outcomes]
        for decision_id, outcome in done:
            ledger.check_in(project_id, decision_id, actual_outcome=outcome, close=True)
        return len(done)

    def _label(self, project: Project, raw: str) -> Optional[str]:
        norm = self.projects._normalize_outcome(raw, project, is_regression=False)
        if norm:
            return norm["stored"]
        # The other values of the training target mean "it didn't happen"
        dataset = self.db.get(Dataset, project.dataset_id)
        for column in (dataset.columns if dataset else None) or []:
            if column.get("name") == project.target_column:
                if raw in (column.get("categories") or column.get("sample_values") or []):
                    return "negative"
        return None
