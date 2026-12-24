"""Project CRUD and workspace health."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional


from app.insights.people import personal_columns
from app.db.models import Dataset, Project, ProjectPrediction, TrainedModel
from app.ml.dataset_profiler import (
    ProfilingError,
    apply_feature_exclusions,
    profile_dataframe,
    suggest_positive_label,
)
from app.services.dataset_service import DatasetService
from app.services.project.base import ProjectServiceBase


_GOOD_OUTCOME = re.compile(
    r"convert|conversion|purchase|bought|\bbuy|subscribed?\b|upsell|upgrade|respond|response|"
    r"renewed|deposit|enrol|\bwon\b|retained|accepted|signed.?up",
    re.I,
)
_BAD_OUTCOME = re.compile(r"churn|unsubscrib|cancel|attrition|default|fraud|\blost\b|not[ _]", re.I)


def infer_direction(*texts: Optional[str]) -> str:
    """Guess whether the positive label is something to prevent or encourage."""
    text = " ".join(str(t or "") for t in texts).replace("_", " ")
    return "encourage" if _GOOD_OUTCOME.search(text) and not _BAD_OUTCOME.search(text) else "prevent"


class ProjectLifecycleMixin(ProjectServiceBase):
    def create_project(
        self,
        name: str,
        dataset_id: str,
        target_column: str,
        feature_columns: list[str],
        target_positive_label: str = "1",
        target_description: str = "outcome",
        problem_type: str = "binary_classification",
        description: Optional[str] = None,
        outcome_direction: Optional[str] = None,
        time_column: Optional[str] = None,
        allow_sensitive_features: bool = False,
    ) -> Project:
        """Create new prediction project (runs dataset profiler before save)."""
        dataset = self.db.query(Dataset).filter(
            Dataset.id == dataset_id,
            Dataset.organization_id == self.org_id,
        ).first()
        if not dataset:
            raise ValueError("Dataset not found")

        column_names = [col["name"] for col in dataset.columns]
        if target_column not in column_names:
            raise ValueError(f"Target column '{target_column}' not found in dataset")

        invalid_features = [f for f in feature_columns if f not in column_names]
        if invalid_features:
            raise ValueError(f"Feature columns not found: {invalid_features}")

        if target_column in feature_columns:
            raise ValueError("Target column cannot be in feature columns")

        if outcome_direction not in (None, "prevent", "encourage"):
            raise ValueError("outcome_direction must be 'prevent' or 'encourage'")
        if time_column:
            if time_column not in column_names:
                raise ValueError(f"Date column '{time_column}' not found in dataset")
            feature_columns = [f for f in feature_columns if f != time_column]

        dataset_service = DatasetService(self.db, self.org_id)
        df = dataset_service.load_dataframe(dataset_id)

        # Soft-adopt stale API default "1" only when a clear preferred label exists
        if problem_type != "regression":
            present = df[target_column].dropna().astype(str).unique().tolist()
            pos = str(target_positive_label)
            if pos not in present:
                suggested = suggest_positive_label(present)
                if pos == "1" and suggested is not None:
                    target_positive_label = suggested

        # Who someone is says nothing about what they'll do
        personal = personal_columns(df, feature_columns)
        feature_columns = [f for f in feature_columns if f not in personal]
        report = profile_dataframe(
            df,
            target_column=target_column,
            target_positive_label=(
                None if problem_type == "regression" else str(target_positive_label)
            ),
            problem_type=problem_type,
            feature_columns=list(feature_columns),
        )
        feature_columns = apply_feature_exclusions(list(feature_columns), report)
        if not feature_columns:
            raise ProfilingError(
                "All selected feature columns were excluded as identifiers or constants. "
                "Choose predictive features instead.",
                code="no_usable_features",
                blocking_issues=[
                    {
                        "code": "no_usable_features",
                        "excluded_as_id": report.excluded_as_id,
                        "dropped_as_constant": report.dropped_as_constant,
                    }
                ],
                warnings=report.warnings,
            )
        # Re-profile with cleaned features so ID exclusions don't false-block
        report = profile_dataframe(
            df,
            target_column=target_column,
            target_positive_label=(
                None if problem_type == "regression" else str(target_positive_label)
            ),
            problem_type=problem_type,
            feature_columns=list(feature_columns),
        )
        report.raise_if_blocking()

        feature_config = None
        if description:
            # Light B1 breadcrumb (preserved across train when feature_config is rebuilt)
            feature_config = {
                "intent": {
                    "source": "onboarding",
                    "target_description": target_description,
                    "problem_statement": str(description)[:500],
                }
            }

        project = Project(
            organization_id=self.org_id,
            dataset_id=dataset_id,
            name=name,
            description=description,
            target_column=target_column,
            target_positive_label=target_positive_label,
            target_description=target_description,
            problem_type=problem_type,
            feature_columns=feature_columns,
            feature_config=feature_config,
            status="draft",
            outcome_direction=outcome_direction
            or infer_direction(name, target_column, target_description, target_positive_label),
            time_column=time_column,
            allow_sensitive_features=allow_sensitive_features,
        )
        self.db.add(project)
        self.db.commit()
        self.db.refresh(project)
        return project

    def list_projects(self) -> list[Project]:
        """List all projects for organization."""
        return self.db.query(Project).filter(
            Project.organization_id == self.org_id,
            Project.is_active == True
        ).order_by(Project.created_at.desc()).all()

    def org_health(self, project_id: Optional[str] = None) -> dict[str, Any]:
        """
        Lightweight org pulse for the homepage strip:
        follow-ups due, soft/low-trust cases, ready-project guidance quality.

        soft_cases is scoped to the focus project (requested or primary ready)
        so the strip matches Cases → Don't act → Logged for that project.
        soft_cases_org is the org-wide total.
        """
        from app.services.decision_service import DecisionService

        portfolio = DecisionService(self.db, self.org_id).list_portfolio(limit=1)
        counts = portfolio.get("counts") or {}
        overdue = int(counts.get("overdue") or 0)
        due_now = int(counts.get("due_now") or 0)

        ready = (
            self.db.query(Project)
            .filter(
                Project.organization_id == self.org_id,
                Project.is_active == True,
                Project.status.in_(["ready", "trained"]),
            )
            .all()
        )
        ready_ids = [p.id for p in ready]

        soft_cases_org = 0
        if ready_ids:
            soft_cases_org = (
                self.db.query(ProjectPrediction)
                .filter(
                    ProjectPrediction.project_id.in_(ready_ids),
                    ProjectPrediction.low_confidence.is_(True),
                )
                .count()
            )

        focus_id = None
        if project_id and project_id in ready_ids:
            focus_id = project_id
        elif ready_ids:
            focus_id = ready_ids[0]

        soft_cases = 0
        if focus_id:
            soft_cases = (
                self.db.query(ProjectPrediction)
                .filter(
                    ProjectPrediction.project_id == focus_id,
                    ProjectPrediction.low_confidence.is_(True),
                )
                .count()
            )

        # Rough model health from latest trained models
        rough = 0
        solid = 0
        for p in ready:
            tm = (
                self.db.query(TrainedModel)
                .filter(
                    TrainedModel.project_id == p.id,
                    TrainedModel.is_active == True,
                )
                .order_by(TrainedModel.trained_at.desc())
                .first()
            )
            if not tm:
                continue
            if p.problem_type == "regression":
                r2 = tm.r2_score
                if r2 is not None and float(r2) < 0.2:
                    rough += 1
                elif r2 is not None and float(r2) >= 0.5:
                    solid += 1
            else:
                score = tm.auc_roc if tm.auc_roc is not None else tm.accuracy
                if score is not None and float(score) < 0.6:
                    rough += 1
                elif score is not None and float(score) >= 0.7:
                    solid += 1

        due_attention = overdue + due_now
        bits = []
        if due_attention:
            bits.append(f"{due_attention} follow-up(s) need check-in")
        if soft_cases_org:
            bits.append(
                f"{soft_cases_org} don't-act case(s) logged — review before big spends"
            )
        if rough:
            bits.append(f"{rough} project(s) look like a rough guide")
        if not bits:
            bits.append(
                "Nothing needs attention."
            )

        return {
            "layer": "org_health",
            "counts": {
                "overdue": overdue,
                "due_now": due_now,
                "due_attention": due_attention,
                "soft_cases": soft_cases,
                "soft_cases_org": soft_cases_org,
                "ready_projects": len(ready),
                "rough_models": rough,
                "solid_models": solid,
            },
            "plain_summary": " · ".join(bits),
            "primary_project_id": focus_id,
        }

    def update_project(self, project_id: str, updates: dict[str, Any]) -> Project:
        """Update project configuration."""
        project = self.get_project(project_id)
        if not project:
            raise ValueError("Project not found")
        
        allowed_fields = ["name", "description", "target_positive_label", "target_description", 
                          "feature_columns", "feature_config", "model_type",
                          "outcome_direction", "time_column", "allow_sensitive_features"]
        
        # If feature list updated, strip ID/constant via profiler
        if "feature_columns" in updates and updates["feature_columns"] is not None:
            dataset_service = DatasetService(self.db, self.org_id)
            df = dataset_service.load_dataframe(project.dataset_id)
            feats = list(updates["feature_columns"])
            report = profile_dataframe(
                df,
                target_column=project.target_column,
                target_positive_label=(
                    updates.get("target_positive_label", project.target_positive_label)
                    if project.problem_type != "regression"
                    else None
                ),
                problem_type=project.problem_type,
                feature_columns=feats,
            )
            cleaned = apply_feature_exclusions(feats, report)
            if not cleaned:
                raise ProfilingError(
                    "All selected feature columns were excluded as identifiers or constants. "
                    "Choose predictive features instead.",
                    code="no_usable_features",
                    blocking_issues=[{"code": "no_usable_features"}],
                    warnings=report.warnings,
                )
            updates = {**updates, "feature_columns": cleaned}

        # If positive label updated, must appear in data (profiler hard-block)
        if "target_positive_label" in updates and updates["target_positive_label"] is not None:
            if project.problem_type != "regression":
                dataset_service = DatasetService(self.db, self.org_id)
                df = dataset_service.load_dataframe(project.dataset_id)
                report = profile_dataframe(
                    df,
                    target_column=project.target_column,
                    target_positive_label=str(updates["target_positive_label"]),
                    problem_type=project.problem_type,
                )
                report.raise_if_blocking()

        for field, value in updates.items():
            if field in allowed_fields:
                setattr(project, field, value)
        
        project.updated_at = datetime.utcnow()
        self.db.commit()
        self.db.refresh(project)
        return project

    def delete_project(self, project_id: str) -> bool:
        """Soft delete project."""
        project = self.get_project(project_id)
        if not project:
            return False
        project.is_active = False
        self.db.commit()
        return True
