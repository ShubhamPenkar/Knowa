"""Dataset API routes for SaaS."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.assistant.planner import Planner, menu
from app.database import get_db
from app.db.models import Project
from app.insights import who_left
from app.insights.stands_out import stands_out
from app.schemas import (
    AnalysisExecutionRequest,
    AnalysisOpportunitiesResponse,
    BatchSemanticUpdate,
    ColumnSemanticUpdate,
    DatasetRelationshipResponse,
    DynamicIntelligenceResponse,
    InsightDetailResponse,
    ProductIntelligenceOverviewResponse,
    ProductIntelligenceRequest,
    RelationshipValidationRequest,
    SemanticProfileResponse,
)
from app.services.auth_service import AuthContext, require
from app.services.dataset_service import DatasetService
from app.services.dynamic_intelligence_service import DynamicIntelligenceService
from app.services.product_intelligence_service import ProductIntelligenceService
from app.services.relationship_service import DatasetRelationshipService

router = APIRouter()


class PlanRequest(BaseModel):
    problem: str = Field(default="", max_length=500)


@router.get("/problems")
def list_problems(auth: AuthContext = Depends(require("view"))):
    """The kinds of problem an owner can bring."""
    return menu()


@router.post("")
def upload_dataset(
    file: UploadFile = File(...),
    name: str = Form(...),
    description: str = Form(None),
    auth: AuthContext = Depends(require("write")),
    db: Session = Depends(get_db)
):
    """Upload a customer file, as CSV or Excel."""
    service = DatasetService(db, auth.org_id)
    dataset = service.upload_csv(file, name, description)
    profile = service.get_profile(dataset.id)

    return {
        "id": dataset.id,
        "name": dataset.name,
        "description": dataset.description,
        "row_count": dataset.row_count,
        "columns": dataset.columns,
        "sheet": dataset.sheet,
        "uploaded_at": dataset.uploaded_at.isoformat(),
        "profiling": {
            "excluded_as_id": (profile or {}).get("excluded_as_id", []),
            "dropped_as_constant": (profile or {}).get("dropped_as_constant", []),
            "warnings": (profile or {}).get("warnings", []),
            "blocking": (profile or {}).get("blocking", False),
        },
    }


@router.get("")
def list_datasets(
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db)
):
    """List all datasets."""
    service = DatasetService(db, auth.org_id)
    datasets = service.list_datasets()

    return [
        {
            "id": d.id,
            "name": d.name,
            "description": d.description,
            "row_count": d.row_count,
            "column_count": len(d.columns),
            "file_size": d.file_size,
            "uploaded_at": d.uploaded_at.isoformat(),
        }
        for d in datasets
    ]


@router.post("/relationships/validate", response_model=DatasetRelationshipResponse)
def validate_relationship(
    body: RelationshipValidationRequest,
    auth: AuthContext = Depends(require("write")),
    db: Session = Depends(get_db),
):
    """Validate a proposed join relationship against actual data and fan-out constraints."""
    service = DatasetRelationshipService(db, auth.org_id)
    rel = service.validate_relationship(
        source_dataset_id=body.source_dataset_id,
        source_column=body.source_column,
        target_dataset_id=body.target_dataset_id,
        target_column=body.target_column,
    )
    return rel.to_dict()


@router.get("/intelligence/overview", response_model=ProductIntelligenceOverviewResponse)
def get_product_intelligence_overview(
    refresh: bool = False,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Retrieve dynamic Product Intelligence overview across organization datasets."""
    service = ProductIntelligenceService(db, auth.org_id)
    return service.build_overview(refresh=refresh)


