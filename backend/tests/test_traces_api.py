"""
Tests for AgentOps Traces & Observability API (routers/traces.py).
"""

import json
import pytest

from app.main import app
from app.models import AgentTraceModel


class TestTracesAPI:
    def test_list_traces_and_metrics(self, client, db_session):
        # Insert test traces
        t1 = AgentTraceModel(
            workflow_id="wf-trace-1",
            agent_role="researcher",
            event_type="start",
            event_data=json.dumps({"task": "Research quantum"}),
        )
        t2 = AgentTraceModel(
            workflow_id="wf-trace-1",
            agent_role="researcher",
            event_type="complete",
            event_data=json.dumps({"tool_calls": "[]"}),
            prompt_tokens=150,
            completion_tokens=300,
            latency_ms=1200,
        )
        t3 = AgentTraceModel(
            workflow_id="wf-trace-1",
            agent_role="developer",
            event_type="complete",
            event_data=json.dumps({"tool_calls": "[]"}),
            prompt_tokens=200,
            completion_tokens=450,
            latency_ms=1800,
        )
        db_session.add_all([t1, t2, t3])
        db_session.commit()

        # List all
        res = client.get("/api/v1/traces")
        assert res.status_code == 200
        data = res.json()
        assert data["total"] >= 3
        assert data["total_prompt_tokens"] >= 350
        assert data["total_completion_tokens"] >= 750
        assert data["total_latency_ms"] >= 3000

        # Filter by workflow_id
        res_wf = client.get("/api/v1/traces?workflow_id=wf-trace-1")
        assert res_wf.status_code == 200
        assert res_wf.json()["total"] == 3

        # Filter by agent_role
        res_role = client.get("/api/v1/traces?agent_role=developer")
        assert res_role.status_code == 200
        assert len(res_role.json()["traces"]) == 1

        # Summary metrics
        res_metrics = client.get("/api/v1/traces/metrics?workflow_id=wf-trace-1")
        assert res_metrics.status_code == 200
        m = res_metrics.json()
        assert m["total_events"] == 3
        assert m["completed_runs"] == 2
        assert m["total_tokens"] == 1100
        assert m["avg_latency_ms"] == 1500.0
