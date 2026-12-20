"""Authentication API routes for SaaS."""

import logging
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.services import rate_limit
from app.services.auth_service import AuthContext, AuthService, get_auth_context, require
from app.services.email_service import email_enabled, send_email

router = APIRouter()
logger = logging.getLogger(__name__)

RESET_WINDOW = timedelta(hours=1)
RESETS_PER_ACCOUNT = 3
RESETS_PER_ADDRESS = 20


# =============================================================================
# Request/Response Models
# =============================================================================

class SignupRequest(BaseModel):
    organization_name: str
    organization_slug: str
    industry: str | None = None
    email: EmailStr
    password: str
    name: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict
    organization: dict


class CreateAPIKeyRequest(BaseModel):
    name: str
    scopes: list[str] = ["predict"]


class APIKeyResponse(BaseModel):
    id: str
    key: str
    name: str
    scopes: list[str]
    created_at: str


class InviteRequest(BaseModel):
    email: EmailStr
    role: str = "member"


class AcceptInviteRequest(BaseModel):
    token: str
    name: str
    password: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    password: str


class MemberStatusRequest(BaseModel):
    is_active: bool


class UpdateProfileRequest(BaseModel):
    name: str


class UpdateOrganizationRequest(BaseModel):
    name: str | None = None
    industry: str | None = None


def _org_payload(org) -> dict:
    return {
        "id": org.id,
        "name": org.name,
        "slug": org.slug,
        "plan": org.plan,
        "industry": org.industry,
    }


def _user_payload(user) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
    }


# =============================================================================
# Routes
# =============================================================================

@router.post("/signup", response_model=TokenResponse)
def signup(request: SignupRequest, db: Session = Depends(get_db)):
    """
    Create new organization and admin user.
    Returns JWT token for immediate login.
    """
    auth_service = AuthService(db)
    
    try:
        org, user = auth_service.signup(
            organization_name=request.organization_name,
            organization_slug=request.organization_slug,
            industry=request.industry,
            email=request.email,
            password=request.password,
            name=request.name,
        )

        # Generate token
        token = auth_service.create_token(user)
        
        return {
            "access_token": token,
            "token_type": "bearer",
            "user": _user_payload(user),
            "organization": _org_payload(org),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/login", response_model=TokenResponse)
def login(request: LoginRequest, http: Request, db: Session = Depends(get_db)):
    """Login and get JWT token. Wrong passwords are limited per account and per address."""
    from app.db.models import Organization

    auth_service = AuthService(db)
    settings = get_settings()
    window = timedelta(minutes=settings.login_window_minutes)
    by_address = rate_limit.take(
        db, "login-address", rate_limit.client_address(http),
        limit=settings.login_attempts_per_address, window=window,
    )
    if not by_address or not rate_limit.take(
        db, "login-account", request.email,
        limit=settings.login_attempts_per_account, window=window,
    ):
        raise rate_limit.too_many(window)
    user, token = auth_service.authenticate_user(request.email, request.password)
    # Only failures count. The address keeps its other failures: one good login
    # must not let someone carry on guessing at other accounts.
    rate_limit.clear(db, "login-account", request.email)
    rate_limit.give_back(db, by_address)

    org = db.query(Organization).filter(Organization.id == user.organization_id).first()
    if not org:
        raise HTTPException(status_code=401, detail="Organization not found")

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _user_payload(user),
        "organization": _org_payload(org),
    }


@router.get("/me")
def get_current_user(auth: AuthContext = Depends(get_auth_context)):
    """Get current authenticated user/organization."""
    return {
        "organization": _org_payload(auth.organization),
        "user": _user_payload(auth.user) if auth.user else None,
        "api_key": {
            "id": auth.api_key.id if auth.api_key else None,
            "name": auth.api_key.name if auth.api_key else None,
        } if auth.api_key else None,
        "scopes": auth.scopes,
    }


@router.patch("/me")
def update_current_user(
    request: UpdateProfileRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    """Update the signed-in user's profile (display name)."""
    if not auth.user:
        raise HTTPException(status_code=403, detail="User session required")
    auth_service = AuthService(db)
    try:
        user = auth_service.update_user_profile(auth.user.id, name=request.name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"user": _user_payload(user)}


@router.patch("/organization")
def update_organization(
    request: UpdateOrganizationRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    """Update workspace name / industry (owner or admin)."""
    if not auth.user:
        raise HTTPException(status_code=403, detail="User session required")
    if auth.user.role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="Owner or admin access required")
    if request.name is None and request.industry is None:
        raise HTTPException(status_code=400, detail="Nothing to update")

    auth_service = AuthService(db)
    try:
        org = auth_service.update_organization(
            auth.org_id,
            name=request.name,
            industry=request.industry,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"organization": _org_payload(org)}


@router.get("/members")
def list_org_members(
    include_disabled: bool = False,
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db),
):
    """Active org members for assignee pickers."""
    from app.db.models import User

    query = db.query(User).filter(User.organization_id == auth.org_id)
    if not (include_disabled and auth.has_scope("admin")):
        query = query.filter(User.is_active.is_(True))
    rows = query.order_by(User.name.asc()).all()
    return {
        "n": len(rows),
        "members": [
            {
                "id": u.id,
                "name": u.name,
                "email": u.email,
                "role": u.role,
                "is_active": u.is_active,
            }
            for u in rows
        ],
    }


