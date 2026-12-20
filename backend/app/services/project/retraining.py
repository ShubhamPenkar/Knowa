"""Champion/challenger retraining on outcomes seen after the model went live."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from sqlalchemy import or_

from app.db.models import Project, ProjectPrediction, ScoringRun, TrainedModel
from app.services.project.base import ProjectServiceBase, _json_safe, settings

logger = logging.getLogger(__name__)

MIN_PER_CLASS = 10
MAX_AUC_DROP = 0.01
BOOTSTRAP_ROUNDS = 2000


def is_exam_row(prediction_id: str) -> bool:
    """Permanently reserve half of the new outcomes for comparing models.

    The choice depends only on the row's ID, so no model, past or future, is ever
    trained on a row it is later judged on.
    """
    return hashlib.sha256(prediction_id.encode()).digest()[0] % 2 == 0


def compare(
    y: np.ndarray, champion: np.ndarray, challenger: np.ndarray, confidence: float
) -> dict[str, Any]:
    """Promote only if the challenger is convincingly better on the same customers."""
    champion_error = (y - champion) ** 2
    challenger_error = (y - challenger) ** 2
    gain = champion_error - challenger_error
    draws = np.random.default_rng(0).integers(0, len(gain), size=(BOOTSTRAP_ROUNDS, len(gain)))
    p_better = float((gain[draws].mean(axis=1) > 0).mean())
    auc_old = float(roc_auc_score(y, champion))
    auc_new = float(roc_auc_score(y, challenger))
    return {
        "n_compared": len(y),
        "champion_brier": round(float(champion_error.mean()), 4),
        "challenger_brier": round(float(challenger_error.mean()), 4),
        "champion_auc": round(auc_old, 4),
        "challenger_auc": round(auc_new, 4),
        "probability_better": round(p_better, 3),
        "promoted": p_better >= confidence and auc_new >= auc_old - MAX_AUC_DROP,
    }


class RetrainingMixin(ProjectServiceBase):
    def _untreated_outcomes(self, project: Project) -> list[ProjectPrediction]:
        """Outcomes of customers nobody acted on.

        A contacted customer who stayed may have stayed *because* of the contact.
        Training on them would teach the model that such customers were never at risk.
        """
        P = ProjectPrediction
        not_treated = or_(P.arm.is_(None), P.arm != "treat")
        rows = (
            self.db.query(P, ScoringRun)
            .outerjoin(ScoringRun, ScoringRun.id == P.scoring_run_id)
            .filter(
                P.project_id == project.id,
                P.actual_outcome.in_(["positive", "negative"]),
                P.action_taken.is_(None),
                not_treated,
            )
            .order_by(P.created_at)
            .all()
        )
        # Leavers are often recorded before stayers, so a half-finished list is skewed
        now = datetime.utcnow()
        complete: dict[str, bool] = {}
        for run in {run.id: run for _, run in rows if run is not None}.values():
            untreated = self.db.query(P).filter(P.scoring_run_id == run.id, not_treated)
            known = untreated.filter(P.actual_outcome.isnot(None)).count()
            closed = run.created_at + timedelta(days=run.outcome_window_days) <= now
            complete[run.id] = known >= (0.8 if closed else 0.9) * untreated.count()
        # One row per customer, the latest, so repeat listings don't count twice
        latest = {p.entity_id or p.id: p for p, run in rows if run is None or complete[run.id]}
        return list(latest.values())

    def retrain_status(self, project_id: str) -> dict[str, Any]:
        project = self.get_project(project_id)
        if not project:
            raise ValueError("Project not found")
        supported = project.problem_type != "regression"
        outcomes = self._untreated_outcomes(project) if supported else []
        models = (
            self.db.query(TrainedModel)
            .filter(TrainedModel.project_id == project_id)
            .order_by(TrainedModel.trained_at.desc())
            .all()
        )
        attempts = [m.evaluation["challenge"] for m in models if (m.evaluation or {}).get("challenge")]
        last = attempts[0] if attempts else None
        new = max(0, len(outcomes) - (last["n_outcomes"] if last else 0))
        needed = settings.retrain_threshold_samples
        return {
            "supported": supported,
            "usable_outcomes": len(outcomes),
            "new_since_last_attempt": new,
            "needed": needed,
            "ready": supported and new >= needed,
            "last_attempt": last,
            "automatic": settings.auto_retrain,
            "models": [
                {
                    "version": m.version,
                    "is_active": m.is_active,
                    "trained_at": m.trained_at.isoformat(),
                    "auc_roc": m.auc_roc,
                    "evaluation": m.evaluation,
                }
                for m in models
            ],
        }

    def retrain(self, project_id: str) -> dict[str, Any]:
        """Train a challenger and promote it only if it beats the live model."""
        status = self.retrain_status(project_id)
        if not status["supported"]:
            raise ValueError("Only yes/no projects can learn from outcomes")
        if not status["ready"]:
            raise ValueError(
                f"Retraining needs {status['needed']} new outcomes from customers you didn't "
                f"contact. There are {status['new_since_last_attempt']} so far."
            )
        project = self.get_project(project_id)
        champion = self.get_active_model(project_id)
        if not champion:
            raise ValueError("Train a first model before retraining")

        outcomes = self._untreated_outcomes(project)
        study = [p for p in outcomes if not is_exam_row(p.id)]
        exam = [p for p in outcomes if is_exam_row(p.id)]
        y_exam = np.array([p.actual_outcome == "positive" for p in exam], dtype=int)
        if min(y_exam.sum(), len(y_exam) - y_exam.sum()) < MIN_PER_CLASS:
            raise ValueError(
                f"The comparison needs at least {MIN_PER_CLASS} customers with each outcome. "
                "Log more outcomes first."
            )

        self._claim_training(project)
        try:
            candidate = self._fit_candidate(
                project,
                extra_rows=pd.DataFrame([p.features for p in study]),
                extra_y=pd.Series([int(p.actual_outcome == "positive") for p in study]),
            )
            exam_rows = pd.DataFrame([p.features for p in exam])
            scores, _ = self.score_frame(project, exam_rows)
            verdict = compare(
                y_exam,
                np.array([s.prediction for s in scores]),
                candidate.predict(exam_rows),
                settings.promotion_confidence,
            )
            verdict.update(
                champion_version=champion.version,
                n_outcomes=len(outcomes),
                n_added_to_training=len(study),
                ran_at=datetime.utcnow().isoformat(),
            )
            candidate.evaluation["challenge"] = _json_safe(verdict)
            trained = self._save_candidate(project, candidate)
            if verdict["promoted"]:
                self._activate(project, candidate, trained)
            project.status = "ready"
            self.db.commit()
            return {**verdict, "challenger_version": trained.version}
        except Exception as exc:
            self.db.rollback()
            project.status = "ready"
            self.db.commit()
            logger.exception("Retraining failed for project %s", project_id)
            raise ValueError(f"Retraining failed: {exc}") from exc
