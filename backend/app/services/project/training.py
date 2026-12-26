"""Model training, challenger evaluation and held-out checks."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss
from sklearn.model_selection import train_test_split
from sqlalchemy import or_

from app.insights.people import personal_columns
from app.db.models import Project, TrainedModel
from app.ml.dataset_profiler import (
    ProfilingError,
    apply_feature_exclusions,
    profile_dataframe,
)
from app.insights.findings import find, outcome_words
from app.insights.problems import repeats
from app.ml.giveaway import as_numbers, giveaway_columns
from app.ml.sensitive import group_report, sensitive_columns
from app.ml.threshold_tuning import (
    get_decision_threshold,
    set_decision_threshold_meta,
    threshold_metrics,
    tune_decision_threshold,
)
from app.services.dataset_service import DatasetService
from app.services.project.base import ProjectServiceBase, _json_safe, settings

logger = logging.getLogger(__name__)

SURE = 1.645  # 95% sure the model beats quoting the average

# Out-of-fold model outputs for the rows the model trained on
UNSEEN_SCORES = "unseen_scores.parquet"

# A training run older than this was interrupted, so it no longer blocks a new one
STALE_TRAINING = timedelta(hours=1)


class TrainingInProgress(ValueError):
    """Another training run is already working on this project."""


@dataclass
class Candidate:
    """A fitted model that has not been saved or activated."""

    model: Any
    transformer: Any
    routing: Any
    feature_columns: list[str]
    feature_config: dict[str, Any]
    metrics: dict[str, Any]
    evaluation: dict[str, Any]
    X_train: pd.DataFrame
    y_train: pd.Series
    X_calib: pd.DataFrame
    test_rows: pd.DataFrame
    y_test: pd.Series
    seconds: float
    train_rows: Optional[list[int]] = None

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        frame = self.transformer.transform(rows.reindex(columns=self.feature_columns))
        return np.asarray(self.model.predict_proba(frame), dtype=float).ravel()


class TrainingMixin(ProjectServiceBase):
    def train_model(self, project_id: str) -> TrainedModel:
        """Train on the project's dataset and make the result the live model."""
        project = self.get_project(project_id)
        if not project:
            raise ValueError("Project not found")
        self._claim_training(project)
        try:
            candidate = self._fit_candidate(project)
            trained = self._save_candidate(project, candidate)
            self._activate(project, candidate, trained)
            self.db.commit()
            self.db.refresh(trained)
            return trained
        except Exception as exc:
            self.db.rollback()
            # A failed refresh must not take a working model offline
            project.status = "ready" if self.get_active_model(project_id) else "error"
            self.db.commit()
            if isinstance(exc, ProfilingError):
                raise
            logger.exception("Training failed for project %s", project_id)
            raise ValueError(f"Training failed: {exc}") from exc

    def _claim_training(self, project: Project) -> None:
        """Mark the project as training, or refuse if it already is."""
        now = datetime.utcnow()
        # One conditional UPDATE, so two simultaneous requests can't both start
        claimed = (
            self.db.query(Project)
            .filter(
                Project.id == project.id,
                or_(Project.status != "training", Project.updated_at < now - STALE_TRAINING),
            )
            .update({"status": "training", "updated_at": now}, synchronize_session=False)
        )
        self.db.commit()
        if not claimed:
            raise TrainingInProgress("This project is already being trained")
        self.db.refresh(project)

    # ------------------------------------------------------------------ fitting

    def _encode_target(self, project: Project, raw: pd.Series) -> pd.Series:
        """Numeric target, with rows whose outcome is missing already removed."""
        if project.problem_type == "regression":
            return pd.to_numeric(raw, errors="coerce")

        values = raw.astype(str)
        present = sorted(values.unique().tolist())
        positive = str(project.target_positive_label)
        if len(present) < 2:
            raise ProfilingError(
                f"Target column '{project.target_column}' must contain at least two classes. "
                f"Found: {present}",
                code="target_single_class",
                present_target_values=present,
            )
        if positive not in present:
            raise ProfilingError(
                f"Positive label '{positive}' does not appear in target column "
                f"'{project.target_column}'. Found values: {present}. "
                "Set target_positive_label to a value that exists in the data, then retrain.",
                code="positive_label_not_in_data",
                present_target_values=present,
                blocking_issues=[
                    {
                        "code": "positive_label_not_in_data",
                        "positive_label": positive,
                        "present_target_values": present,
                    }
                ],
            )
        y = (values == positive).astype(int)
        if y.value_counts().min() < 5:
            raise ValueError(
                "Training needs at least 5 examples of each outcome. "
                f"Found: {y.value_counts().to_dict()}"
            )
        return y

    def _split(self, project: Project, df: pd.DataFrame, y: pd.Series):
        """Row labels for train, calibration and test.

        With a time column the model is tested on the newest rows, which is how it
        will be used. Otherwise rows are split at random.
        """
        if project.time_column and project.time_column in df.columns:
            when = pd.to_datetime(df[project.time_column], errors="coerce", format="mixed")
            if when.notna().mean() < 0.95:
                raise ValueError(
                    f"'{project.time_column}' has too many values that aren't dates to split by time"
                )
            order = when.sort_values(kind="stable", na_position="first").index
            n_test = max(1, int(len(order) * settings.test_size))
            n_calib = max(1, int(len(order) * settings.calib_size))
            return order[: -n_test - n_calib], order[-n_test - n_calib : -n_test], order[-n_test:]

        stratify = y if project.problem_type != "regression" else None
        pool, test = train_test_split(
            df.index, test_size=settings.test_size, random_state=42, stratify=stratify
        )
        train, calib = train_test_split(
            pool,
            test_size=min(0.5, max(0.05, settings.calib_size / (1.0 - settings.test_size))),
            random_state=42,
            stratify=None if stratify is None else y.loc[pool],
        )
        return train, calib, test

    def _fit_candidate(
        self,
        project: Project,
        extra_rows: Optional[pd.DataFrame] = None,
        extra_y: Optional[pd.Series] = None,
    ) -> Candidate:
        """Fit a model without changing the project. Extra rows join the training part only."""
        from app.ml.model_loader import build_model_for_strategy
        from app.ml.models.foundation_model import tabpfn_available
        from app.ml.pipelines.feature_pipeline import FeatureTransformer
        from app.ml.router import route_training

        is_regression = project.problem_type == "regression"
        df = DatasetService(self.db, self.org_id).load_dataframe(project.dataset_id)

        # A row without an outcome teaches nothing, and must not become a "no"
        target = df[project.target_column]
        if is_regression:
            target = pd.to_numeric(target, errors="coerce")
        df = df[target.notna()].reset_index(drop=True)

        features = [
            c
            for c in (project.feature_columns or [])
            if c not in (project.time_column, project.value_column)
        ]
        personal = personal_columns(df, features)
        features = [c for c in features if c not in personal]
        excluded_sensitive: list[str] = []
        if not project.allow_sensitive_features:
            excluded_sensitive = sensitive_columns(features)
            features = [c for c in features if c not in excluded_sensitive]

        profile = profile_dataframe(
            df,
            target_column=project.target_column,
            target_positive_label=None if is_regression else str(project.target_positive_label),
            problem_type=project.problem_type,
            feature_columns=features,
        )
        features = apply_feature_exclusions(features, profile)
        if not features:
            raise ProfilingError(
                "No usable feature columns are left after excluding identifiers, constants "
                "and sensitive attributes.",
                code="no_usable_features",
                blocking_issues=[{"code": "no_usable_features"}],
                warnings=profile.warnings,
            )
        profile.raise_if_blocking()

        y = self._encode_target(project, df[project.target_column])
        train_idx, calib_idx, test_idx = self._split(project, df, y)
        y_train, y_calib, y_test = y.loc[train_idx], y.loc[calib_idx], y.loc[test_idx]
        if not is_regression:
            for name, part in (("train", y_train), ("calibration", y_calib), ("test", y_test)):
                if part.nunique() < 2:
                    raise ValueError(
                        f"The {name} part has only one outcome. Use more rows or a more balanced dataset."
                    )

        # A column that may only be filled in afterwards can't be trusted, so it isn't used
        giveaways: list[dict[str, Any]] = []
        if not is_regression:
            giveaways = giveaway_columns(df.loc[train_idx, features].apply(as_numbers), y_train)
            trusted = [c for c in features if c not in {g["column"] for g in giveaways}]
            if trusted:
                features = trusted
            else:
                giveaways = []  # nothing else to learn from

        X_raw = df.loc[train_idx, features]
        if extra_rows is not None and len(extra_rows):
            X_raw = pd.concat([X_raw, extra_rows.reindex(columns=features)], ignore_index=True)
            y_train = pd.concat([y_train, extra_y], ignore_index=True)

        # Encoding is learned from training rows only
        transformer = FeatureTransformer(
            drop_leakage=settings.drop_leakage_columns,
            add_missing_indicators=settings.add_missing_indicators,
        )
        X_train = transformer.fit_transform(X_raw, y_train)
        X_calib = transformer.transform(df.loc[calib_idx, features])
        X_test = transformer.transform(df.loc[test_idx, features])

        config = transformer.to_feature_config() or {}
        if isinstance(project.feature_config, dict) and project.feature_config.get("intent"):
            config["intent"] = project.feature_config["intent"]
        kept = [c for c in features if c not in set(transformer.dropped_columns)]

        routing = route_training(
            X_train,
            max_foundation_rows=settings.foundation_max_rows,
            max_foundation_features=settings.foundation_max_features,
            force_strategy=None if settings.routing_mode == "auto" else settings.routing_mode,
            foundation_available=settings.prefer_tabpfn and tabpfn_available(),
        )
        logger.info("Model routing: %s - %s", routing.strategy, routing.reason)

        started = time.time()
        model = build_model_for_strategy(routing.strategy, problem_type=project.problem_type)
        metrics = model.train(
            X_train,
            y_train,
            validation_data=(X_test, y_test),
            calibration_data=(X_calib, y_calib),
        )
        seconds = time.time() - started

        evaluation: dict[str, Any] = {
            "split": "time" if project.time_column else "random",
            "n_train": len(X_train),
            "n_calibration": len(X_calib),
            "n_test": len(X_test),
            "excluded_sensitive": excluded_sensitive,
        }
        if not is_regression:
            calib_p = np.asarray(model.predict_proba(X_calib), dtype=float).ravel()
            threshold, meta = tune_decision_threshold(
                y_calib.to_numpy(), calib_p, metric="balanced_accuracy"
            )
            config = set_decision_threshold_meta(
                config,
                threshold,
                metric=meta["metric"],
                metric_value=meta["metric_value"],
                tuned_on="calibration",
            )
            p_test = np.asarray(model.predict_proba(X_test), dtype=float).ravel()
            evaluation.update(
                evaluate_probabilities(
                    y_test.to_numpy(), p_test, base_rate=float(y_train.mean()), threshold=threshold
                )
            )
            evaluation["left_out"] = [g["column"] for g in giveaways]
            evaluation["findings"] = find(df, y, kept)
            evaluation["top_fifth"] = self._top_fifth(y_test.to_numpy(), p_test)
            evaluation["fairness"] = group_report(
                df.loc[test_idx], y_test.to_numpy(), (p_test >= threshold).astype(int)
            )

        return Candidate(
            model=model,
            transformer=transformer,
            routing=routing,
            feature_columns=kept,
            feature_config=config,
            metrics=metrics,
            evaluation=evaluation,
            X_train=X_train,
            y_train=y_train,
            X_calib=X_calib,
            test_rows=df.loc[test_idx],
            y_test=y_test,
            seconds=seconds,
            train_rows=[int(i) for i in train_idx],
        )

    @staticmethod
    def _find(df, y, columns, giveaways) -> list[dict[str, Any]]:
        skip = {g["column"] for g in giveaways}
        return find(df, y, [c for c in columns if c not in skip])

    @staticmethod
    def _top_fifth(y_test: np.ndarray, p_test: np.ndarray) -> dict[str, Any]:
        """What really happened to the test customers ranked highest."""
        n = max(1, len(y_test) // 5)
        top = y_test[np.argsort(-p_test, kind="stable")[:n]]
        return {
            "n": int(n),
            "rate": float(top.mean()),
            "everyone": float(y_test.mean()),
            "caught": float(top.sum() / max(1, y_test.sum())),
        }

    def story(self, project_id: str) -> dict[str, Any]:
        """What the records say, in plain terms, for the home page."""
        project = self.get_project(project_id)
        if not project:
            raise LookupError("Project not found")
        trained = self.get_active_model(project_id)
        base = {"project_id": project.id, "name": project.name, "status": project.status}
        if project.problem_type == "regression" or not trained:
            return {**base, "supported": False}
        df = DatasetService(self.db, self.org_id).load_dataframe(project.dataset_id)
        df = df[df[project.target_column].notna()].reset_index(drop=True)
        y = self._encode_target(project, df[project.target_column])
        e = trained.evaluation or {}
        findings = e.get("findings")
        if findings is None:  # trained before findings were kept
            columns = [c for c in project.feature_columns or [] if c in df.columns]
            findings = self._find(df, y, columns, e.get("giveaways") or [])
        return {
            **base,
            "supported": True,
            "direction": project.outcome_direction,
            "words": outcome_words(project),
            "problem": project.description,
            "repeats": repeats(project),
            "customers": len(df),
            "had_outcome": int(y.sum()),
            "rate": float(y.mean()),
            "findings": findings,
            "top_fifth": e.get("top_fifth"),
            "tested_on": e.get("n_test"),
            "useful": e.get("useful"),
            "giveaways": [g["column"] for g in e.get("giveaways") or []],
            "trained_at": trained.trained_at.isoformat(),
        }

    def records(self, project_id: str) -> tuple[pd.DataFrame, pd.Series, list[str]]:
        """Past customers, who had the outcome, and the columns that are fine to talk about."""
        project = self.get_project(project_id)
        trained = self.get_active_model(project_id)
        df = DatasetService(self.db, self.org_id).load_dataframe(project.dataset_id)
        df = df[df[project.target_column].notna()].reset_index(drop=True)
        columns = [c for c in project.feature_columns or [] if c in df.columns and c != project.target_column]
        e = (trained.evaluation if trained else None) or {}
        hidden = {
            *personal_columns(df, columns),
            *(e.get("left_out") or []),
            *(g["column"] for g in e.get("giveaways") or []),
            *([] if project.allow_sensitive_features else sensitive_columns(columns)),
        }
        return df, self._encode_target(project, df[project.target_column]), [c for c in columns if c not in hidden]

    def too_unsure_to_rank(self, project_id: str) -> bool:
        """The model isn't clearly better than guessing, so nobody should act on its ranking."""
        trained = self.get_active_model(project_id)
        return bool(trained and (trained.evaluation or {}).get("useful") is False)

    # ------------------------------------------------------------------- saving

    def _save_candidate(self, project: Project, c: Candidate) -> TrainedModel:
        """Write a candidate to disk and record it, inactive."""
        from app.ml.model_loader import write_route_meta

        count = self.db.query(TrainedModel).filter(TrainedModel.project_id == project.id).count()
        version = f"v{count + 1}"
        path = os.path.join(self.model_dir, project.id, version)
        os.makedirs(path, exist_ok=True)
        c.model.save(path)
        c.transformer.save(path)
        write_route_meta(
            path,
            c.routing.strategy,
            reason=c.routing.reason,
            extra={
                **c.routing.to_dict(),
                "backend": getattr(c.model, "backend", "ensemble"),
                "evaluation": _json_safe(c.evaluation),
            },
        )
        c.X_train.to_parquet(os.path.join(path, "training_data.parquet"))
        c.y_train.rename("target").to_frame().to_parquet(
            os.path.join(path, "training_target.parquet")
        )
        c.test_rows.to_parquet(os.path.join(path, "test_data.parquet"))
        self._save_unseen_scores(project, c, path)

        m = c.metrics
        trained = TrainedModel(
            project_id=project.id,
            version=version,
            model_path=path,
            feature_importance=self._global_importance(c),
            training_samples=len(c.X_train),
            training_time_seconds=c.seconds,
            is_active=False,
            evaluation=_json_safe(c.evaluation),
        )
        if project.problem_type == "regression":
            trained.mae = m.get("ensemble_mae")
            trained.mse = m.get("ensemble_mse")
            trained.rmse = m.get("ensemble_rmse")
            trained.r2_score = m.get("ensemble_r2_score")
        else:
            trained.accuracy = m.get("ensemble_accuracy")
            trained.precision_score = m.get("ensemble_precision")
            trained.recall_score = m.get("ensemble_recall")
            trained.f1_score = m.get("ensemble_f1_score")
            trained.auc_roc = m.get("ensemble_auc_roc")
        self.db.add(trained)
        self.db.flush()
        return trained

    @staticmethod
    def _save_unseen_scores(project: Project, c: Candidate, path: str) -> None:
        """Keep, for every training row, outputs from models that never saw that row.

        Without these, a customer the model learned from as "stayed" gets a risk that is
        too low if they are later ranked as a current customer. Calibration and test rows
        need nothing: the final model never saw them.
        """
        oof = getattr(c.model, "oof_outputs", None)
        if project.problem_type == "regression" or oof is None or not c.train_rows:
            return
        n = len(c.train_rows)
        if len(oof) < n or not hasattr(c.model, "_base_outputs"):
            return
        oof = np.asarray(oof[:n], dtype=float)
        # Models fitted on part of the data score more spread out than the final one.
        # Put each output on the final model's scale, measured on rows it never saw,
        # so a learned-from customer and a new one compete fairly in the same list.
        unseen = pd.concat(
            [c.X_calib, c.transformer.transform(c.test_rows.reindex(columns=c.feature_columns))],
            ignore_index=True,
        )
        reference = np.asarray(c.model._base_outputs(c.model.models, unseen), dtype=float)
        mapped = np.empty_like(oof)
        for j in range(oof.shape[1]):
            q = (pd.Series(oof[:, j]).rank(method="average").to_numpy() - 0.5) / n
            mapped[:, j] = np.quantile(reference[:, j], q)
        frame = pd.DataFrame(mapped, columns=[f"m{i}" for i in range(oof.shape[1])])
        frame.insert(0, "row", c.train_rows)
        frame.to_parquet(os.path.join(path, UNSEEN_SCORES))

    def _global_importance(self, c: Candidate) -> dict[str, float]:
        from app.ml.explainers.shap_explainer import SHAPExplainer

        try:
            result = SHAPExplainer(
                c.model.get_primary_model(), background_data=c.X_train
            ).explain_global(c.X_train)
            return result.get("feature_importance", {})
        except Exception:
            logger.warning("SHAP importance unavailable; using model importance", exc_info=True)
            return _json_safe(c.model.get_feature_importance())

    def _activate(self, project: Project, c: Candidate, trained: TrainedModel) -> None:
        self.db.query(TrainedModel).filter(
            TrainedModel.project_id == project.id, TrainedModel.is_active.is_(True)
        ).update({"is_active": False})
        trained.is_active = True
        project.feature_columns = c.feature_columns
        project.feature_config = c.feature_config
        project.status = "ready"

    def get_test_data(self, project_id: str, limit: int = 50) -> list[dict]:
        """Get test set rows for a trained project."""
        project = self.get_project(project_id)
        if not project or project.status not in ["trained", "ready"]:
            raise ValueError("Project not trained")
        
        trained_model = self.get_active_model(project_id)
        if not trained_model:
            raise ValueError("No trained model available")
        
        test_path = os.path.join(trained_model.model_path, "test_data.parquet")
        if not os.path.exists(test_path):
            # Fallback: return sample from dataset
            dataset_service = DatasetService(self.db, self.org_id)
            df = dataset_service.load_dataframe(project.dataset_id)
            return DatasetService.json_rows(df.head(limit))

        test_df = pd.read_parquet(test_path)
        return DatasetService.json_rows(test_df.head(limit))

    def spot_check(self, project_id: str, limit: int = 50) -> dict[str, Any]:
        """
        Compare held-out test labels to model predictions (classification).

        Returns plain-language verification stats for the project UI.
        """
        project = self.get_project(project_id)
        if not project or project.status not in ("trained", "ready"):
            raise ValueError("Project not found or not trained")
        if project.problem_type == "regression":
            return {
                "problem_type": "regression",
                "supported": False,
                "message": "Spot-check against Yes/No outcomes is for classification projects.",
            }

        trained_model = self.get_active_model(project_id)
        if not trained_model:
            raise ValueError("No trained model available")

        from app.ml.model_loader import load_routed_model

        model = load_routed_model(trained_model.model_path, problem_type=project.problem_type)
        rows = self.get_test_data(project_id, limit=limit)
        if not rows:
            return {
                "supported": True,
                "n": 0,
                "message": "No held-out rows available yet. Prepare the project again.",
            }

        target = project.target_column
        pos = str(project.target_positive_label)
        y_true: list[int] = []
        y_prob: list[float] = []
        y_pred: list[int] = []
        soft_count = 0

        for row in rows:
            if target not in row:
                continue
            actual = 1 if str(row[target]) == pos else 0
            features = {c: row.get(c) for c in (project.feature_columns or [])}
            try:
                feat_df = self._prepare_feature_frame(project, trained_model, features, model)
                uncertainty = model.predict_with_uncertainty(feat_df)[0]
                p = float(uncertainty.prediction)
                from app.ml.soft_range import interval_is_soft

                soft_info = interval_is_soft(
                    point=p,
                    lower=float(uncertainty.lower),
                    upper=float(uncertainty.upper),
                    low_confidence=bool(uncertainty.low_confidence),
                    is_regression=False,
                )
                if soft_info["is_soft"]:
                    soft_count += 1
                # also track reasons optional later
                _ = float(uncertainty.interval_width)
            except Exception:
                continue
            y_true.append(actual)
            y_prob.append(p)
            thr = get_decision_threshold(project)
            y_pred.append(1 if p >= thr else 0)

        n = len(y_true)
        if n == 0:
            return {
                "supported": True,
                "n": 0,
                "message": "Could not score held-out rows. Try retrain.",
            }

        y_true_a = np.asarray(y_true)
        y_pred_a = np.asarray(y_pred)
        y_prob_a = np.asarray(y_prob)

        agree = int((y_true_a == y_pred_a).sum())
        agree_rate = agree / n

        # High-risk bucket (p >= 0.6): among flagged, what fraction were true Yes
        high_mask = y_prob_a >= 0.6
        n_high = int(high_mask.sum())
        high_true = int(y_true_a[high_mask].sum()) if n_high else 0
        high_precision = (high_true / n_high) if n_high else None

        # Low-risk bucket (p < 0.4): among calm, what fraction were true No
        low_mask = y_prob_a < 0.4
        n_low = int(low_mask.sum())
        low_true_neg = int((y_true_a[low_mask] == 0).sum()) if n_low else 0
        low_negative_rate = (low_true_neg / n_low) if n_low else None

        n_pos = int(y_true_a.sum())
        # Among true Yes, how many called high (p>=0.6)
        if n_pos > 0:
            recall_high = float(((y_true_a == 1) & high_mask).sum() / n_pos)
        else:
            recall_high = None

        # Simple grading for business language
        if agree_rate >= 0.75 and (high_precision is None or high_precision >= 0.5):
            grade = "solid"
            grade_label = "Solid compass"
            grade_detail = "Ranking and Yes/No calls track known outcomes well enough for prioritization."
        elif agree_rate >= 0.6:
            grade = "useful"
            grade_label = "Useful guide"
            grade_detail = "Often right on average — still verify drivers on misses before big spends."
        else:
            grade = "rough"
            grade_label = "Rough guide"
            grade_detail = "Known outcomes disagree often. Fix data/labels or retrain before ops use."

        return {
            "supported": True,
            "problem_type": "classification",
            "n": n,
            "agree_count": agree,
            "agree_rate": round(agree_rate, 4),
            "actual_positive": n_pos,
            "actual_negative": n - n_pos,
            "flagged_high": n_high,
            "high_risk_were_true_yes": high_true,
            "high_risk_precision": round(high_precision, 4) if high_precision is not None else None,
            "calm_low": n_low,
            "low_risk_were_true_no": low_true_neg,
            "low_risk_true_negative_rate": (
                round(low_negative_rate, 4) if low_negative_rate is not None else None
            ),
            "true_yes_caught_as_high": (
                round(recall_high, 4) if recall_high is not None else None
            ),
            "soft_signal_share": round(soft_count / n, 4),
            "soft_definition": (
                "Soft when the score sits mid-priority, the residual band is "
                "nearly open on 0–100%, or the uncertainty gate fires — not "
                "because a fat residual bar always reaches both ends."
            ),
            "decision_threshold": get_decision_threshold(project),
            "high_threshold": 0.6,
            "low_threshold": 0.4,
            "grade": grade,
            "grade_label": grade_label,
            "grade_detail": grade_detail,
            "plain_summary": (
                f"On {n} held-out people with known outcomes, the Yes/No call matched "
                f"{agree} times ({agree_rate:.0%}). "
                + (
                    f"Of {n_high} flagged high-risk, {high_true} had actually Yes."
                    if n_high
                    else "Few/no high-risk flags in this sample."
                )
            ),
        }


def evaluate_probabilities(
    y: np.ndarray, p: np.ndarray, *, base_rate: float, threshold: float
) -> dict[str, Any]:
    """Does the model beat simply quoting the average rate, and can its % be trusted?"""
    brier = float(brier_score_loss(y, p))
    baseline = float(np.mean((y - base_rate) ** 2))
    skill = 1.0 - brier / baseline if baseline > 0 else 0.0
    # Better by more than luck: each person's gain, against how much gains vary
    gain = (y - base_rate) ** 2 - (p - y) ** 2
    spread = float(np.std(gain)) / max(1, len(gain)) ** 0.5
    sure = float(np.mean(gain)) > SURE * spread

    # Average gap between predicted and actual rate over equal-sized groups
    gaps = [
        (len(part), abs(float(p[part].mean()) - float(y[part].mean())))
        for part in np.array_split(np.argsort(p), min(10, max(1, len(p) // 20)))
        if len(part)
    ]
    return {
        "brier": round(brier, 4),
        "baseline_brier": round(baseline, 4),
        "skill": round(skill, 4),
        "useful": bool(skill > 0.02 and sure),
        "calibration_error": round(sum(n * g for n, g in gaps) / len(p), 4),
        "at_threshold": threshold_metrics(y, p, threshold),
    }
