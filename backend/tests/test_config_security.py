import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.config import Settings


def test_production_configuration_accepts_required_security_settings():
    settings = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        REQUIRE_AUTH=True,
        ALLOW_SELF_REGISTRATION=False,
        BROKER_BACKEND="redis",
        JWT_SECRET_KEY="unique-production-signing-key-" + "x" * 24,
        DATA_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
        DATABASE_URL="postgresql://aether:secret@database.example/aether",
        CORS_ORIGINS=["https://aether.example"],
        FRONTEND_BASE_URL="https://aether.example",
        DEBUG=False,
    )
    assert settings.ENVIRONMENT == "production"


def test_production_configuration_rejects_development_defaults():
    with pytest.raises(ValidationError, match="Unsafe production configuration"):
        Settings(
            _env_file=None,
            ENVIRONMENT="production",
            DATABASE_URL="sqlite:///./aether.db",
        )
