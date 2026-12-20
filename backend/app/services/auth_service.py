"""Authentication service for SaaS multi-tenant access."""

import secrets
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
import jwt
from fastapi import HTTPException, Security, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, APIKeyHeader
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.db.models import (
    APIKey,
    Invitation,
    Organization,
    PasswordReset,
    User,
    generate_api_key,
    hash_secret,
)
from app.services import rate_limit

settings = get_settings()

# Security schemes
bearer_scheme = HTTPBearer(auto_error=False)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 24
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72  # bcrypt ignores everything after this
# Checked when an email is unknown, so the answer takes as long as for a real account
UNKNOWN_USER_HASH = bcrypt.hashpw(b"nobody", bcrypt.gensalt()).decode()

# view: read everything. predict: score customers and log results.
# write: change projects, data and follow-ups. train: fit models. admin: all.
ALL_SCOPES = {"view", "predict", "write", "train", "admin"}
ROLE_SCOPES = {
    "owner": ["admin"],
    "admin": ["admin"],
    "member": ["view", "predict", "write", "train"],
    "viewer": ["view"],
}


class AuthService:
    """Handle authentication and authorization."""
    
    def __init__(self, db: Session):
        self.db = db
    
    # =========================================================================
    # Password Hashing
    # =========================================================================
    
    @staticmethod
    def hash_password(password: str) -> str:
        """Hash password with bcrypt."""
        return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    
    @staticmethod
    def check_password_rules(password: str) -> None:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
        if len(password.encode()) > MAX_PASSWORD_BYTES:
            raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")

    @staticmethod
    def verify_password(password: str, hashed: str) -> bool:
        """Verify password against hash."""
        return bcrypt.checkpw(password.encode()[:MAX_PASSWORD_BYTES], hashed.encode())
    
    # =========================================================================
    # JWT Tokens
    # =========================================================================
    
    @staticmethod
    def create_token(user: User) -> str:
        """Create JWT token for user."""
        payload = {
            "user_id": user.id,
            "org_id": user.organization_id,
            "version": user.session_version,
            "exp": datetime.utcnow() + timedelta(hours=JWT_EXPIRATION_HOURS),
            "iat": datetime.utcnow(),
        }
        return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)
    
    @staticmethod
    def decode_token(token: str) -> dict:
        """Decode and validate JWT token."""
        try:
            return jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM])
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="Token expired")
        except jwt.InvalidTokenError:
            raise HTTPException(status_code=401, detail="Invalid token")
    
    # =========================================================================
    # User Management
    # =========================================================================
    
    def signup(
        self,
        *,
        organization_name: str,
        organization_slug: str,
        industry: Optional[str],
        email: str,
        password: str,
        name: str,
    ) -> tuple[Organization, User]:
        """Create an organization and its owner together, or neither."""
        self.check_password_rules(password)
        if self.db.query(Organization).filter(Organization.slug == organization_slug).first():
            raise ValueError(f"Organization slug '{organization_slug}' already exists")
        if self.find_user(email):
            raise ValueError(f"User with email '{email}' already exists")

        org = Organization(name=organization_name, slug=organization_slug, industry=industry)
        self.db.add(org)
        self.db.flush()
        user = User(
            organization_id=org.id,
            email=email,
            password_hash=self.hash_password(password),
            name=name,
            role="owner",
        )
        self.db.add(user)
        self.db.commit()
        return org, user

    def find_user(self, email: str) -> Optional[User]:
        return self.db.query(User).filter(func.lower(User.email) == email.strip().lower()).first()

    def create_organization(self, name: str, slug: str, industry: Optional[str] = None) -> Organization:
        """Create new organization."""
        existing = self.db.query(Organization).filter(Organization.slug == slug).first()
        if existing:
            raise ValueError(f"Organization slug '{slug}' already exists")
        
        org = Organization(name=name, slug=slug, industry=industry)
        self.db.add(org)
        self.db.commit()
        self.db.refresh(org)
        return org
    
    def create_user(
        self,
        org_id: str,
        email: str,
        password: str,
        name: str,
        role: str = "member"
    ) -> User:
        """Create new user in organization."""
        existing = self.db.query(User).filter(User.email == email).first()
        if existing:
            raise ValueError(f"User with email '{email}' already exists")
        
        user = User(
            organization_id=org_id,
            email=email,
            password_hash=self.hash_password(password),
            name=name,
            role=role,
        )
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user
    
    def authenticate_user(self, email: str, password: str) -> tuple[User, str]:
        """Authenticate user and return token."""
        user = self.find_user(email)
        known = self.verify_password(password, user.password_hash if user else UNKNOWN_USER_HASH)
        if not user or not known:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        
        if not user.is_active:
            raise HTTPException(status_code=401, detail="Account disabled")
        
        # Update last login
        user.last_login = datetime.utcnow()
        self.db.commit()
        
        return user, self.create_token(user)

    # =========================================================================
    # Password reset
    # =========================================================================

    def create_password_reset(self, user: User) -> str:
        """Replace any earlier reset link with a new one. Returns its secret token."""
        self.db.query(PasswordReset).filter(PasswordReset.user_id == user.id).delete(
            synchronize_session=False
        )
        token = secrets.token_urlsafe(32)
        self.db.add(
            PasswordReset(
                user_id=user.id,
                token_hash=hash_secret(token),
                expires_at=datetime.utcnow() + timedelta(minutes=settings.reset_expiry_minutes),
            )
        )
        self.db.commit()
        return token

    @staticmethod
    def reset_url(token: str) -> str:
        # After the # so the token never reaches server logs
        return f"{settings.public_url.rstrip('/')}/reset-password#{token}"

    def create_member_reset(self, *, actor: User, user_id: str) -> tuple[User, str]:
        """Let an admin help a teammate who is locked out, without reaching upwards.

        Whoever holds the link can sign in as that person, so admins can't make
        one for the owner or for another admin.
        """
        user = (
            self.db.query(User)
            .filter(User.id == user_id, User.organization_id == actor.organization_id)
            .first()
        )
        if not user or not user.is_active:
            raise ValueError("Member not found")
        if user.id == actor.id:
            raise ValueError("Use \"Forgot password?\" on the sign-in page for your own account")
        if user.role == "owner" or (user.role == "admin" and actor.role != "owner"):
            raise ValueError("Only the owner can reset an admin's password")
        return user, self.create_password_reset(user)

    def reset_password(self, *, token: str, password: str) -> None:
        """Use a reset link. Signs the person out everywhere."""
        self.check_password_rules(password)
        invalid = ValueError("This reset link is invalid, already used, or expired")
        reset = (
            self.db.query(PasswordReset)
            .filter(PasswordReset.token_hash == hash_secret(token))
            .first()
        )
        if not reset or reset.expires_at < datetime.utcnow():
            raise invalid
        user = self.get_user_by_id(reset.user_id)
        if not user or not user.is_active:
            raise invalid
        # Deleting is the claim: of two simultaneous uses, only one removes the row
        claimed = (
            self.db.query(PasswordReset)
            .filter(PasswordReset.id == reset.id)
            .delete(synchronize_session=False)
        )
        if not claimed:
            raise invalid
        user.password_hash = self.hash_password(password)
        user.session_version = User.session_version + 1
        self.db.commit()
        rate_limit.clear(self.db, "login-account", user.email)
    
    def get_user_by_id(self, user_id: str) -> Optional[User]:
        """Get user by ID."""
        return self.db.query(User).filter(User.id == user_id).first()

    def update_user_profile(self, user_id: str, *, name: str) -> User:
        """Update the authenticated user's display name."""
        user = self.get_user_by_id(user_id)
        if not user or not user.is_active:
            raise ValueError("User not found")
        cleaned = (name or "").strip()
        if not cleaned:
            raise ValueError("Name is required")
        if len(cleaned) > 100:
            raise ValueError("Name must be 100 characters or fewer")
        user.name = cleaned
        self.db.commit()
        self.db.refresh(user)
        return user

    def update_organization(
        self,
        org_id: str,
        *,
        name: Optional[str] = None,
        industry: Optional[str] = None,
    ) -> Organization:
        """Update organization profile fields."""
        org = (
            self.db.query(Organization)
            .filter(Organization.id == org_id, Organization.is_active == True)  # noqa: E712
            .first()
        )
        if not org:
            raise ValueError("Organization not found")

        if name is not None:
            cleaned = name.strip()
            if not cleaned:
                raise ValueError("Workspace name is required")
            if len(cleaned) > 100:
                raise ValueError("Workspace name must be 100 characters or fewer")
            org.name = cleaned

        if industry is not None:
            cleaned_ind = industry.strip().lower() if industry.strip() else None
            allowed = {None, "saas", "ecommerce", "finance", "healthcare", "other"}
            if cleaned_ind not in allowed:
                raise ValueError("Invalid industry")
            org.industry = cleaned_ind

        self.db.commit()
        self.db.refresh(org)
        return org
    
    # =========================================================================
    # API Key Management
    # =========================================================================
    
    def create_api_key(
        self,
        org_id: str,
        name: str,
        scopes: list[str] = None
    ) -> tuple[APIKey, str]:
        """Create an API key. Returns the record and the secret, shown only once."""
        scopes = scopes or ["predict"]
        unknown = set(scopes) - ALL_SCOPES
        if unknown:
            raise ValueError(f"Unknown scopes: {sorted(unknown)}. Choose from {sorted(ALL_SCOPES)}")
        secret = generate_api_key()
        api_key = APIKey(
            organization_id=org_id,
            name=name,
            scopes=scopes,
            key=hash_secret(secret),
            key_prefix=secret[:10],
        )
        self.db.add(api_key)
        self.db.commit()
        self.db.refresh(api_key)
        return api_key, secret
    
    def validate_api_key(self, key: str) -> tuple[APIKey, Organization]:
        """Validate API key and return org."""
        api_key = self.db.query(APIKey).filter(
            APIKey.key == hash_secret(key),
            APIKey.is_active == True
        ).first()
        
        if not api_key:
            raise HTTPException(status_code=401, detail="Invalid API key")
        
        if api_key.expires_at and api_key.expires_at < datetime.utcnow():
            raise HTTPException(status_code=401, detail="API key expired")
        
        org = self.db.query(Organization).filter(
            Organization.id == api_key.organization_id,
            Organization.is_active == True
        ).first()
        
        if not org:
            raise HTTPException(status_code=401, detail="Organization not found or inactive")
        
        # Update last used
        api_key.last_used = datetime.utcnow()
        self.db.commit()
        
        return api_key, org


    # =========================================================================
    # Invitations
    # =========================================================================

    def create_invitation(
        self, *, org_id: str, email: str, role: str, invited_by: Optional[str]
    ) -> tuple[Invitation, str]:
        """Create a single-use invite. Returns the record and its secret token."""
        if role not in ("admin", "member", "viewer"):
            raise ValueError("Role must be admin, member or viewer")
        if self.find_user(email):
            raise ValueError("That email already has an account")
        self.db.query(Invitation).filter(
            Invitation.organization_id == org_id,
            func.lower(Invitation.email) == email.lower(),
            Invitation.accepted_at.is_(None),
        ).delete(synchronize_session=False)
        token = secrets.token_urlsafe(32)
        invite = Invitation(
            organization_id=org_id,
            email=email,
            role=role,
            token_hash=hash_secret(token),
            invited_by_user_id=invited_by,
            expires_at=datetime.utcnow() + timedelta(days=settings.invite_expiry_days),
        )
        self.db.add(invite)
        self.db.commit()
        self.db.refresh(invite)
        return invite, token

    def find_open_invitation(self, token: str) -> Invitation:
        invite = (
            self.db.query(Invitation).filter(Invitation.token_hash == hash_secret(token)).first()
        )
        if not invite or invite.accepted_at or invite.expires_at < datetime.utcnow():
            raise ValueError("This invite link is invalid, already used, or expired")
        return invite

    def accept_invitation(self, *, token: str, name: str, password: str) -> User:
        self.check_password_rules(password)
        invite = self.find_open_invitation(token)
        if self.find_user(invite.email):
            raise ValueError("That email already has an account")
        user = User(
            organization_id=invite.organization_id,
            email=invite.email,
            password_hash=self.hash_password(password),
            name=name.strip() or invite.email,
            role=invite.role,
        )
        invite.accepted_at = datetime.utcnow()
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    def set_member_active(self, *, org_id: str, user_id: str, active: bool, actor_id: str) -> User:
        """Disable or restore a teammate. Takes effect on their next request."""
        user = (
            self.db.query(User).filter(User.id == user_id, User.organization_id == org_id).first()
        )
        if not user:
            raise ValueError("Member not found")
        if user.id == actor_id:
            raise ValueError("You can't disable your own account")
        if user.role == "owner":
            raise ValueError("The owner can't be disabled")
        user.is_active = active
        self.db.commit()
        return user


