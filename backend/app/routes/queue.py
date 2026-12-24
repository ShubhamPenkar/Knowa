"""Live customer lists, holdout results and retraining."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.auth_service import AuthContext, require
from app.services.dataset_service import read_table_upload
from app.services.project.training import TrainingInProgress
from app.services.queue_service import QueueService

router = APIRouter()


class CommitRequest(BaseModel):
    prediction_ids: Optional[list[str]] = None
    top_n: Optional[int] = Field(default=None, ge=1)
    group: Optional[str] = Field(default=None, max_length=300)
    assignee_user_id: Optional[str] = None


class UndoRequest(BaseModel):
    prediction_ids: list[str] = Field(min_length=1, max_length=500)


class FirstFileRequest(BaseModel):
    id_column: Optional[str] = None
    name_column: Optional[str] = Field(default=None, max_length=210)
    capacity: Optional[int] = Field(default=None, ge=1)
    holdout_fraction: float = Field(default=0.1, ge=0, le=0.5)
    outcome_window_days: Literal[30, 60, 90] = 60


class CostsRequest(BaseModel):
    costs: dict[str, float]


def _service(scopes: tuple[str, ...]):
    def build(auth: AuthContext = Depends(require(*scopes)), db: Session = Depends(get_db)):
        return QueueService(db, auth.org_id), auth

    return build


reader = _service(("view",))
writer = _service(("write",))
feeder = _service(("write", "predict"))
trainer = _service(("train",))


def _guard(work):
    """Translate service errors into HTTP ones."""
    try:
        return work()
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TrainingInProgress as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{project_id}/lists")
def upload_customers(
    project_id: str,
    file: UploadFile = File(...),
    id_column: str = Form(...),
    name: str = Form(""),
    name_column: Optional[str] = Form(None),
    value_column: Optional[str] = Form(None),
    capacity: Optional[int] = Form(None),
    holdout_fraction: float = Form(0.1),
    outcome_window_days: int = Form(60),
    ctx=Depends(feeder),
):
    """Score and rank current customers, then hold a random share back."""
    service, auth = ctx
    return _guard(
        lambda: service.describe(
            service.create_run(
                project_id,
                read_table_upload(file),
                name=name,
                id_column=id_column,
                name_column=name_column or None,
                value_column=value_column or None,
                capacity=capacity,
                holdout_fraction=holdout_fraction,
                outcome_window_days=outcome_window_days,
                user_id=auth.user.id if auth.user else None,
            )
        )
    )


@router.post("/{project_id}/lists/check-file")
def check_file(project_id: str, file: UploadFile = File(...), ctx=Depends(feeder)):
    """Read a file's columns before using it. Nothing is saved."""
    service, _ = ctx
    return _guard(lambda: service.check_file(project_id, read_table_upload(file)))


@router.get("/{project_id}/first-file")
def first_file(project_id: str, ctx=Depends(reader)):
    """Columns of the file Knowa learned from, to rank its current customers."""
    service, _ = ctx
    return _guard(lambda: service.first_file_columns(project_id))


@router.post("/{project_id}/lists/from-first-file")
def rank_first_file(project_id: str, body: FirstFileRequest, ctx=Depends(feeder)):
    """Rank the customers in the first file who haven't left, with honest scores."""
    service, auth = ctx
    return _guard(
        lambda: service.describe(
            service.create_run_from_first_file(
                project_id,
                **body.model_dump(),
                user_id=auth.user.id if auth.user else None,
            )
        )
    )


@router.get("/{project_id}/lists")
def list_lists(project_id: str, ctx=Depends(reader)):
    service, _ = ctx
    return _guard(lambda: service.list_runs(project_id))


@router.get("/{project_id}/lists/{run_id}/customers")
def list_customers(
    project_id: str,
    run_id: str,
    arm: Optional[Literal["treat", "holdout", "none"]] = None,
    limit: int = 50,
    offset: int = 0,
    todo: bool = False,
    search: Optional[str] = Query(default=None, max_length=100),
    group: Optional[str] = Query(default=None, max_length=300),
    ctx=Depends(reader),
):
    service, _ = ctx
    return _guard(
        lambda: service.customers(
            service.run(project_id, run_id),
            arm=arm,
            limit=limit,
            offset=offset,
            todo=todo,
            search=search,
            group=group,
        )
    )


