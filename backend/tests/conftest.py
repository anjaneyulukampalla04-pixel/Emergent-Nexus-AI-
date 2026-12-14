"""
Shared test fixtures for Aether Intelligence backend tests.

Provides:
- In-memory SQLite test database
- Overridden get_db dependency
- FastAPI TestClient
- OpenAI mock helpers
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app

# ---------------------------------------------------------------------------
# In-memory test database
# ---------------------------------------------------------------------------
TEST_DATABASE_URL = "sqlite:///file::memory:?cache=shared&uri=true"

test_engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
)
TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_get_db():
    """Yield a test-scoped database session."""
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


# Apply the dependency override globally for tests
app.dependency_overrides[get_db] = override_get_db


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def setup_database():
    """Create all tables before each test, drop after."""
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture()
def client() -> TestClient:
    """Return a TestClient wired to the overridden app."""
    return TestClient(app)


@pytest.fixture()
def db_session():
    """Yield an active Session connected to the test database."""
    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def mock_llm_response():
    """
    Patch the centralized provider manager with a successful normalized result.

    Yields a tuple of (mock_execute, response_text) for assertions.
    """
    from app.llm.adapters import LLMResponse

    response_text = "This is a mock AI response from Aether Intelligence."
    response = LLMResponse(
        content=response_text,
        model_used="gpt-4o-mini",
        provider="openai",
        config_id="test-provider",
        config_name="Mock provider",
    )
    mock_execute = AsyncMock(return_value=response)
    with patch("app.agents.task_agent.llm_manager.execute", new=mock_execute):
        yield mock_execute, response_text