# =============================================================================
# FastAPI Dependencies
# =============================================================================

class AuthContext:
    """Authentication context with user/org info."""
    
    def __init__(
        self,
        organization: Organization,
        user: Optional[User] = None,
        api_key: Optional[APIKey] = None,
        scopes: list[str] = None
    ):
        self.organization = organization
        self.user = user
        self.api_key = api_key
        self.scopes = scopes or []
    
    @property
    def org_id(self) -> str:
        return self.organization.id
    
    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes or "admin" in self.scopes


def get_auth_context(
    bearer: HTTPAuthorizationCredentials = Security(bearer_scheme),
    api_key: str = Security(api_key_header),
    db: Session = Depends(get_db)
) -> AuthContext:
    """
    Get authentication context from either:
    - Bearer token (JWT)
    - X-API-Key header
    """
    auth_service = AuthService(db)
    
    # Try API key first
    if api_key:
        key_obj, org = auth_service.validate_api_key(api_key)
        return AuthContext(
            organization=org,
            api_key=key_obj,
            scopes=key_obj.scopes
        )
    
    # Try bearer token
    if bearer:
        payload = auth_service.decode_token(bearer.credentials)
        user = auth_service.get_user_by_id(payload["user_id"])
        if not user or not user.is_active:
            raise HTTPException(status_code=401, detail="Account not found or disabled")
        # Tokens from before sessions had versions count as version 0
        if payload.get("version", 0) != user.session_version:
            raise HTTPException(status_code=401, detail="Session ended. Sign in again.")
        
        org = db.query(Organization).filter(Organization.id == user.organization_id).first()
        if not org or not org.is_active:
            raise HTTPException(status_code=401, detail="Organization not found or inactive")
        
        return AuthContext(
            organization=org,
            user=user,
            scopes=ROLE_SCOPES.get(user.role, ["view"]),
        )
    
    raise HTTPException(status_code=401, detail="Authentication required")


def require(*scopes: str):
    """Route dependency: the caller needs at least one of these scopes."""

    def check(auth: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if not any(auth.has_scope(s) for s in scopes):
            raise HTTPException(
                status_code=403, detail=f"This needs {' or '.join(scopes)} access"
            )
        return auth

    return check
