"""Weekly routine: refresh each linked customer sheet and email the briefing."""

from __future__ import annotations

from app.celery_app import celery
from app.database import SessionLocal
from app.services.routine_service import run_due


@celery.task(name="app.tasks.routine.run_weekly_routines")
def run_weekly_routines() -> dict[str, str]:
    """Runs daily; each linked sheet is refreshed once it is a week old."""
    with SessionLocal() as db:
        return run_due(db)
