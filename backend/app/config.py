"""Application configuration management."""

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEV_JWT_SECRET = "dev-secret-change-in-production"
# Values published in this repository, so never acceptable outside development.
PUBLIC_JWT_SECRETS = {DEV_JWT_SECRET, "change-me-in-production", ""}


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        protected_namespaces=(),
        extra="ignore",
    )
    
    # Application
    app_name: str = "Decision Intelligence Platform"
    app_version: str = "0.1.0"
    debug: bool = True
    environment: Literal["development", "staging", "production"] = "development"
    
    # Database
    database_url: str = "sqlite:///./data/decision_intelligence.db"
    database_echo: bool = False
    
    # Data paths
    data_path: str = "./data"
    model_path: str = "./data/models"
    default_model: str = "ensemble"
    confidence_threshold: float = 0.7
    explanation_consistency_threshold: float = 0.7

    # Conformal prediction / abstention (Phase 1a)
    conformal_alpha: float = 0.1  # 1 - alpha = target coverage (0.9)
    disagreement_threshold: float = 0.25  # base-model proba/prediction std
    # Classification residual intervals are often 0.4–0.8 wide; use a high bar
    # so "Low confidence" means genuinely uninformative, not typical width.
    interval_width_threshold: float = 0.85
    stacking_n_folds: int = 5

    # Phase 1.5 quality training
    test_size: float = 0.2
    calib_size: float = 0.2  # of remaining train pool → ~16% overall when test=0.2
    enable_optuna: bool = True
    optuna_trials: int = 12
    optuna_timeout_seconds: float = 90.0
    probability_calibration: Literal["venn_abers", "isotonic", "sigmoid", "none"] = "venn_abers"
    early_stopping_rounds: int = 40
    drop_leakage_columns: bool = True
    add_missing_indicators: bool = True

    # Model routing (Phase 1b)
    # auto: router inspects n_rows / n_features; force_* overrides for debugging
    routing_mode: Literal["auto", "foundation_model", "ensemble"] = "auto"
    foundation_max_rows: int = 10_000
    foundation_max_features: int = 500
    # TabPFN is pre-trained, so it is opt-in (and needs `pip install tabpfn`)
    prefer_tabpfn: bool = False

    # Recommendation Settings
    impact_weight: float = 0.5
    cost_weight: float = 0.3
    relevance_weight: float = 0.2
    top_recommendations: int = 5

    # Retraining: untreated outcomes needed before a challenger is trained
    retrain_threshold_samples: int = 100
    # Share of bootstrap resamples in which a challenger must win to be promoted
    promotion_confidence: float = 0.9
    auto_retrain: bool = False

    # Uploads
    max_upload_mb: int = 50
    max_scoring_rows: int = 50_000

    # API Settings
    api_prefix: str = "/api"
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]

    # Auth
    jwt_secret: str = DEV_JWT_SECRET
    invite_expiry_days: int = 7
    reset_expiry_minutes: int = 60
    # Where people open Knowa. Links in emails point here.
    public_url: str = "http://localhost:3000"
    # Wrong passwords allowed per window, per account and per network address
    login_window_minutes: int = 15
    login_attempts_per_account: int = 10
    login_attempts_per_address: int = 100

    # Email, used for password resets. Off until smtp_host is set.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""

    # AI help (message drafts, questions). Claude uses ANTHROPIC_API_KEY or an `ant auth login`
    # sign-in. Gemini uses GEMINI_API_KEY; its free tier is only for trying Knowa with sample data.
    assistant_enabled: bool = True
    assistant_provider: Literal["claude", "gemini"] = "claude"
    assistant_model: str = ""  # empty: the usual model for that provider
    gemini_api_key: str = ""
    assistant_daily_limit: int = 50  # drafts and questions per workspace per day

    # Celery / scheduled B3 rechecks
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    celery_recheck_interval_minutes: int = 60

    @model_validator(mode="after")
    def _require_real_secret(self) -> "Settings":
        if self.environment != "development" and (
            self.jwt_secret in PUBLIC_JWT_SECRETS or len(self.jwt_secret) < 32
        ):
            raise ValueError(
                "JWT_SECRET must be a private value of at least 32 characters when "
                f"ENVIRONMENT={self.environment}. Generate one with: "
                "python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
        return self

    @model_validator(mode="after")
    def _require_complete_email(self) -> "Settings":
        if self.smtp_host and not self.smtp_from:
            raise ValueError("SMTP_FROM is needed when SMTP_HOST is set")
        if (
            self.smtp_host
            and self.environment != "development"
            and not self.public_url.startswith("https://")
        ):
            raise ValueError(
                "Set PUBLIC_URL to the https address of this app: reset emails link to it"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
