"""Custom Actions API routes for SaaS."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.db.models import CustomAction
from app.services.auth_service import AuthContext, require

router = APIRouter()


class CreateActionRequest(BaseModel):
    code: str
    name: str
    description: str | None = None
    estimated_cost: float = 0
    estimated_impact: float = 0.5
    applicable_when: dict | None = None


class UpdateActionRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    estimated_cost: float | None = None
    estimated_impact: float | None = None
    applicable_when: dict | None = None


@router.post("")
def create_action(
    request: CreateActionRequest,
    auth: AuthContext = Depends(require("write")),
    db: Session = Depends(get_db)
):
    """Create custom action for organization."""
    # Check if code exists
    existing = db.query(CustomAction).filter(
        CustomAction.organization_id == auth.org_id,
        CustomAction.code == request.code
    ).first()
    
    if existing:
        raise HTTPException(status_code=400, detail=f"Action code '{request.code}' already exists")
    
    action = CustomAction(
        organization_id=auth.org_id,
        code=request.code,
        name=request.name,
        description=request.description,
        estimated_cost=request.estimated_cost,
        estimated_impact=request.estimated_impact,
        applicable_when=request.applicable_when,
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    
    return {
        "id": action.id,
        "code": action.code,
        "name": action.name,
        "description": action.description,
        "estimated_cost": action.estimated_cost,
        "estimated_impact": action.estimated_impact,
        "applicable_when": action.applicable_when,
        "created_at": action.created_at.isoformat(),
    }


@router.get("")
def list_actions(
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db)
):
    """List all custom actions."""
    actions = db.query(CustomAction).filter(
        CustomAction.organization_id == auth.org_id,
        CustomAction.is_active == True
    ).order_by(CustomAction.created_at.desc()).all()
    
    return [
        {
            "id": a.id,
            "code": a.code,
            "name": a.name,
            "description": a.description,
            "estimated_cost": a.estimated_cost,
            "estimated_impact": a.estimated_impact,
            "applicable_when": a.applicable_when,
            "created_at": a.created_at.isoformat(),
        }
        for a in actions
    ]


@router.get("/{action_id}")
def get_action(
    action_id: str,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db)
):
    """Get action details."""
    action = db.query(CustomAction).filter(
        CustomAction.id == action_id,
        CustomAction.organization_id == auth.org_id
    ).first()
    
    if not action:
        raise HTTPException(status_code=404, detail="Action not found")
    
    return {
        "id": action.id,
        "code": action.code,
        "name": action.name,
        "description": action.description,
        "estimated_cost": action.estimated_cost,
        "estimated_impact": action.estimated_impact,
        "applicable_when": action.applicable_when,
        "is_active": action.is_active,
        "created_at": action.created_at.isoformat(),
    }


@router.patch("/{action_id}")
def update_action(
    action_id: str,
    request: UpdateActionRequest,
    auth: AuthContext = Depends(require("write")),
    db: Session = Depends(get_db)
):
    """Update action."""
    action = db.query(CustomAction).filter(
        CustomAction.id == action_id,
        CustomAction.organization_id == auth.org_id
    ).first()
    
    if not action:
        raise HTTPException(status_code=404, detail="Action not found")
    
    updates = request.model_dump(exclude_unset=True)
    for key, value in updates.items():
        setattr(action, key, value)
    
    db.commit()
    db.refresh(action)
    
    return {
        "id": action.id,
        "code": action.code,
        "name": action.name,
        "description": action.description,
        "estimated_cost": action.estimated_cost,
        "estimated_impact": action.estimated_impact,
    }


@router.delete("/{action_id}")
def delete_action(
    action_id: str,
    auth: AuthContext = Depends(require("write")),
    db: Session = Depends(get_db)
):
    """Delete (deactivate) action."""
    action = db.query(CustomAction).filter(
        CustomAction.id == action_id,
        CustomAction.organization_id == auth.org_id
    ).first()
    
    if not action:
        raise HTTPException(status_code=404, detail="Action not found")
    
    action.is_active = False
    db.commit()
    
    return {"message": "Action deleted"}
