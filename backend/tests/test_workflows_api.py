"""
Tests for Workflow API endpoints (routers/workflows.py).

All LLM/orchestrator calls are mocked — no real API key required.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.config import settings
from app.models import WorkflowModel
from app.orchestration import task_queue


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _mock_llm_plan_response():
    """Return a mock LLM response with a valid 2-step plan."""
    plan = json.dumps([
        {"step": 1, "agent_role": "researcher", "task": "Research the topic", "uses_previous_output": False},
        {"step": 2, "agent_role": "analyst",    "task": "Analyse findings",   "uses_previous_output": True},
    ])
    msg = MagicMock(); msg.content = plan
    choice = MagicMock(); choice.message = msg
    comp = MagicMock(); comp.choices = [choice]
    return comp


def _mock_agent_response(text: str = "Agent output here."):
    msg = MagicMock(); msg.content = text
    choice = MagicMock(); choice.message = msg
    comp = MagicMock(); comp.choices = [choice]
    return comp


# ---------------------------------------------------------------------------
# POST /api/v1/workflows
# ---------------------------------------------------------------------------
class TestCreateWorkflow:
    def test_create_workflow_returns_201(self, client):
        """POST should return 201 with a workflow ID immediately."""
        with patch("app.routers.workflows.WorkflowRunner") as MockRunner:
            instance = MockRunner.return_value
            instance.run = AsyncMock()
            resp = client.post("/api/v1/workflows", json={"description": "Tell me a joke then explain it"})

        assert resp.status_code == 201
        body = resp.json()
        assert "id" in body
        assert body["status"] in ("pending", "orchestrating")
        assert body["description"] == "Tell me a joke then explain it"

    def test_create_workflow_empty_description_returns_422(self, client):
        """POST with empty description should return 422."""
        resp = client.post("/api/v1/workflows", json={"description": ""})
        assert resp.status_code == 422

    def test_create_workflow_missing_description_returns_422(self, client):
        """POST without description field should return 422."""
        resp = client.post("/api/v1/workflows", json={})
        assert resp.status_code == 422

    def test_api_key_not_in_response(self, client):
        """OpenAI API key must never appear in any response."""
        with patch("app.routers.workflows.WorkflowRunner") as MockRunner:
            instance = MockRunner.return_value
            instance.run = AsyncMock()
            resp = client.post("/api/v1/workflows", json={"description": "Create a logo"})

        assert "OPENAI_API_KEY" not in resp.text
        assert "not-set" not in resp.text


# ---------------------------------------------------------------------------
# GET /api/v1/workflows/{id}
# ---------------------------------------------------------------------------
class TestGetWorkflow:
    def test_get_workflow_by_id(self, client):
        """GET should return the workflow we created."""
        with patch("app.routers.workflows.WorkflowRunner") as MockRunner:
            instance = MockRunner.return_value
            instance.run = AsyncMock()
            create = client.post("/api/v1/workflows", json={"description": "Explain relativity"})

        wf_id = create.json()["id"]
        resp = client.get(f"/api/v1/workflows/{wf_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == wf_id

    def test_get_workflow_not_found_returns_404(self, client):
        """GET with non-existent ID should return 404."""
        import uuid
        resp = client.get(f"/api/v1/workflows/{uuid.uuid4()}")
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# GET /api/v1/workflows
# ---------------------------------------------------------------------------
class TestListWorkflows:
    def test_list_workflows_empty(self, client):
        """GET should return empty list when no workflows exist."""
        resp = client.get("/api/v1/workflows")
        assert resp.status_code == 200
        body = resp.json()
        assert body["workflows"] == []
        assert body["total"] == 0

    def test_list_workflows_returns_created(self, client):
        """GET should include created workflows."""
        with patch("app.routers.workflows.WorkflowRunner") as MockRunner:
            instance = MockRunner.return_value
            instance.run = AsyncMock()
            client.post("/api/v1/workflows", json={"description": "Workflow A"})
            client.post("/api/v1/workflows", json={"description": "Workflow B"})

        resp = client.get("/api/v1/workflows")
        body = resp.json()
        assert body["total"] == 2
        # Newest first
        assert body["workflows"][0]["description"] == "Workflow B"

    def test_list_workflows_pagination(self, client):
        """GET with skip/limit should paginate correctly."""
        with patch("app.routers.workflows.WorkflowRunner") as MockRunner:
            instance = MockRunner.return_value
            instance.run = AsyncMock()
            for i in range(5):
                client.post("/api/v1/workflows", json={"description": f"Workflow {i}"})

        resp = client.get("/api/v1/workflows?skip=2&limit=2")
        body = resp.json()
        assert body["total"] == 5
        assert len(body["workflows"]) == 2


# ---------------------------------------------------------------------------
# POST /api/v1/workflows/{id}/approve
# ---------------------------------------------------------------------------
class TestApproveWorkflow:
    def test_redis_approval_dispatches_resume_to_worker_stream(self, client, db_session, monkeypatch):
        class FakeRedis:
            def __init__(self):
                self.entries = []

            def ping(self):
                return True

            def xadd(self, stream, fields):
                self.entries.append((stream, fields))
                return "1-0"

            def hincrby(self, *_args):
                return 1

        fake = FakeRedis()
        monkeypatch.setattr(settings, "BROKER_BACKEND", "redis")
        monkeypatch.setattr(task_queue, "redis_client", lambda: fake)
        db_session.add(WorkflowModel(
            id="wf-redis-approve",
            workspace_id="default",
            description="Resume through the worker",
            status="awaiting_approval",
        ))
        db_session.commit()

        response = client.post("/api/v1/workflows/wf-redis-approve/approve")
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "approved"
        assert len(fake.entries) == 1
        assert fake.entries[0][0] == task_queue.WORKFLOW_STREAM
        assert json.loads(fake.entries[0][1]["payload"])["action"] == "resume"

    def test_approve_nonexistent_workflow_returns_404(self, client):
        """Approving a non-existent workflow should return 404."""
        import uuid
        resp = client.post(f"/api/v1/workflows/{uuid.uuid4()}/approve")
        assert resp.status_code == 404

    def test_approve_pending_workflow_message(self, client):
        """Approving a workflow not yet in awaiting_approval state returns message."""
        with patch("app.routers.workflows.WorkflowRunner") as MockRunner:
            instance = MockRunner.return_value
            instance.run = AsyncMock()
            create = client.post("/api/v1/workflows", json={"description": "Make a plan"})

        wf_id = create.json()["id"]
        # Workflow is 'pending' at this point (background task hasn't run)
        resp = client.post(f"/api/v1/workflows/{wf_id}/approve")
        assert resp.status_code == 200
        assert "id" in resp.json()


# ---------------------------------------------------------------------------
# GET /api/v1/workflows/agents/config
# ---------------------------------------------------------------------------
class TestAgentConfig:
    def test_list_agent_configs(self, client):
        """Should return all 5 agent configurations."""
        resp = client.get("/api/v1/workflows/agents/config")
        assert resp.status_code == 200
        body = resp.json()
        assert "agents" in body
        roles = [a["role"] for a in body["agents"]]
        assert "researcher" in roles
        assert "designer"   in roles
        assert "developer"  in roles
        assert "analyst"    in roles
        assert "reviewer"   in roles
