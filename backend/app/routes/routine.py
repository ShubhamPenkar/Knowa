"""The weekly routine: link a customer sheet, refresh it, and see the week's briefing."""

from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import rate_limit
from app.services.auth_service import AuthContext, require
from app.services.routine_service import RoutineService
from app.services.sheet_link import LinkError

router = APIRouter()

# Each check or refresh downloads a sheet, so keep them to a sensible number
FETCHES_PER_HOUR = 30


class LinkCheck(BaseModel):
    source_url: str = Field(min_length=8, max_length=2000)


class RoutineChanges(BaseModel):
    source_url: Optional[str] = Field(default=None, max_length=2000)
    id_column: Optional[str] = Field(default=None, max_length=100)
    name_column: Optional[str] = Field(default=None, max_length=210)
    value_column: Optional[str] = Field(default=None, max_length=100)
    capacity: Optional[int] = None
    weekly_email: Optional[bool] = None
    customer_worth: Optional[float] = None
    currency: Optional[str] = Field(default=None, max_length=3)


class SyncRequest(BaseModel):
    new_list: Optional[bool] = None
    brief: bool = False


def _fetch_allowed(db: Session, auth: AuthContext) -> None:
    if not rate_limit.take(db, "sheet", auth.org_id, limit=FETCHES_PER_HOUR, window=timedelta(hours=1)):
        raise HTTPException(status_code=429, detail="Too many sheet refreshes this hour. Try again later.")


def _run(work):
    try:
        return work()
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except (LinkError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/routine")
def get_routine(project_id: str, auth: AuthContext = Depends(require("view")), db: Session = Depends(get_db)):
    return _run(lambda: RoutineService(db, auth.org_id).status(project_id))


@router.post("/{project_id}/routine/check-link")
def check_link(
    project_id: str, body: LinkCheck,
    auth: AuthContext = Depends(require("write")), db: Session = Depends(get_db),
):
    service = RoutineService(db, auth.org_id)
    _run(lambda: service.routine(project_id))
    _fetch_allowed(db, auth)
    return _run(lambda: service.preview(body.source_url))


@router.put("/{project_id}/routine")
def save_routine(
    project_id: str, body: RoutineChanges,
    auth: AuthContext = Depends(require("write")), db: Session = Depends(get_db),
):
    changes = body.model_dump(exclude_unset=True)
    if changes.get("source_url"):
        _fetch_allowed(db, auth)
    return _run(lambda: RoutineService(db, auth.org_id).save(project_id, changes))


@router.post("/{project_id}/routine/sync")
def sync_routine(
    project_id: str, body: SyncRequest,
    auth: AuthContext = Depends(require("write")), db: Session = Depends(get_db),
):
    _fetch_allowed(db, auth)
    service = RoutineService(db, auth.org_id)
    user_id = auth.user.id if auth.user else None
    return _run(lambda: service.sync(project_id, new_list=body.new_list, brief=body.brief, user_id=user_id))


@router.get("/{project_id}/briefing")
def briefing(project_id: str, auth: AuthContext = Depends(require("view")), db: Session = Depends(get_db)):
    return _run(lambda: RoutineService(db, auth.org_id).briefing(project_id))
