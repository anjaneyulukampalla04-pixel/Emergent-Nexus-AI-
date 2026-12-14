"""
Application configuration loaded from environment variables.

Uses pydantic-settings BaseSettings to load configuration from .env file
with secure defaults for local development and full parameterization for
staging/production deployments (Phase 4).
"""

from typing import List, Optional

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    # Core LLM settings ("Engineer's Choice" provider/model parameterization)
    OPENAI_API_KEY: str = "not-set"
    OPENAI_MODEL: str = "gpt-4o-mini"
    LLM_BASE_URL: Optional[str] = None
    LLM_PROVIDER: str = "openai"  # openai | anthropic-compat | local-ollama

    # Multi-Provider LLM Failover & Resilience Settings
    OPENAI_SECONDARY_API_KEY: Optional[str] = None
    OPENAI_SECONDARY_MODEL: str = "gpt-4o-mini"
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-3-flash-preview"
    ANTHROPIC_API_KEY: Optional[str] = None
    ANTHROPIC_MODEL: str = "claude-sonnet-5-5"
    CUSTOM_LLM_API_KEY: Optional[str] = None
    CUSTOM_LLM_BASE_URL: Optional[str] = None
    CUSTOM_LLM_MODEL: Optional[str] = None
    LLM_REQUEST_TIMEOUT_SECONDS: float = 45.0
    LLM_MAX_RETRIES_PER_PROVIDER: int = 1
    LLM_CIRCUIT_BREAKER_THRESHOLD: int = 3
    LLM_CIRCUIT_BREAKER_COOLDOWN_SECONDS: int = 60

    # Database (SQLite locally, PostgreSQL in production)
    DATABASE_URL: str = "sqlite:///./aether.db"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    # Application & Environment
    APP_NAME: str = "Aether Intelligence"
    ENVIRONMENT: str = "development"  # development | staging | production
    DEBUG: bool = False
    CORS_ORIGINS: List[str] = ["http://localhost:5173", "http://localhost:4173"]
    FRONTEND_BASE_URL: str = "http://localhost:5173"

    # Phase 4: Security, Authentication & Encryption at Rest
    JWT_SECRET_KEY: str = "dev-only-change-in-production-aether-secret-key-2026"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    REQUIRE_AUTH: bool = False  # Set true in production to enforce JWT on all API routes
    ALLOW_SELF_REGISTRATION: bool = True
    DATA_ENCRYPTION_KEY: Optional[str] = None  # Optional Fernet key; derived if unset

    # Phase 4: Governance Defaults
    APPROVED_MODELS: List[str] = [
        "gpt-4o-mini",
        "gpt-4o",
        "gpt-4.1-mini",
        "gpt-4.1",
        "claude-3-5-sonnet",
        "gemini-2.5-flash",
    ]
    DEFAULT_RATE_LIMIT_PER_MINUTE: int = 60

    # Queue foundation (workflow execution currently uses the API background runner).
    BROKER_BACKEND: str = "memory"
    BROKER_URL: str = "redis://localhost:6379/0"
    WORKER_CONCURRENCY: int = 4

    # Phase 4: Enterprise SSO & Webhooks (parameterized; optional)
    SSO_OIDC_ISSUER_URL: Optional[str] = None
    SSO_OIDC_CLIENT_ID: Optional[str] = None
    SSO_OIDC_CLIENT_SECRET: Optional[str] = None
    SSO_OIDC_REDIRECT_URI: Optional[str] = None
    SSO_OIDC_SCOPES: str = "openid email profile"
    SSO_GOOGLE_CLIENT_ID: Optional[str] = None
    SSO_GOOGLE_CLIENT_SECRET: Optional[str] = None
    SSO_GOOGLE_REDIRECT_URI: Optional[str] = None
    SSO_MICROSOFT_CLIENT_ID: Optional[str] = None
    SSO_MICROSOFT_CLIENT_SECRET: Optional[str] = None
    SSO_MICROSOFT_REDIRECT_URI: Optional[str] = None
    SSO_MICROSOFT_TENANT: str = "common"
    SSO_MICROSOFT_SCOPES: str = "openid email profile"
    SSO_SAML_METADATA_URL: Optional[str] = None
    ALERT_WEBHOOK_URL: Optional[str] = None

    # Optional SMTP delivery for workspace invitations.
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM_EMAIL: Optional[str] = None
    SMTP_USE_SSL: bool = False
    SMTP_STARTTLS: bool = True
    SMTP_TIMEOUT_SECONDS: float = 10.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="after")
    def require_production_security(self) -> "Settings":
        """Refuse to start production with development credentials or storage."""
        if self.BROKER_BACKEND.strip().lower() not in {"memory", "redis"}:
            raise ValueError("BROKER_BACKEND must be 'memory' or 'redis'; no other adapter is implemented")
        if self.ENVIRONMENT.strip().lower() != "production":
            return self

        problems: list[str] = []
        if not self.REQUIRE_AUTH:
            problems.append("REQUIRE_AUTH must be true")
        if (
            not self.JWT_SECRET_KEY
            or len(self.JWT_SECRET_KEY) < 32
            or self.JWT_SECRET_KEY.startswith("dev-only-")
            or any(marker in self.JWT_SECRET_KEY.lower() for marker in ("change-this", "replace", "placeholder", "example", "changeme"))
        ):
            problems.append("JWT_SECRET_KEY must be a unique, non-placeholder secret of at least 32 characters")
        if not self.DATA_ENCRYPTION_KEY:
            problems.append("DATA_ENCRYPTION_KEY must be set")
        else:
            try:
                from cryptography.fernet import Fernet
                Fernet(self.DATA_ENCRYPTION_KEY.encode("utf-8"))
            except Exception:
                problems.append("DATA_ENCRYPTION_KEY must be a valid Fernet key")
        if self.ALLOW_SELF_REGISTRATION:
            problems.append("ALLOW_SELF_REGISTRATION must be false")
        if self.BROKER_BACKEND.strip().lower() != "redis":
            problems.append("BROKER_BACKEND must be redis in production")
        if not self.DATABASE_URL.lower().startswith(("postgresql://", "postgresql+")):
            problems.append("DATABASE_URL must use PostgreSQL in production")
        if not self.CORS_ORIGINS or any(
            origin.strip().lower().startswith(("http://localhost", "http://127.0.0.1"))
            for origin in self.CORS_ORIGINS
        ):
            problems.append("CORS_ORIGINS must contain only deployed HTTPS origins")
        elif any(not origin.strip().lower().startswith("https://") for origin in self.CORS_ORIGINS):
            problems.append("CORS_ORIGINS must contain only deployed HTTPS origins")
        if (
            not self.FRONTEND_BASE_URL.strip().lower().startswith("https://")
            or self.FRONTEND_BASE_URL.rstrip("/") not in self.CORS_ORIGINS
        ):
            problems.append("FRONTEND_BASE_URL must be HTTPS and included in CORS_ORIGINS")
        if self.DEBUG:
            problems.append("DEBUG must be false")

        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self


# Singleton settings instance
settings = Settings()
