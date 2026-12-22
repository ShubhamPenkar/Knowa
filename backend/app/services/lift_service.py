"""Reads holdout results from the database and turns them into per-action evidence."""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import (
    ActionEconomics,
    CustomAction,
    Decision,
    Project,
    ProjectPrediction,
    ProjectRoutine,
    ScoringRun,
)
from app.ml.lift import Arm, blended_reduction, customers_needed, measure
from app.recommendations.action_catalog import (
    PASSIVE_ACTIONS,
    Action,
    action_from_custom,
    get_action,
    get_all_actions,
)
from app.recommendations.impact_calculator import assumed_reduction
from app.services.project.base import project_domain

# Placeholder money cost of the most expensive catalog action, until the team sets its own
ASSUMED_TOP_COST = 100.0
# Planning figure: a solid but ordinary campaign cuts bad outcomes by about this much
TYPICAL_REDUCTION = 0.15
# Below this share of follow-ups, a difference is unlikely to be the campaign's doing
LOW_FOLLOW_UP = 0.5


class LiftService:
    def __init__(self, db: Session, org_id: str):
        self.db = db
        self.org_id = org_id

    # ----------------------------------------------------------------- actions

    def _custom_actions(self, *, active_only: bool) -> list[CustomAction]:
        query = self.db.query(CustomAction).filter(CustomAction.organization_id == self.org_id)
        if active_only:
            query = query.filter(CustomAction.is_active.is_(True))
        return query.all()

    def actions(self, project: Project) -> list[dict[str, Any]]:
        """Every action the team could plan, with its cost and expected effect."""
        set_costs = {
            e.action_code: e.unit_cost
            for e in self.db.query(ActionEconomics).filter(
                ActionEconomics.project_id == project.id
            )
        }
        measured = self.by_action(project)

        candidates: list[tuple[Action, float, str]] = [
            (a, a.base_cost * ASSUMED_TOP_COST, "assumed")
            for a in get_all_actions(project_domain(project))
            if a.code not in PASSIVE_ACTIONS
        ]
        known = {a.code for a, _, _ in candidates}
        for c in self._custom_actions(active_only=True):
            if c.code in known:
                continue
            action = action_from_custom(
                code=c.code,
                name=c.name,
                description=c.description or "",
                estimated_cost=c.estimated_cost or 0.0,
                estimated_impact=0.5 if c.estimated_impact is None else c.estimated_impact,
            )
            candidates.append((action, float(c.estimated_cost or 0.0), "set"))

        rows = []
        for action, cost, source in candidates:
            if action.code in set_costs:
                cost, source = set_costs[action.code], "set"
            evidence = measured.get(action.code)
            assumed = assumed_reduction(action.impact_potential)
            rows.append(
                {
                    "action": action,
                    "action_code": action.code,
                    "action_name": action.name,
                    "unit_cost": float(cost),
                    "cost_source": source,
                    "assumed_reduction": assumed,
                    "expected_reduction": evidence["relative_reduction"] if evidence else assumed,
                    "evidence": evidence["lift"] if evidence else None,
                }
            )
        return rows

    def set_costs(self, project: Project, costs: dict[str, float]) -> None:
        unknown = set(costs) - {a["action_code"] for a in self.actions(project)}
        if unknown:
            raise ValueError(f"Unknown actions: {sorted(unknown)}")
        if any(c < 0 for c in costs.values()):
            raise ValueError("Costs can't be negative")
        existing = {
            e.action_code: e
            for e in self.db.query(ActionEconomics).filter(
                ActionEconomics.project_id == project.id
            )
        }
        for code, cost in costs.items():
            row = existing.get(code)
            if not row:
                row = ActionEconomics(
                    organization_id=self.org_id, project_id=project.id, action_code=code
                )
                self.db.add(row)
            row.unit_cost = float(cost)
        self.db.commit()

    # ---------------------------------------------------------------- evidence

    def _cells(self, project_id: str, run_id: Optional[str] = None) -> list[Any]:
        """Randomized customers counted by action, holdout share, group and outcome."""
        P = ProjectPrediction
        query = (
            self.db.query(
                P.planned_action_code.label("action"),
                ScoringRun.holdout_fraction.label("share"),
                P.arm.label("arm"),
                P.actual_outcome.label("outcome"),
                func.count(P.id).label("n"),
                func.sum(P.probability).label("expected_bad"),
                func.sum(P.customer_value).label("value"),
            )
            .join(ScoringRun, ScoringRun.id == P.scoring_run_id)
            .filter(
                P.project_id == project_id,
                P.newly_randomized.is_(True),
                P.arm.in_(["treat", "holdout"]),
            )
        )
        if run_id:
            query = query.filter(P.scoring_run_id == run_id)
        return query.group_by(
            P.planned_action_code, ScoringRun.holdout_fraction, P.arm, P.actual_outcome
        ).all()

    @staticmethod
    def _strata(cells: list[Any]) -> list[tuple[Arm, Arm]]:
        """(treated, holdout) counts for each holdout share that was used."""
        strata: dict[float, dict[str, Arm]] = {}
        for c in cells:
            arm = strata.setdefault(c.share, {"treat": Arm(), "holdout": Arm()})[c.arm]
            arm.assigned += c.n
            if c.outcome in ("positive", "negative"):
                arm.known += c.n
                arm.bad += c.n if c.outcome == "positive" else 0
        return [(s["treat"], s["holdout"]) for s in strata.values()]

    def by_action(self, project: Project) -> dict[str, dict[str, Any]]:
        """Evidence per planned action, only for actions that were randomized."""
        cells = self._cells(project.id)
        if not cells:
            return {}
        domain = project_domain(project)
        custom = {c.code: c for c in self._custom_actions(active_only=False)}
        out = {}
        for code in sorted({c.action for c in cells if c.action}):
            mine = [c for c in cells if c.action == code]
            strata = self._strata(mine)
            treated = sum((t for t, _ in strata), Arm())
            holdout = sum((h for _, h in strata), Arm())
            lift = measure(strata)

            action = custom.get(code) or get_action(code, domain=domain)
            potential = getattr(action, "impact_potential", None)
            if potential is None:
                potential = getattr(action, "estimated_impact", None)
            assumed = assumed_reduction(0.5 if potential is None else potential)
            expected_rate = sum(c.expected_bad or 0.0 for c in mine) / sum(c.n for c in mine)
            out[code] = {
                "action_name": action.name if action else code,
                "lift": lift.to_dict(),
                "assumed_reduction": assumed,
                "relative_reduction": blended_reduction(
                    assumed, treated, holdout, expected_rate, lift.lift
                ),
                "n_outcomes": treated.known + holdout.known,
            }
        return out

    def _follow_up_warnings(
        self, project_id: str, run_id: Optional[str], assigned: dict[str, int]
    ) -> list[str]:
        """Was the plan followed? Compares groups as assigned with recorded follow-ups."""
        P = ProjectPrediction
        query = (
            self.db.query(P.arm, func.count(func.distinct(P.id)))
            .join(Decision, Decision.prediction_id == P.id)
            .filter(
                P.project_id == project_id,
                P.newly_randomized.is_(True),
                Decision.status.notin_(("cancelled", "proposed")),
            )
        )
        if run_id:
            query = query.filter(P.scoring_run_id == run_id)
        followed = dict(query.group_by(P.arm).all())
        warnings = []
        done, planned = followed.get("treat", 0), assigned["treat"]
        if planned and done / planned < LOW_FOLLOW_UP:
            warnings.append(
                f"Only {done:,} of {planned:,} customers to contact have a follow-up recorded. "
                "If the rest weren't contacted, this difference isn't evidence about contact."
            )
        if followed.get("holdout"):
            warnings.append(
                f"{followed['holdout']:,} holdout customers were contacted anyway, "
                "which makes the effect look smaller than it is."
            )
        return warnings

    def report(self, project: Project, run_id: Optional[str] = None) -> dict[str, Any]:
        """Overall effect, what it was worth, and the per-action breakdown."""
        cells = self._cells(project.id, run_id)
        routine = self.db.query(ProjectRoutine).filter(ProjectRoutine.project_id == project.id).first()
        overall = measure(self._strata(cells))
        treated = overall.treated["assigned"]
        total = treated + overall.holdout["assigned"]

        impact = None
        if overall.verdict != "not_enough_data":
            value = sum(c.value or 0.0 for c in cells if c.arm == "treat")
            if not value and routine and routine.customer_worth:
                # No amount per customer in the data: use what the owner says one is worth
                value = routine.customer_worth * treated
            edges = {"": overall.lift, "_low": overall.low, "_high": overall.high}
            impact = {f"prevented{k}": v * treated for k, v in edges.items()}
            impact |= {f"value{k}": v * value if value else None for k, v in edges.items()}

        needed = None
        if total and 0 < treated < total:
            needed = customers_needed(
                sum(c.expected_bad or 0.0 for c in cells) / total,
                TYPICAL_REDUCTION,
                1 - treated / total,
            )
        actions = [{"action_code": code, **e} for code, e in self.by_action(project).items()]
        summary = overall.to_dict()
        if overall.verdict != "not_enough_data":
            summary["warnings"] = summary["warnings"] + self._follow_up_warnings(
                project.id, run_id, {"treat": treated, "holdout": total - treated}
            )
        return {
            "overall": summary,
            "impact": impact,
            "customers_needed": needed,
            "customers_so_far": total,
            "currency": routine.currency if routine else None,
            "actions": sorted(actions, key=lambda a: -a["n_outcomes"]),
        }
