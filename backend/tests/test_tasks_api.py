"""
Tests for the Task API endpoints (routers/tasks.py).

All OpenAI calls are mocked — no real API key is required.
"""

import uuid


# ---------------------------------------------------------------------------
# POST /api/v1/tasks
# ---------------------------------------------------------------------------
class TestCreateTask:
    """Tests for the task creation endpoint."""

    def test_create_task_success(self, client, mock_llm_response):
        """POST should create a task and return completed status."""
        mock_execute, expected_text = mock_llm_response
        resp = client.post(
            "/api/v1/tasks",
            json={"description": "Summarise quantum computing"},
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["status"] == "completed"
        assert body["result"] == expected_text
        assert body["error"] is None
        mock_execute.assert_awaited_once()
        # Ensure a valid UUID id was returned
        uuid.UUID(body["id"])

    def test_create_task_empty_description(self, client):
        """POST with empty description should return 422 Unprocessable Entity."""
        resp = client.post("/api/v1/tasks", json={"description": ""})
        assert resp.status_code == 422

    def test_create_task_whitespace_only(self, client):
        """POST with whitespace-only description should return 422."""
        resp = client.post("/api/v1/tasks", json={"description": "   "})
        assert resp.status_code == 422

    def test_create_task_missing_field(self, client):
        """POST with missing description field should return 422."""
        resp = client.post("/api/v1/tasks", json={})
        assert resp.status_code == 422

    def test_api_key_not_in_response(self, client, mock_llm_response):
        """The OpenAI API key must never appear in any response body."""
        resp = client.post(
            "/api/v1/tasks",
            json={"description": "Tell me a joke"},
        )
        assert "OPENAI_API_KEY" not in resp.text
        assert "your-openai-api-key" not in resp.text
        assert "not-set" not in resp.text


# ---------------------------------------------------------------------------
# GET /api/v1/tasks/{task_id}
# ---------------------------------------------------------------------------
class TestGetTask:
    """Tests for the single-task retrieval endpoint."""

    def test_get_task_by_id(self, client, mock_llm_response):
        """GET should return the task we just created."""
        create_resp = client.post(
            "/api/v1/tasks",
            json={"description": "Explain relativity"},
        )
        task_id = create_resp.json()["id"]

        resp = client.get(f"/api/v1/tasks/{task_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == task_id
        assert resp.json()["description"] == "Explain relativity"

    def test_get_task_not_found(self, client):
        """GET with a non-existent UUID should return 404."""
        fake_id = str(uuid.uuid4())
        resp = client.get(f"/api/v1/tasks/{fake_id}")
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# GET /api/v1/tasks
# ---------------------------------------------------------------------------
class TestListTasks:
    """Tests for the task list endpoint."""

    def test_list_tasks_empty(self, client):
        """GET should return an empty list when no tasks exist."""
        resp = client.get("/api/v1/tasks")
        assert resp.status_code == 200
        body = resp.json()
        assert body["tasks"] == []
        assert body["total"] == 0

    def test_list_tasks_returns_created(self, client, mock_llm_response):
        """GET should include tasks we created, newest first."""
        client.post("/api/v1/tasks", json={"description": "Task one"})
        client.post("/api/v1/tasks", json={"description": "Task two"})

        resp = client.get("/api/v1/tasks")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        assert len(body["tasks"]) == 2
        # Newest first
        assert body["tasks"][0]["description"] == "Task two"

    def test_list_tasks_pagination(self, client, mock_llm_response):
        """GET with skip/limit should paginate correctly."""
        for i in range(5):
            client.post(
                "/api/v1/tasks", json={"description": f"Task {i}"}
            )

        resp = client.get("/api/v1/tasks?skip=2&limit=2")
        body = resp.json()
        assert body["total"] == 5
        assert len(body["tasks"]) == 2
