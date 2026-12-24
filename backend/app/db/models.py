"""SQLAlchemy database models."""

import hashlib
import secrets
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, false, text
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def generate_uuid() -> str:
    """Generate UUID string."""
    return str(uuid.uuid4())


def generate_api_key() -> str:
    """Generate a secret API key. Only its hash is stored."""
    return f"di_{secrets.token_urlsafe(32)}"


def hash_secret(value: str) -> str:
    """One-way hash for high-entropy random secrets (API keys, invite tokens)."""
    return "sha256$" + hashlib.sha256(value.encode()).hexdigest()


# =============================================================================
# MULTI-TENANT SAAS MODELS
# =============================================================================

class Organization(Base):
    """Multi-tenant organization."""
    
    __tablename__ = "organizations"
    
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    industry: Mapped[Optional[str]] = mapped_column(String(50))  # saas, ecommerce, finance, etc.
    plan: Mapped[str] = mapped_column(String(20), default="free")  # free, starter, pro, enterprise
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    
    # Relationships
    users: Mapped[list["User"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    api_keys: Mapped[list["APIKey"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    datasets: Mapped[list["Dataset"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    projects: Mapped[list["Project"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    custom_actions: Mapped[list["CustomAction"]] = relationship(back_populates="organization", cascade="all, delete-orphan")


class User(Base):
    """User accounts with organization membership."""
    
    __tablename__ = "users"
    
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="member")  # owner, admin, member, viewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime)
    # Raised when the password is reset, which signs out every older session
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    
    # Relationships
    organization: Mapped["Organization"] = relationship(back_populates="users")


class PasswordReset(Base):
    """Single-use link for choosing a new password."""

    __tablename__ = "password_resets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AuthAttempt(Base):
    """A recent sign-in or reset attempt, counted to slow down guessing."""

    __tablename__ = "auth_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    key: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class APIKey(Base):
    """API keys for programmatic access."""
    
    __tablename__ = "api_keys"
    
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)  # sha256 hash
    key_prefix: Mapped[Optional[str]] = mapped_column(String(16))  # shown in the UI
    name: Mapped[str] = mapped_column(String(100), nullable=False)  # "Production", "Development"
    scopes: Mapped[list] = mapped_column(JSON, default=list)  # ["predict", "train", "admin"]
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_used: Mapped[Optional[datetime]] = mapped_column(DateTime)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    
    # Relationships
    organization: Mapped["Organization"] = relationship(back_populates="api_keys")


class Invitation(Base):
    """Single-use link that lets a teammate join an organization."""

    __tablename__ = "invitations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(20), default="member")
    token_hash: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    invited_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class Dataset(Base):
    """Uploaded datasets for training."""
    
    __tablename__ = "datasets"
    
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)  # Storage path
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)  # Bytes
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    columns: Mapped[list] = mapped_column(JSON, nullable=False)  # [{name, dtype, sample_values}]
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    
    # Relationships
    organization: Mapped["Organization"] = relationship(back_populates="datasets")
    projects: Mapped[list["Project"]] = relationship(back_populates="dataset")


class Project(Base):
    """Prediction project configuration."""
    
    __tablename__ = "projects"
    
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("datasets.id"))
    
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    
    # Prediction configuration
    target_column: Mapped[str] = mapped_column(String(100), nullable=False)  # Column to predict
    target_positive_label: Mapped[str] = mapped_column(String(100), default="1")  # What value = positive
    target_description: Mapped[str] = mapped_column(String(200), default="outcome")  # "churn", "conversion"
    problem_type: Mapped[str] = mapped_column(String(50), default="binary_classification")  # binary_classification, regression
    
    # Feature configuration
    feature_columns: Mapped[list] = mapped_column(JSON, nullable=False)  # List of column names to use
    feature_config: Mapped[Optional[dict]] = mapped_column(JSON)  # {column: {type, categories, etc}}

    # Is the positive label something to prevent (churn) or encourage (conversion)?
    outcome_direction: Mapped[str] = mapped_column(String(10), default="prevent", server_default="prevent")
    # Row date: when set, the model is tested on the most recent rows
    time_column: Mapped[Optional[str]] = mapped_column(String(100))
    # What a kept customer is worth, read from customer uploads
    value_column: Mapped[Optional[str]] = mapped_column(String(100))
    # Sensitive attributes are left out of training unless explicitly allowed
    allow_sensitive_features: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    
    # Model configuration
    model_type: Mapped[str] = mapped_column(String(50), default="ensemble")
    
    # Status
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft, training, ready, error (legacy DBs may have "trained")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    organization: Mapped["Organization"] = relationship(back_populates="projects")
    dataset: Mapped["Dataset"] = relationship(back_populates="projects")
    trained_models: Mapped[list["TrainedModel"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    project_predictions: Mapped[list["ProjectPrediction"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    decisions: Mapped[list["Decision"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class CustomAction(Base):
    """Organization-specific custom actions."""
    
    __tablename__ = "custom_actions"
    
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    
    # Scoring
    estimated_cost: Mapped[float] = mapped_column(Float, default=0)  # Dollar cost
    estimated_impact: Mapped[float] = mapped_column(Float, default=0.5)  # 0-1 expected impact
    
    # Applicability rules (optional)
    applicable_when: Mapped[Optional[dict]] = mapped_column(JSON)  # {feature: {condition: value}}
    
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    
    # Relationships
    organization: Mapped["Organization"] = relationship(back_populates="custom_actions")


class TrainedModel(Base):
    """Trained model artifacts for a project."""
    
    __tablename__ = "trained_models"
    
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), index=True)
    
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    model_path: Mapped[str] = mapped_column(String(500), nullable=False)
    
    # Metrics - Classification
    accuracy: Mapped[Optional[float]] = mapped_column(Float)
    precision_score: Mapped[Optional[float]] = mapped_column(Float)
    recall_score: Mapped[Optional[float]] = mapped_column(Float)
    f1_score: Mapped[Optional[float]] = mapped_column(Float)
    auc_roc: Mapped[Optional[float]] = mapped_column(Float)
    
    # Metrics - Regression
    mae: Mapped[Optional[float]] = mapped_column(Float)  # Mean Absolute Error
    mse: Mapped[Optional[float]] = mapped_column(Float)  # Mean Squared Error
    rmse: Mapped[Optional[float]] = mapped_column(Float)  # Root Mean Squared Error
    r2_score: Mapped[Optional[float]] = mapped_column(Float)  # R-squared
    
    # Feature importance (for insights)
    feature_importance: Mapped[Optional[dict]] = mapped_column(JSON)
    
    # Training info
    training_samples: Mapped[int] = mapped_column(Integer, nullable=False)
    training_time_seconds: Mapped[Optional[float]] = mapped_column(Float)
    trained_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)  # Current production model
    # Brier, calibration coverage, fairness, and any champion/challenger verdict
    evaluation: Mapped[Optional[dict]] = mapped_column(JSON)
    
    # Relationships
    project: Mapped["Project"] = relationship(back_populates="trained_models")


class ProjectPrediction(Base):
    """Predictions made through a project."""
    
    __tablename__ = "project_predictions"
    
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), index=True)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    
    # Input/Output
    entity_id: Mapped[Optional[str]] = mapped_column(String(100), index=True)  # Customer ID, user ID, etc.
    # What the owner calls them. Only for showing: never a feature, never sent to the AI
    entity_name: Mapped[Optional[str]] = mapped_column(String(200))
    features: Mapped[dict] = mapped_column(JSON, nullable=False)
    
    # Classification output
    probability: Mapped[Optional[float]] = mapped_column(Float)
    confidence: Mapped[Optional[float]] = mapped_column(Float)
    risk_level: Mapped[Optional[str]] = mapped_column(String(20))
    
    # Regression output
    predicted_value: Mapped[Optional[float]] = mapped_column(Float)
    
    # Explanations (stored inline for SaaS simplicity)
    shap_values: Mapped[Optional[dict]] = mapped_column(JSON)
    top_factors: Mapped[Optional[list]] = mapped_column(JSON)  # [{feature, impact, direction}]
    
    # Recommendations
    recommendations: Mapped[Optional[list]] = mapped_column(JSON)  # [{action, score, reasoning}]
    
    # Feedback
    actual_outcome: Mapped[Optional[str]] = mapped_column(String(50))
    action_taken: Mapped[Optional[str]] = mapped_column(String(100))
    feedback_date: Mapped[Optional[datetime]] = mapped_column(DateTime)

    # Trust / abstention (A2) — persisted for Don't-act queues
    low_confidence: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)

    # Live customer queue. planned_action_code is fixed *before* the coin flip so
    # each action's treated customers can be compared with like-for-like holdouts.
    scoring_run_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("scoring_runs.id"), index=True)
    customer_value: Mapped[Optional[float]] = mapped_column(Float)
    planned_action_code: Mapped[Optional[str]] = mapped_column(String(100))
    expected_lift: Mapped[Optional[float]] = mapped_column(Float)  # fewer bad outcomes, 0-1
    expected_net_value: Mapped[Optional[float]] = mapped_column(Float)
    priority_rank: Mapped[Optional[int]] = mapped_column(Integer)
    arm: Mapped[Optional[str]] = mapped_column(String(12), index=True)  # treat | holdout | none
    # False when the arm was inherited from an earlier run that is still being measured
    newly_randomized: Mapped[Optional[bool]] = mapped_column(Boolean)
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    
    # Relationships
    project: Mapped["Project"] = relationship(back_populates="project_predictions")
    decisions: Mapped[list["Decision"]] = relationship(back_populates="prediction")


class ProjectRoutine(Base):
    """The weekly routine for one project: where its customer data lives and what to send.

    Kept apart from Project so adding it needs one new table and no changed ones.
    """

    __tablename__ = "project_routines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), unique=True)
    # A shared Google Sheet or public CSV, refreshed every week
    source_url: Mapped[Optional[str]] = mapped_column(Text)
    id_column: Mapped[Optional[str]] = mapped_column(String(100))
    # Empty when the owner chose not to show names; null when they were never asked
    name_column: Mapped[Optional[str]] = mapped_column(String(210))
    value_column: Mapped[Optional[str]] = mapped_column(String(100))
    capacity: Mapped[Optional[int]] = mapped_column(Integer)
    holdout_fraction: Mapped[float] = mapped_column(Float, default=0.1)
    outcome_window_days: Mapped[int] = mapped_column(Integer, default=60)
    weekly_email: Mapped[bool] = mapped_column(Boolean, default=True)
    # What one customer is worth in a year, when the data has no amount per customer
    customer_worth: Mapped[Optional[float]] = mapped_column(Float)
    currency: Mapped[Optional[str]] = mapped_column(String(3))
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    last_briefed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    last_result: Mapped[Optional[dict]] = mapped_column(JSON)
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ScoringRun(Base):
    """One upload of current customers: scored, ranked and split for measurement."""

    __tablename__ = "scoring_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)

    n_rows: Mapped[int] = mapped_column(Integer, default=0)
    n_scored: Mapped[int] = mapped_column(Integer, default=0)
    n_skipped: Mapped[int] = mapped_column(Integer, default=0)
    warnings: Mapped[Optional[list]] = mapped_column(JSON)

    capacity: Mapped[Optional[int]] = mapped_column(Integer)
    holdout_fraction: Mapped[float] = mapped_column(Float, default=0.1)
    outcome_window_days: Mapped[int] = mapped_column(Integer, default=60)
    seed: Mapped[int] = mapped_column(Integer, default=0)

    created_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ActionEconomics(Base):
    """What an action costs this team, per project."""

    __tablename__ = "action_economics"
    __table_args__ = (UniqueConstraint("project_id", "action_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), index=True)
    action_code: Mapped[str] = mapped_column(String(100), nullable=False)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Decision(Base):
    """B3 decision ledger — accountable action committed from a case.

    Distinct from A7 feedback stamps on ProjectPrediction. A decision is a
    first-class object with expected lift, status, and scheduled recheck
    (30/60/90). Autopsy narratives deepen in later B3 slices.
    """

    __tablename__ = "decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True
    )
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), index=True)
    prediction_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("project_predictions.id"), index=True
    )

    entity_id: Mapped[Optional[str]] = mapped_column(String(100), index=True)

    # proposed | committed | checking | closed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="committed", index=True)

    action_code: Mapped[str] = mapped_column(String(100), nullable=False)
    action_name: Mapped[str] = mapped_column(String(200), nullable=False)
    action_description: Mapped[Optional[str]] = mapped_column(Text)

    # Case snapshot at commit time
    probability_at_commit: Mapped[Optional[float]] = mapped_column(Float)
    risk_level_at_commit: Mapped[Optional[str]] = mapped_column(String(20))
    expected_probability_after: Mapped[Optional[float]] = mapped_column(Float)
    expected_lift: Mapped[Optional[float]] = mapped_column(Float)  # negative = risk down
    decision_summary: Mapped[Optional[str]] = mapped_column(Text)
    case_snapshot: Mapped[Optional[dict]] = mapped_column(JSON)  # features, drivers, recs meta

    # Recheck schedule (B3 backbone)
    recheck_interval_days: Mapped[int] = mapped_column(Integer, default=30)
    recheck_at: Mapped[Optional[datetime]] = mapped_column(DateTime, index=True)
    last_checkin_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    checkin_count: Mapped[int] = mapped_column(Integer, default=0)

    # Outcome / autopsy (filled on check-in)
    actual_outcome: Mapped[Optional[str]] = mapped_column(String(50))
    outcome_notes: Mapped[Optional[str]] = mapped_column(Text)
    autopsy_narrative: Mapped[Optional[str]] = mapped_column(Text)

    # Accountability
    assignee_user_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id"), index=True
    )
    committed_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id"), index=True
    )

    committed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    project: Mapped["Project"] = relationship(back_populates="decisions")
    prediction: Mapped[Optional["ProjectPrediction"]] = relationship(back_populates="decisions")
    activities: Mapped[list["DecisionActivity"]] = relationship(
        back_populates="decision", cascade="all, delete-orphan"
    )


class DecisionActivity(Base):
    """Append-only audit trail for a decision (commit, assign, check-in, close)."""

    __tablename__ = "decision_activities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True
    )
    decision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("decisions.id"), index=True
    )
    actor_user_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id"), index=True
    )
    # created | assigned | checked_in | closed | rescheduled | note
    event: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    payload: Mapped[Optional[dict]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    decision: Mapped["Decision"] = relationship(back_populates="activities")
