"""Real-world outcomes and what they say about the model and actions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional


from app.db.models import Decision, Project, ProjectPrediction
from app.ml.threshold_tuning import (
    get_decision_threshold,
)
from app.services.project.base import ProjectServiceBase, project_domain


class OutcomeMixin(ProjectServiceBase):
    def record_feedback(
        self,
        prediction_id: str,
        actual_outcome: str,
        action_taken: Optional[str] = None,
        *,
        project_id: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """
        Record (or update) real-world outcome for a project prediction.

        Outcomes (classification):
          - positive / yes / 1 / true  → matched to project target_positive_label
          - negative / no / 0 / false
          - unknown
        Or free text that matches target labels.

        Returns structured match vs model call + feedback payload.
        notes is accepted for API compatibility but not persisted (no column yet).
        """
        del notes  # reserved for B3 ledger; not stored on ProjectPrediction
        prediction = self.db.query(ProjectPrediction).filter(
            ProjectPrediction.id == prediction_id
        ).first()
        if not prediction:
            return None

        project = self.get_project(prediction.project_id)
        if not project:
            return None
        if project_id and prediction.project_id != project_id:
            return None

        is_regression = project.problem_type == "regression"
        outcome_norm = self._normalize_outcome(
            actual_outcome, project, is_regression=is_regression
        )
        if outcome_norm is None:
            raise ValueError(
                f"Invalid actual_outcome '{actual_outcome}'. "
                "Use positive/yes, negative/no, unknown, or a label matching your target."
            )

        action_code = (action_taken or "").strip() or None
        prediction.actual_outcome = outcome_norm["stored"]
        if action_code:
            prediction.action_taken = action_code
        prediction.feedback_date = datetime.utcnow()
        self.db.commit()
        self.db.refresh(prediction)

        return self._format_feedback_record(prediction, project, outcome_norm)

    def _normalize_outcome(
        self,
        raw: str,
        project: Project,
        *,
        is_regression: bool,
    ) -> Optional[dict[str, Any]]:
        s = str(raw).strip()
        if not s:
            return None
        low = s.lower()
        pos_label = str(project.target_positive_label or "1")

        if is_regression:
            try:
                val = float(s)
            except ValueError:
                return None
            return {
                "stored": str(val),
                "binary": None,
                "kind": "numeric",
                "display": s,
            }

        if low in ("unknown", "unk", "n/a", "na", "pending"):
            return {
                "stored": "unknown",
                "binary": None,
                "kind": "unknown",
                "display": "Unknown",
            }

        positive_aliases = {
            "positive",
            "yes",
            "true",
            "1",
            "y",
            "churned",
            "attrited",
            "attrition",
            "left",
            "resigned",
            "quit",
            "terminated",
            pos_label.lower(),
        }
        negative_aliases = {
            "negative",
            "no",
            "false",
            "0",
            "n",
            "retained",
            "not_churned",
            "stayed",
            "active",
            "employed",
        }

        if low in positive_aliases or s == pos_label:
            display = "Yes" if pos_label in ("1", "Yes", "yes", "True") else pos_label
            return {
                "stored": "positive",
                "binary": 1,
                "kind": "known",
                "display": display,
            }
        if low in negative_aliases:
            return {
                "stored": "negative",
                "binary": 0,
                "kind": "known",
                "display": "No",
            }
        return None

    def _format_feedback_record(
        self,
        prediction: ProjectPrediction,
        project: Project,
        outcome_norm: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        is_regression = project.problem_type == "regression"
        if outcome_norm is None and prediction.actual_outcome:
            outcome_norm = self._normalize_outcome(
                prediction.actual_outcome, project, is_regression=is_regression
            ) or {
                "stored": prediction.actual_outcome,
                "binary": None,
                "kind": "raw",
                "display": prediction.actual_outcome,
            }

        predicted_positive = None
        if not is_regression and prediction.probability is not None:
            predicted_positive = float(prediction.probability) >= get_decision_threshold(project)

        actual_binary = outcome_norm.get("binary") if outcome_norm else None
        match = None
        if predicted_positive is not None and actual_binary is not None:
            match = bool(predicted_positive) == bool(actual_binary)

        outcome_label = project.target_description or project.target_column or "outcome"
        plain = "Outcome logged."
        if match is True:
            plain = (
                f"Model Yes/No call agreed with the real {outcome_label} "
                f"(predicted {float(prediction.probability or 0):.0%})."
            )
        elif match is False:
            plain = (
                f"Model Yes/No call disagreed with the real {outcome_label} "
                f"(predicted {float(prediction.probability or 0):.0%}). "
                "Use this miss when reviewing drivers."
            )
        elif outcome_norm and outcome_norm.get("kind") == "unknown":
            plain = "Marked unknown — no accuracy credit either way."

        return {
            "prediction_id": prediction.id,
            "project_id": prediction.project_id,
            "actual_outcome": prediction.actual_outcome,
            "actual_display": (outcome_norm or {}).get("display") or prediction.actual_outcome,
            "action_taken": prediction.action_taken,
            "feedback_date": (
                prediction.feedback_date.isoformat() if prediction.feedback_date else None
            ),
            "predicted_probability": prediction.probability,
            "predicted_value": prediction.predicted_value,
            "risk_level": prediction.risk_level,
            "predicted_positive": predicted_positive,
            "model_matched_outcome": match,
            "plain_summary": plain,
            "notes_stored": False,
        }

    def get_feedback(
        self, project_id: str, prediction_id: str
    ) -> Optional[dict[str, Any]]:
        project = self.get_project(project_id)
        if not project:
            return None
        prediction = self.db.query(ProjectPrediction).filter(
            ProjectPrediction.id == prediction_id,
            ProjectPrediction.project_id == project_id,
        ).first()
        if not prediction or not prediction.actual_outcome:
            return None
        return self._format_feedback_record(prediction, project)

    def get_action_effectiveness(self, project_id: str) -> dict[str, dict]:
        """Per action: holdout-measured lift, plus plain counts of logged outcomes.

        Only the lift may influence rankings. The counts are for reference.
        """
        from app.recommendations.action_catalog import get_action
        from app.services.lift_service import LiftService

        project = self.get_project(project_id)
        if not project or project.problem_type == "regression":
            return {}

        domain = project_domain(project)
        out: dict[str, dict] = {}

        def entry(code: str) -> dict:
            action = get_action(code, domain=domain)
            return out.setdefault(
                code,
                {"action_name": action.name if action else code, "n": 0, "success_n": 0},
            )

        logged = (
            self.db.query(ProjectPrediction.id, ProjectPrediction.action_taken, ProjectPrediction.actual_outcome)
            .filter(
                ProjectPrediction.project_id == project_id,
                ProjectPrediction.action_taken.isnot(None),
                ProjectPrediction.actual_outcome.in_(["positive", "negative"]),
            )
            .all()
        )
        seen = {row.id for row in logged}
        pairs = [(row.action_taken, row.actual_outcome) for row in logged]
        # Follow-ups that were never tied to a scored case
        for d in self.db.query(Decision).filter(
            Decision.project_id == project_id,
            Decision.organization_id == self.org_id,
            Decision.actual_outcome.isnot(None),
            Decision.status.in_(["committed", "checking", "closed"]),
        ):
            norm = self._normalize_outcome(d.actual_outcome, project, is_regression=False)
            if d.prediction_id not in seen and norm and norm.get("binary") is not None:
                pairs.append((d.action_code, norm["stored"]))
        for code, outcome in pairs:
            row = entry(code)
            row["n"] += 1
            row["success_n"] += outcome == "negative"

        for code, measured in LiftService(self.db, self.org_id).by_action(project).items():
            entry(code).update(measured)
        return out

    def get_feedback_summary(
        self, project_id: str, limit: int = 200
    ) -> dict[str, Any]:
        """A7 loop dashboard: coverage, accuracy, action effectiveness."""
        from app.recommendations.domains import DOMAIN_HR_ATTRITION, detect_domain

        project = self.get_project(project_id)
        if not project:
            raise ValueError("Project not found")

        domain = detect_domain(
            feature_columns=project.feature_columns,
            project_name=project.name,
            target_column=project.target_column,
            target_description=project.target_description,
        )
        hr = domain == DOMAIN_HR_ATTRITION

        is_regression = project.problem_type == "regression"
        total_preds = (
            self.db.query(ProjectPrediction)
            .filter(ProjectPrediction.project_id == project_id)
            .count()
        )
        n_fb = (
            self.db.query(ProjectPrediction)
            .filter(
                ProjectPrediction.project_id == project_id,
                ProjectPrediction.actual_outcome.isnot(None),
            )
            .count()
        )
        # Match / recent sample over a bounded window; coverage uses full COUNT above
        with_fb = (
            self.db.query(ProjectPrediction)
            .filter(
                ProjectPrediction.project_id == project_id,
                ProjectPrediction.actual_outcome.isnot(None),
            )
            .order_by(ProjectPrediction.feedback_date.desc())
            .limit(limit)
            .all()
        )
        outcomes: dict[str, int] = {}
        agree = 0
        known = 0
        recent = []
        for p in with_fb:
            key = str(p.actual_outcome)
            outcomes[key] = outcomes.get(key, 0) + 1
            rec = self._format_feedback_record(p, project)
            if rec.get("model_matched_outcome") is not None:
                known += 1
                if rec["model_matched_outcome"]:
                    agree += 1
            recent.append({
                "prediction_id": p.id,
                "actual_outcome": p.actual_outcome,
                "action_taken": p.action_taken,
                "probability": p.probability,
                "matched": rec.get("model_matched_outcome"),
                "feedback_date": rec.get("feedback_date"),
            })

        action_eff = self.get_action_effectiveness(project_id)
        acc = (agree / known) if known else None
        coverage = (n_fb / total_preds) if total_preds else 0.0

        ranked_actions = sorted(
            ({"action_code": code, **meta} for code, meta in action_eff.items()),
            key=lambda a: (_measured_lift(a), a["n"]),
            reverse=True,
        )
        measured = [
            a
            for a in ranked_actions
            if (a.get("lift") or {}).get("verdict") in ("works", "harms", "unclear")
        ]

        if n_fb == 0:
            plain = (
                f"No real outcomes logged yet. After a case, record whether the person "
                "had the outcome or not "
                f"(or Unknown), and optionally which action you took — "
                f"so the loop can score model hits and action effectiveness."
            )
        else:
            plain = (
                f"{n_fb} of {total_preds} predictions have outcomes logged "
                f"({coverage:.0%} coverage). "
            )
            if acc is not None:
                plain += (
                    f"Among known Yes/No labels, model matched {agree}/{known} ({acc:.0%}). "
                )
            working = [a for a in measured if a["lift"]["verdict"] == "works"]
            if working:
                best = working[0]
                plain += (
                    f"{best['action_name']} works: fewer customers had the bad outcome "
                    f"({best['lift']['lift'] * 100:.0f} points against the holdout)."
                )
            else:
                plain += "No action has been shown to work against a holdout group yet."

        return {
            "project_id": project_id,
            "problem_type": project.problem_type,
            "domain": domain,
            "supported": not is_regression,
            "total_predictions": total_preds,
            "with_feedback": n_fb,
            "coverage_rate": round(coverage, 4),
            "outcome_distribution": outcomes,
            "known_outcome_count": known,
            "model_match_count": agree,
            "model_match_rate": round(acc, 4) if acc is not None else None,
            "action_effectiveness": action_eff,
            "action_effectiveness_ranked": ranked_actions,
            "learning": {
                "actions_measured": len(measured),
                "plain": (
                    f"{len(measured)} action(s) measured against a holdout group."
                    if measured
                    else "Nothing measured yet, so recommendations rest on assumptions."
                ),
            },
            "recent": recent[:20],
            "plain_summary": plain,
            "layer": "A7_outcome_learning",
            "not_included": [],
            "included_layers": [
                "A7_outcome_learning",
                "B3_scheduled_rechecks",
                "B4_causal_blindspots",
            ],
        }


def _measured_lift(action: dict[str, Any]) -> float:
    """Sort key that puts unmeasured actions last."""
    lift = (action.get("lift") or {}).get("lift")
    return -2.0 if lift is None else lift
