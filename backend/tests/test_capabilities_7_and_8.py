"""
Tests for Capabilities #7 and #8:
  #7 Agent Collaboration Visualization (PRD #13)
  #8 Shared Knowledge & Persistent Project Memory (PRD #14)
"""

import asyncio
import io
import json
from unittest.mock import AsyncMock, patch

from reportlab.pdfgen import canvas

from app.agents.specialized_agents import AgentExecutionResult
from app.knowledge.knowledge_store import query_knowledge
from app.models import (
    AgentJobModel,
    AgentTraceModel,
    ProjectMemoryModel,
    WorkflowModel,
)
from app.orchestration.workflow_runner import WorkflowRunner


def _make_pdf_bytes(text: str) -> bytes:
    """Create a valid in-memory PDF document using reportlab."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, text)
    c.showPage()
    c.save()
    buf.seek(0)
    return buf.read()


class TestAgentCollaborationVisualization:
    def test_collaboration_graph_nodes_edges_and_communication_events(self, client, db_session):
        wf = WorkflowModel(
            id="wf-collab-1",
            workspace_id="default",
            description="Design and test a microservice payment gateway",
            status="completed",
            orchestrator_plan=json.dumps([
                {"step": 1, "agent_role": "backend_dev", "task": "Build REST endpoints"},
                {"step": 2, "agent_role": "tester", "task": "Write automated integration tests"},
            ]),
        )
        j1 = AgentJobModel(
            id="job-collab-1",
            workflow_id="wf-collab-1",
            agent_role="backend_dev",
            display_name="Backend Engineer",
            step_order=1,
            status="completed",
            uses_previous_output=False,
            input_text="Build FastAPI payment endpoints",
            output_text="Implemented /pay and /refund routes.",
        )
        j2 = AgentJobModel(
            id="job-collab-2",
            workflow_id="wf-collab-1",
            agent_role="tester",
            display_name="QA Engineer",
            step_order=2,
            status="completed",
            uses_previous_output=True,
            input_text="Write pytest suite for payment endpoints",
            output_text="All 12 pytest cases passed.",
        )
        tr1 = AgentTraceModel(
            workspace_id="default",
            workflow_id="wf-collab-1",
            agent_job_id="job-collab-1",
            agent_role="backend_dev",
            event_type="complete",
            model_used="gpt-4o-mini",
            prompt_tokens=150,
            completion_tokens=200,
            latency_ms=420,
            event_data=json.dumps({"output_preview": "Implemented /pay and /refund routes."}),
        )
        tr2 = AgentTraceModel(
            workspace_id="default",
            workflow_id="wf-collab-1",
            agent_job_id="job-collab-2",
            agent_role="tester",
            event_type="complete",
            model_used="gpt-4o-mini",
            prompt_tokens=120,
            completion_tokens=180,
            latency_ms=310,
            event_data=json.dumps({"output_preview": "All 12 pytest cases passed."}),
        )
        db_session.add_all([wf, j1, j2, tr1, tr2])
        db_session.commit()

        res = client.get("/api/v1/workflows/wf-collab-1/collaboration")
        assert res.status_code == 200, res.text
        graph = res.json()

        assert graph["workflow_id"] == "wf-collab-1"
        assert graph["workflow_status"] == "completed"

        node_ids = [n["id"] for n in graph["nodes"]]
        assert node_ids == ["orchestrator", "job-collab-1", "job-collab-2", "deliverables"]

        j1_node = graph["nodes"][1]
        assert j1_node["tokens"] == 350
        assert j1_node["latency_ms"] == 420

        edges = [(e["source"], e["target"], e["label"], e["active"]) for e in graph["edges"]]
        assert ("orchestrator", "job-collab-1", "assigns task", True) in edges
        assert ("job-collab-1", "job-collab-2", "context handoff", True) in edges
        assert ("job-collab-2", "deliverables", "packages output", True) in edges
        assert len(graph["communication_events"]) == 2


class TestSharedKnowledgeAndMemory:
    def test_pdf_upload_extraction_and_workspace_scoped_rag(self, client):
        pdf_bytes = _make_pdf_bytes("Quantum ledger consensus protocol uses BFT finality in 400ms.")
        res = client.post(
            "/api/v1/knowledge/upload",
            files={"file": ("whitepaper.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["source"] == "whitepaper.pdf"
        assert body["doc_type"] == "pdf"
        assert body["chunk_count"] >= 1

        # Query default workspace hits uploaded PDF text
        q_res = client.post(
            "/api/v1/knowledge/query",
            json={"query": "BFT finality 400ms", "n_results": 3},
        )
        assert q_res.status_code == 200
        assert "400ms" in q_res.json()["context"]

        # Workspace isolation check: querying an unrelated workspace excludes default docs
        isolated = query_knowledge("BFT finality 400ms", n_results=3, workspace_id="isolated_ws_check")
        assert "400ms" not in isolated

    def test_persistent_project_memory_crud(self, client):
        create_res = client.post(
            "/api/v1/knowledge/memory",
            json={
                "memory_key": "compliance_rule",
                "memory_value": "All API endpoints must enforce TLS 1.3 and audit logging.",
            },
        )
        assert create_res.status_code == 201, create_res.text
        created = create_res.json()
        mem_id = created["id"]

        list_res = client.get("/api/v1/knowledge/memory")
        assert list_res.status_code == 200
        assert any(m["id"] == mem_id and m["memory_key"] == "compliance_rule" for m in list_res.json())

        del_res = client.delete(f"/api/v1/knowledge/memory/{mem_id}")
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] == mem_id

        not_found = client.delete(f"/api/v1/knowledge/memory/{mem_id}")
        assert not_found.status_code == 404

    def test_workflow_runner_injects_and_persists_project_memory(self, db_session):
        db_session.add(
            ProjectMemoryModel(
                workspace_id="default",
                agent_role="user",
                memory_key="architecture_rule",
                memory_value="Use PostgreSQL 16 and Redis for all services.",
            )
        )
        wf = WorkflowModel(
            id="wf-mem-runner-1",
            workspace_id="default",
            description="Build analytics ingestion pipeline",
            status="running",
            orchestrator_plan=json.dumps([{"step": 1, "agent_role": "backend_dev", "task": "Design DB"}]),
        )
        job = AgentJobModel(
            id="job-mem-runner-1",
            workflow_id="wf-mem-runner-1",
            agent_role="backend_dev",
            display_name="Backend Engineer",
            step_order=1,
            status="pending",
            uses_previous_output=False,
            input_text="Design database schema for ingestion pipeline",
        )
        db_session.add_all([wf, job])
        db_session.commit()

        mock_result = AgentExecutionResult(
            output_text="Designed PostgreSQL 16 schema with Redis stream ingestion queue.",
            tool_calls_json="[]",
            prompt_tokens=100,
            completion_tokens=80,
            latency_ms=150,
            model_used="gpt-4o-mini",
            estimated_cost_usd=0.0001,
        )

        runner = WorkflowRunner(api_key="test-key", model="gpt-4o-mini")
        with patch("app.agents.specialized_agents.SpecializedAgent.execute", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = mock_result
            asyncio.run(
                runner._run_jobs_sequentially(
                    wf=wf,
                    jobs=[job],
                    db=db_session,
                    start_step=1,
                    initial_previous_output=None,
                )
            )

        assert mock_exec.called
        call_kwargs = mock_exec.call_args.kwargs
        assert call_kwargs["workspace_id"] == "default"
        assert "architecture_rule" in (call_kwargs["project_memory"] or "")
        assert "Use PostgreSQL 16 and Redis" in (call_kwargs["project_memory"] or "")

        saved_outcomes = (
            db_session.query(ProjectMemoryModel)
            .filter(ProjectMemoryModel.workflow_id == "wf-mem-runner-1")
            .all()
        )
        assert len(saved_outcomes) == 1
        assert "PostgreSQL 16 schema" in saved_outcomes[0].memory_value