@router.post("/intelligence/overview", response_model=ProductIntelligenceOverviewResponse)
def query_product_intelligence_overview(
    body: Optional[ProductIntelligenceRequest] = None,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Retrieve filtered or refreshed Product Intelligence overview."""
    service = ProductIntelligenceService(db, auth.org_id)
    dataset_ids = body.dataset_ids if body else None
    refresh = body.refresh if body else False
    return service.build_overview(dataset_ids=dataset_ids, refresh=refresh)


@router.get("/{dataset_id}/intelligence", response_model=ProductIntelligenceOverviewResponse)
def get_single_dataset_intelligence(
    dataset_id: str,
    refresh: bool = False,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Retrieve Product Intelligence overview focused on a single dataset."""
    service = ProductIntelligenceService(db, auth.org_id)
    return service.build_overview(dataset_ids=[dataset_id], refresh=refresh)


@router.get("/{dataset_id}/stands-out")
def get_what_stands_out(
    dataset_id: str,
    outcome: Optional[str] = None,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """The biggest differences between customers it happened to and everyone else."""
    df = DatasetService(db, auth.org_id).load_dataframe(dataset_id)
    project = (
        db.query(Project)
        .filter(
            Project.organization_id == auth.org_id,
            Project.dataset_id == dataset_id,
            Project.problem_type != "regression",
        )
        .order_by(Project.created_at.desc())
        .first()
    )
    try:
        return stands_out(df, outcome, project)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/{dataset_id}/analysis-opportunities", response_model=AnalysisOpportunitiesResponse)
def get_dataset_analysis_opportunities(
    dataset_id: str,
    refresh: bool = False,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Retrieve ranked dynamic analysis opportunities for a dataset."""
    service = DynamicIntelligenceService(db, auth.org_id)
    return service.get_opportunities(dataset_id, refresh=refresh)


@router.post("/{dataset_id}/analyze", response_model=DynamicIntelligenceResponse)
def run_dataset_analysis(
    dataset_id: str,
    body: Optional[AnalysisExecutionRequest] = None,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Execute selected (or top) dynamic analyses and generate proactive insights."""
    service = DynamicIntelligenceService(db, auth.org_id)
    opportunity_ids = body.opportunity_ids if body else None
    top_n = body.top_n if body else 5
    refresh = body.refresh if body else False
    return service.run_analysis(
        dataset_id=dataset_id,
        opportunity_ids=opportunity_ids,
        top_n=top_n,
        refresh=refresh,
    )


@router.get("/{dataset_id}/insights", response_model=DynamicIntelligenceResponse)
def get_dataset_insights(
    dataset_id: str,
    refresh: bool = False,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Retrieve proactively ranked business insights for a dataset."""
    service = DynamicIntelligenceService(db, auth.org_id)
    return service.get_insights(dataset_id=dataset_id, refresh=refresh)


@router.get("/{dataset_id}/insights/{insight_id}", response_model=InsightDetailResponse)
def get_dataset_insight_detail(
    dataset_id: str,
    insight_id: str,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Retrieve complete explainability breakdown and evidence calculation for an insight."""
    service = DynamicIntelligenceService(db, auth.org_id)
    return service.get_insight_detail(dataset_id=dataset_id, insight_id=insight_id)




@router.get("/{dataset_id}")
def get_dataset(
    dataset_id: str,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db)
):
    """Get dataset details with columns."""
    service = DatasetService(db, auth.org_id)
    dataset = service.get_dataset(dataset_id)

    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    return {
        "id": dataset.id,
        "name": dataset.name,
        "description": dataset.description,
        "row_count": dataset.row_count,
        "columns": dataset.columns,
        "file_size": dataset.file_size,
        "uploaded_at": dataset.uploaded_at.isoformat(),
        "profiling": service.get_profile(dataset_id),
    }


@router.get("/{dataset_id}/profile")
def get_dataset_profile(
    dataset_id: str,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Return deterministic hygiene profile for a dataset."""
    service = DatasetService(db, auth.org_id)
    profile = service.get_profile(dataset_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Dataset not found")
    return profile


@router.post("/{dataset_id}/profile")
def trigger_dataset_profile(
    dataset_id: str,
    auth: AuthContext = Depends(require("write")),
    db: Session = Depends(get_db),
):
    """Trigger profiling or re-profiling of a dataset."""
    service = DatasetService(db, auth.org_id)
    return service.recompute_profile(dataset_id)


@router.get("/{dataset_id}/semantic-profile", response_model=SemanticProfileResponse)
def get_dataset_semantic_profile(
    dataset_id: str,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Return structured Phase 1 semantic data understanding profile for a dataset."""
    service = DatasetService(db, auth.org_id)
    return service.get_semantic_profile(dataset_id)


@router.get("/{dataset_id}/preview")
def preview_dataset(
    dataset_id: str,
    rows: int = 10,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db)
):
    """Get preview of dataset rows."""
    service = DatasetService(db, auth.org_id)
    return service.get_dataset_preview(dataset_id, rows)


@router.post("/{dataset_id}/plan")
def plan_analysis(
    dataset_id: str,
    request: PlanRequest,
    auth: AuthContext = Depends(require("write")),
    db: Session = Depends(get_db),
):
    """What Knowa would look at for a typed problem. Suggests only; nothing is created."""
    return Planner(db, auth.org_id).plan(dataset_id, request.problem)


@router.get("/{dataset_id}/who-left")
def guess_who_left(
    dataset_id: str,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db)
):
    """Which column says who left, if that is clear."""
    return who_left.guess(DatasetService(db, auth.org_id).load_dataframe(dataset_id))


@router.get("/{dataset_id}/columns/{column}")
def get_column_stats(
    dataset_id: str,
    column: str,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db)
):
    """Get detailed statistics for a column."""
    service = DatasetService(db, auth.org_id)
    return service.get_column_stats(dataset_id, column)


@router.delete("/{dataset_id}")
def delete_dataset(
    dataset_id: str,
    auth: AuthContext = Depends(require("admin")),
    db: Session = Depends(get_db)
):
    """Delete a dataset."""
    if not auth.has_scope("admin"):
        raise HTTPException(status_code=403, detail="Admin access required")

    service = DatasetService(db, auth.org_id)
    if not service.delete_dataset(dataset_id):
        raise HTTPException(status_code=404, detail="Dataset not found")

    return {"message": "Dataset deleted"}


@router.patch("/{dataset_id}/columns/{column}/semantic")
def update_column_semantic(
    dataset_id: str,
    column: str,
    update: ColumnSemanticUpdate,
    auth: AuthContext = Depends(require("write")),
    db: Session = Depends(get_db),
):
    """User correction for a column's semantic type, role, and business role."""
    service = DatasetService(db, auth.org_id)
    dataset = service.update_column_semantic(
        dataset_id=dataset_id,
        column_name=column,
        semantic_type=update.semantic_type,
        role=update.role,
        business_role=update.business_role,
        notes=update.notes,
    )
    col_meta = next((c for c in dataset.columns if c.get("name") == column), None)
    return {
        "dataset_id": dataset.id,
        "column": column,
        "updated": col_meta,
    }


@router.put("/{dataset_id}/semantics")
def batch_update_semantics(
    dataset_id: str,
    body: BatchSemanticUpdate,
    auth: AuthContext = Depends(require("write")),
    db: Session = Depends(get_db),
):
    """Batch update user corrections across multiple columns."""
    service = DatasetService(db, auth.org_id)
    corrections_dict = {
        col: {
            "semantic_type": upd.semantic_type,
            "role": upd.role,
            "business_role": upd.business_role,
            "notes": upd.notes,
        }
        for col, upd in body.corrections.items()
    }
    dataset = service.batch_update_semantics(dataset_id, corrections_dict)
    return {
        "dataset_id": dataset.id,
        "columns": dataset.columns,
    }

