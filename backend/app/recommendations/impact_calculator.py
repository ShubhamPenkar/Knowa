"""Impact calculator for estimating action effects on outcome probability."""

from __future__ import annotations

from typing import Any, Optional

from app.recommendations.action_catalog import PASSIVE_ACTIONS, Action, _norm

# The largest relative reduction in risk assumed for a catalog action before it is
# measured. Retention campaigns rarely do better, so start modest.
MAX_ASSUMED_REDUCTION = 0.25


def assumed_reduction(impact_potential: float) -> float:
    """Relative drop in risk assumed for an action that has not been measured."""
    return MAX_ASSUMED_REDUCTION * max(0.0, min(1.0, float(impact_potential)))


class ImpactCalculator:
    """
    Expected impact of an action on positive-outcome probability.

    Uses base impact potential × driver relevance × risk band. Once an action has
    been measured against a holdout group, the measured effect replaces the guess.
    Raw "how many stayed" counts are never used: they reward actions aimed at
    customers who were staying anyway.
    """

    def __init__(self, effectiveness_data: Optional[dict[str, dict]] = None):
        self.effectiveness_data = effectiveness_data or {}

    def calculate_impact(
        self,
        action: Action,
        features: dict[str, Any],
        probability: float,
        feature_importance: Optional[dict[str, float]] = None,
        *,
        soft_case: bool = False,
    ) -> dict[str, Any]:
        base_impact = float(action.impact_potential)
        p = float(probability)
        learning_meta = self._learning_meta(action.code)

        relevance_multiplier = self._relevance_multiplier(
            action, feature_importance or {}
        )
        risk_multiplier = self._risk_multiplier(p)

        # Soft / low-trust cases: de-scale aggressive interventions slightly
        uncertainty_factor = 0.85 if soft_case and action.category == "save" else 1.0
        # Monitor action impact is intentionally tiny
        if action.code in PASSIVE_ACTIONS:
            impact_score = 0.08
            expected_reduction = 0.0
        elif learning_meta["applied"]:
            # Measured relative reduction, put on the same 0-1 scale as the guesses
            reduction = float(learning_meta["relative_reduction"])
            impact_score = max(0.0, min(1.0, reduction / MAX_ASSUMED_REDUCTION))
            expected_reduction = p * reduction
        else:
            impact_score = min(
                1.0, base_impact * relevance_multiplier * risk_multiplier * uncertainty_factor
            )
            expected_reduction = p * assumed_reduction(impact_score)
        new_p = max(0.0, min(1.0, p - expected_reduction))

        return {
            "impact_score": round(impact_score, 4),
            "expected_probability_reduction": round(expected_reduction, 4),
            "new_probability_estimate": round(new_p, 4),
            "probability_reduction_percent": round(
                (expected_reduction / p) * 100, 1
            )
            if p > 1e-6
            else 0.0,
            "learning": learning_meta,
            "components": {
                "base_impact": round(base_impact, 4),
                "relevance_multiplier": round(relevance_multiplier, 4),
                "risk_multiplier": round(risk_multiplier, 4),
                "uncertainty_factor": uncertainty_factor,
                "learning_applied": bool(learning_meta.get("applied")),
            },
        }

    def _learning_meta(self, action_code: str) -> dict[str, Any]:
        measured = self.effectiveness_data.get(action_code) or {}
        lift = measured.get("lift") or {}
        n = int(measured.get("n_outcomes") or 0)
        if lift.get("verdict") not in ("works", "harms", "unclear"):
            return {
                "applied": False,
                "n_outcomes": n,
                "learning_note": "Not measured yet. The estimate is an assumption.",
            }
        points = f"{lift['low'] * 100:+.0f} to {lift['high'] * 100:+.0f} points"
        note = {
            "works": f"Measured: fewer bad outcomes than the holdout ({points}).",
            "harms": f"Measured: more bad outcomes than the holdout ({points}). Avoid it.",
            "unclear": f"Measured: no clear difference from the holdout ({points}).",
        }[lift["verdict"]]
        return {
            "applied": True,
            "n_outcomes": n,
            "relative_reduction": measured["relative_reduction"],
            "measured_lift": lift,
            "learning_note": note,
        }

    def _relevance_multiplier(
        self, action: Action, feature_importance: dict[str, float]
    ) -> float:
        if not feature_importance or not action.target_features:
            return 1.0

        # Only count *risk-raising* magnitude for addressable levers
        positives = {
            k: v for k, v in feature_importance.items() if float(v) > 0
        }
        total = sum(abs(v) for v in positives.values()) or sum(
            abs(v) for v in feature_importance.values()
        ) or 1.0

        target_imp = 0.0
        for t in action.target_features:
            tn = _norm(t)
            for k, v in feature_importance.items():
                kn = _norm(k)
                if kn == tn or tn in kn or kn in tn:
                    target_imp += abs(float(v))
                    break

        ratio = min(1.0, target_imp / total)
        # 0.55 … 1.45
        return 0.55 + 0.9 * ratio

    def _risk_multiplier(self, probability: float) -> float:
        if probability >= 0.85:
            return 0.75
        if probability >= 0.65:
            return 0.95
        if probability >= 0.4:
            return 1.05
        if probability >= 0.2:
            return 0.95
        return 0.7  # already calm — little "save" room
