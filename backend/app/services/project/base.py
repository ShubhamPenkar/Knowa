"""Shared state and helpers for the project service."""

from __future__ import annotations

import os
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Project, TrainedModel
from app.recommendations.domains import detect_domain

settings = get_settings()


def _json_safe(value: Any) -> Any:
    """Convert numpy/pandas scalars so SQLAlchemy JSON columns can serialize."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    try:
        if value is not None and not isinstance(value, (str, bytes, dict, list, tuple)) and pd.isna(value):
            return None
    except (ValueError, TypeError):
        pass
    return value


def project_domain(project: Project) -> str:
    """Which action catalog fits this project."""
    return detect_domain(
        feature_columns=project.feature_columns,
        project_name=project.name,
        target_column=project.target_column,
        target_description=project.target_description,
    )


class ProjectServiceBase:
    """Database session, tenancy and lookups used by every mixin."""

    def __init__(self, db: Session, org_id: str):
        self.db = db
        self.org_id = org_id
        self.model_dir = os.path.join(settings.model_path, "projects", org_id)
        os.makedirs(self.model_dir, exist_ok=True)

    def get_project(self, project_id: str) -> Optional[Project]:
        """Get project by ID."""
        return self.db.query(Project).filter(
            Project.id == project_id,
            Project.organization_id == self.org_id
        ).first()

    def get_active_model(self, project_id: str) -> Optional[TrainedModel]:
        """Get currently active model for project."""
        return self.db.query(TrainedModel).filter(
            TrainedModel.project_id == project_id,
            TrainedModel.is_active == True
        ).first()