@router.get("/{project_id}/lists/{run_id}/groups")
def list_groups(project_id: str, run_id: str, ctx=Depends(reader)):
    """People still to contact, grouped by the response that suits them."""
    service, _ = ctx
    return _guard(lambda: service.groups(service.run(project_id, run_id)))


@router.post("/{project_id}/lists/{run_id}/follow-ups/undo")
def undo_follow_ups(project_id: str, run_id: str, request: UndoRequest, ctx=Depends(writer)):
    """Put people just marked as contacted back on the list."""
    service, auth = ctx
    return _guard(
        lambda: service.undo_commit(
            service.run(project_id, run_id),
            request.prediction_ids,
            actor_user_id=auth.user.id if auth.user else None,
        )
    )


@router.get("/{project_id}/lists/{run_id}/download")
def download_list(
    project_id: str,
    run_id: str,
    group: Optional[str] = Query(default=None, max_length=300),
    ctx=Depends(reader),
):
    """The people to contact, or one response group, as a CSV file."""
    service, _ = ctx
    text = _guard(lambda: service.export_to_contact(service.run(project_id, run_id), group))
    return Response(
        "\ufeff" + text,  # so Excel reads names in any language
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="who-to-contact.csv"'},
    )


@router.get("/{project_id}/customers/{prediction_id}")
def get_customer(project_id: str, prediction_id: str, ctx=Depends(reader)):
    service, _ = ctx
    return _guard(lambda: service.customer(project_id, prediction_id))


@router.post("/{project_id}/lists/{run_id}/follow-ups")
def open_follow_ups(
    project_id: str, run_id: str, request: CommitRequest, ctx=Depends(writer)
):
    """Open follow-ups for chosen customers, or for the next N to contact."""
    service, auth = ctx
    return _guard(
        lambda: service.commit(
            service.run(project_id, run_id),
            prediction_ids=request.prediction_ids,
            top_n=request.top_n,
            group=request.group,
            assignee_user_id=request.assignee_user_id,
            actor_user_id=auth.user.id if auth.user else None,
        )
    )


@router.post("/{project_id}/lists/{run_id}/outcomes")
def upload_outcomes(
    project_id: str,
    run_id: str,
    file: UploadFile = File(...),
    id_column: str = Form(...),
    outcome_column: str = Form(...),
    ctx=Depends(feeder),
):
    """Log what happened to everyone on the list, contacted or not."""
    service, _ = ctx
    return _guard(
        lambda: service.record_outcomes(
            service.run(project_id, run_id),
            read_table_upload(file),
            id_column=id_column,
            outcome_column=outcome_column,
        )
    )


@router.get("/{project_id}/results")
def results(project_id: str, list_id: Optional[str] = None, ctx=Depends(reader)):
    """Did contacting customers change anything? Contacted versus holdout."""
    service, _ = ctx

    def work():
        if list_id:
            service.run(project_id, list_id)
        return service.lift.report(service.project(project_id), list_id)

    return _guard(work)


@router.get("/{project_id}/track-record")
def track_record(project_id: str, ctx=Depends(reader)):
    """Whether customers ranked riskiest on a finished list really did it."""
    service, _ = ctx
    return _guard(lambda: service.track_record(project_id))


@router.get("/{project_id}/action-costs")
def action_costs(project_id: str, ctx=Depends(reader)):
    service, _ = ctx
    return _guard(
        lambda: [
            {k: v for k, v in a.items() if k != "action"}
            for a in service.lift.actions(service.project(project_id))
        ]
    )


@router.put("/{project_id}/action-costs")
def set_action_costs(project_id: str, request: CostsRequest, ctx=Depends(writer)):
    service, _ = ctx
    _guard(lambda: service.lift.set_costs(service.project(project_id), request.costs))
    return action_costs(project_id, ctx)


@router.get("/{project_id}/retraining")
def retraining_status(project_id: str, ctx=Depends(reader)):
    service, _ = ctx
    return _guard(lambda: service.projects.retrain_status(service.project(project_id).id))


@router.post("/{project_id}/retraining")
def retrain(project_id: str, ctx=Depends(trainer)):
    """Train a challenger on new outcomes. It goes live only if it beats the current model."""
    service, _ = ctx
    return _guard(lambda: service.projects.retrain(service.project(project_id).id))
