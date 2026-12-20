"""Live customer queue: upload current customers, rank them, hold some back, act, learn."""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from math import ceil
from typing import Any, Optional

import pandas as pd
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Dataset, Decision, Project, ProjectPrediction, ScoringRun
from app.ml.feature_validation import MAX_BLANK_FRACTION
from app.recommendations.action_catalog import check_conditions
from app.services.decision_service import VALID_INTERVALS, DecisionService
from app.services.lift_service import LiftService
from app.services.project.base import _json_safe
from app.services.project_service import ProjectService

OPEN = ("committed", "checking")
MAX_BULK_COMMIT = 500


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

    def create_run(
        self,
        project_id: str,
        df: pd.DataFrame,
        *,
        name: str,
        id_column: str,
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

        features = list(project.feature_columns or [])
        n_rows = len(df)
        warnings: list[str] = []
        df = self._clean(project, df, features, id_column, value_column, warnings)
        ids = df["_id"].tolist()
        values = self._values(df, value_column, warnings)
        scores, trained = self.projects.score_frame(project, df)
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
        for i, (row, score, plan) in enumerate(
            zip(df[features].to_dict("records"), scores, plans)
        ):
            self.db.add(
                ProjectPrediction(
                    project_id=project.id,
                    scoring_run_id=run.id,
                    model_version=trained.version,
                    entity_id=ids[i],
                    features=_json_safe(row),
                    probability=score.prediction,
                    risk_level=self.projects._get_risk_level(score.prediction),
                    low_confidence=score.low_confidence,
                    shap_values={
                        "_knowa_trust": {
                            "confidence_interval": score.as_interval_dict(),
                            "abstention_reason": score.abstention_reason,
                            "low_confidence": score.low_confidence,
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
        if project.target_column in df.columns and df[project.target_column].notna().any():
            warnings.append(
                f"This file already contains '{project.target_column}'. Use customers whose "
                "outcome isn't known yet. The model may have been trained on these rows."
            )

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
            # Enough that the team still has `capacity` people left after the holdout
            eligible = eligible[: ceil(round(capacity / (1 - holdout_fraction), 6))]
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

    def customers(
        self, run: ScoringRun, *, arm: Optional[str] = None, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        P = ProjectPrediction
        query = self.db.query(P).filter(P.scoring_run_id == run.id)
        if arm:
            query = query.filter(P.arm == arm)
        rows = (
            query.order_by(P.priority_rank)
            .offset(max(0, offset))
            .limit(min(max(1, limit), 200))
            .all()
        )
        project = self.project(run.project_id)
        names = {a["action_code"]: a["action_name"] for a in self.lift.actions(project)}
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
                    "rank": r.priority_rank,
                    "probability": r.probability,
                    "low_confidence": bool(r.low_confidence),
                    "customer_value": r.customer_value,
                    "expected_lift": r.expected_lift,
                    "expected_net_value": r.expected_net_value,
                    "action_code": r.planned_action_code,
                    "action_name": names.get(r.planned_action_code, r.planned_action_code),
                    "arm": r.arm,
                    "carried_over": r.arm in ("treat", "holdout") and not r.newly_randomized,
                    "actual_outcome": r.actual_outcome,
                    "follow_up": follow_ups.get(r.entity_id),
                }
                for r in rows
            ],
        }

    # --------------------------------------------------------------------- act

    def commit(
        self,
        run: ScoringRun,
        *,
        prediction_ids: Optional[list[str]] = None,
        top_n: Optional[int] = None,
        assignee_user_id: Optional[str] = None,
        actor_user_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Open follow-ups for chosen customers, or the next ``top_n`` to contact.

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
        return {"created": len(todo), "skipped": requested - len(todo)}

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

        ledger = DecisionService(self.db, self.org_id)
        follow_ups = (
            self.db.query(Decision.id, Decision.entity_id)
            .filter(
                Decision.project_id == project.id,
                Decision.status.in_(OPEN),
                Decision.prediction_id.isnot(None),
            )
            .all()
        )
        done = [(d, matched[entity]) for d, entity in follow_ups if entity in matched]
        for decision_id, outcome in done:
            ledger.check_in(project.id, decision_id, actual_outcome=outcome, close=True)
        return {
            "matched": len(matched),
            "not_on_list": len(outcomes) - len(matched),
            "unrecognised_values": unrecognised[:10],
            "follow_ups_closed": len(done),
            "run": self.describe(run),
        }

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
