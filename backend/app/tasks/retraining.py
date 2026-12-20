"""Scheduled champion/challenger retraining."""

from __future__ import annotations

import logging

from app.celery_app import celery
from app.config import get_settings
from app.database import SessionLocal
from app.db.models import Project
from app.services.project_service import ProjectService

logger = logging.getLogger(__name__)


@celery.task(name="app.tasks.retraining.retrain_ready_projects")
def retrain_ready_projects() -> dict[str, str]:
    """Retrain every project with enough new outcomes. Off unless AUTO_RETRAIN is set."""
    if not get_settings().auto_retrain:
        return {}
    results: dict[str, str] = {}
    with SessionLocal() as db:
        projects = (
            db.query(Project.id, Project.organization_id)
            .filter(Project.is_active.is_(True), Project.status == "ready")
            .all()
        )
        for project_id, org_id in projects:
            service = ProjectService(db, org_id)
            try:
                if service.retrain_status(project_id)["ready"]:
                    promoted = service.retrain(project_id)["promoted"]
                    results[project_id] = "promoted" if promoted else "kept current model"
            except ValueError as exc:
                results[project_id] = str(exc)
                logger.warning("Retraining skipped for %s: %s", project_id, exc)
    return results