@router.post("/api-keys", response_model=APIKeyResponse)
def create_api_key(
    request: CreateAPIKeyRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db)
):
    """Create new API key for organization."""
    if not auth.has_scope("admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    
    auth_service = AuthService(db)
    try:
        api_key, secret = auth_service.create_api_key(
            org_id=auth.org_id,
            name=request.name,
            scopes=request.scopes,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    return {
        "id": api_key.id,
        "key": secret,  # Only shown once!
        "name": api_key.name,
        "scopes": api_key.scopes,
        "created_at": api_key.created_at.isoformat(),
    }


@router.get("/api-keys")
def list_api_keys(
    auth: AuthContext = Depends(require("view")),
    db: Session = Depends(get_db)
):
    """List API keys (without revealing full key)."""
    from app.db.models import APIKey
    
    keys = db.query(APIKey).filter(
        APIKey.organization_id == auth.org_id,
        APIKey.is_active == True
    ).all()
    
    return [
        {
            "id": k.id,
            "name": k.name,
            "key_prefix": (k.key_prefix or "di_") + "...",
            "scopes": k.scopes,
            "last_used": k.last_used.isoformat() if k.last_used else None,
            "created_at": k.created_at.isoformat(),
        }
        for k in keys
    ]


@router.delete("/api-keys/{key_id}")
def revoke_api_key(
    key_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db)
):
    """Revoke an API key."""
    if not auth.has_scope("admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    
    from app.db.models import APIKey
    
    key = db.query(APIKey).filter(
        APIKey.id == key_id,
        APIKey.organization_id == auth.org_id
    ).first()
    
    if not key:
        raise HTTPException(status_code=404, detail="API key not found")
    
    key.is_active = False
    db.commit()
    
    return {"message": "API key revoked"}


@router.post("/invitations")
def invite_member(
    request: InviteRequest,
    auth: AuthContext = Depends(require("admin")),
    db: Session = Depends(get_db),
):
    """Create an invite link. Knowa does not send email: share the link yourself."""
    try:
        invite, token = AuthService(db).create_invitation(
            org_id=auth.org_id,
            email=request.email,
            role=request.role,
            invited_by=auth.user.id if auth.user else None,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "id": invite.id,
        "email": invite.email,
        "role": invite.role,
        "token": token,  # Only shown once!
        "expires_at": invite.expires_at.isoformat(),
    }


@router.post("/invitations/lookup")
def lookup_invitation(request: dict, db: Session = Depends(get_db)):
    """Show who an invite is for, before the person sets a password."""
    from app.db.models import Organization

    try:
        invite = AuthService(db).find_open_invitation(str(request.get("token") or ""))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    org = db.get(Organization, invite.organization_id)
    return {"email": invite.email, "role": invite.role, "organization": org.name if org else ""}


@router.post("/invitations/accept", response_model=TokenResponse)
def accept_invitation(request: AcceptInviteRequest, db: Session = Depends(get_db)):
    """Create the invited account and sign in."""
    from app.db.models import Organization

    service = AuthService(db)
    try:
        user = service.accept_invitation(
            token=request.token, name=request.name, password=request.password
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    org = db.get(Organization, user.organization_id)
    return {
        "access_token": service.create_token(user),
        "token_type": "bearer",
        "user": _user_payload(user),
        "organization": _org_payload(org),
    }


def _email_reset_link(bind, email: str) -> None:
    """Runs after the response, so timing doesn't reveal whether an account exists."""
    with Session(bind=bind) as db:
        if not rate_limit.take(
            db, "reset-account", email, limit=RESETS_PER_ACCOUNT, window=RESET_WINDOW
        ):
            return
        service = AuthService(db)
        user = service.find_user(email)
        if not user or not user.is_active:
            return
        link = service.reset_url(service.create_password_reset(user))
        send_email(
            user.email,
            "Reset your Knowa password",
            f"Open this link to choose a new password:\n\n{link}\n\n"
            f"It works once and expires in {get_settings().reset_expiry_minutes} minutes. "
            "If you didn't ask for this, ignore this email and your password stays the same.\n",
        )


@router.post("/password-reset/request")
def request_password_reset(
    request: ForgotPasswordRequest,
    http: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Email a reset link. The answer is the same whether or not the account exists."""
    if not rate_limit.take(
        db, "reset-address", rate_limit.client_address(http),
        limit=RESETS_PER_ADDRESS, window=RESET_WINDOW,
    ):
        raise rate_limit.too_many(RESET_WINDOW)
    if email_enabled():
        background.add_task(_email_reset_link, db.get_bind(), request.email)
    return {"email_enabled": email_enabled()}


@router.post("/password-reset/confirm")
def confirm_password_reset(request: ResetPasswordRequest, db: Session = Depends(get_db)):
    """Set a new password using a reset link."""
    try:
        AuthService(db).reset_password(token=request.token, password=request.password)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"message": "Password changed"}


@router.post("/members/{user_id}/password-reset")
def create_member_reset_link(
    user_id: str,
    auth: AuthContext = Depends(require("admin")),
    db: Session = Depends(get_db),
):
    """Make a reset link for a teammate. Share it yourself."""
    if not auth.user:
        raise HTTPException(status_code=403, detail="User session required")
    try:
        user, token = AuthService(db).create_member_reset(actor=auth.user, user_id=user_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    logger.info("User %s made a password reset link for user %s", auth.user.id, user.id)
    return {
        "email": user.email,
        "token": token,  # Only shown once!
        "expires_in_minutes": get_settings().reset_expiry_minutes,
    }


@router.patch("/members/{user_id}")
def set_member_status(
    user_id: str,
    request: MemberStatusRequest,
    auth: AuthContext = Depends(require("admin")),
    db: Session = Depends(get_db),
):
    """Disable or restore a teammate's access."""
    if not auth.user:
        raise HTTPException(status_code=403, detail="User session required")
    try:
        user = AuthService(db).set_member_active(
            org_id=auth.org_id,
            user_id=user_id,
            active=request.is_active,
            actor_id=auth.user.id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"user": _user_payload(user), "is_active": user.is_active}
