"""Message drafts and questions, answered from numbers Knowa already calculated."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.assistant.client import AssistantUnavailable, available
from app.assistant.service import AssistantService
from app.database import get_db
from app.services.auth_service import AuthContext, require

router = APIRouter()
status_router = APIRouter()


class DraftRequest(BaseModel):
    channel: Literal["call", "email", "text"] = "email"


class GroupDraftRequest(DraftRequest):
    group: str = Field(min_length=1, max_length=300)


class QuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


def _run(work):
    try:
        return work()
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AssistantUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))


@status_router.get("")
def status(auth: AuthContext = Depends(require("view"))):
    return {"available": available()}


@router.post("/{project_id}/customers/{prediction_id}/draft")
def draft_message(
    project_id: str,
    prediction_id: str,
    request: DraftRequest,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    service = AssistantService(db, auth.org_id)
    return _run(lambda: service.draft(project_id, prediction_id, request.channel))


@router.post("/{project_id}/lists/{run_id}/draft")
def draft_group_message(
    project_id: str,
    run_id: str,
    request: GroupDraftRequest,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    service = AssistantService(db, auth.org_id)
    return _run(
        lambda: service.draft_for_group(project_id, run_id, request.group, request.channel)
    )


@router.post("/{project_id}/ask")
def ask(
    project_id: str,
    request: QuestionRequest,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    service = AssistantService(db, auth.org_id)
    return _run(lambda: service.answer(project_id, request.question))
