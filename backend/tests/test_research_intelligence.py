"""
Tests for Capability #1: Research and Knowledge Intelligence.

Covers:
- Source-grounded web search tool & inline [[web_search: ...]] invocation
- Knowledge Graph extraction (nodes, edges, relations) & /api/v1/knowledge/graph
- PowerPoint (.pptx) research presentation export & /api/v1/projects download MIME type
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

from app.agents.specialized_agents import ToolCallLog, _inject_tool_results
from app.agents.tools.web_search import format_web_search, search_web_sources
from app.deliverables.generator import generate_pptx_deck
from app.knowledge.graph_builder import build_knowledge_graph
from app.models import DeliverableModel, ProjectModel


class TestWebSearchTool:
    def test_search_web_sources_with_mock_http(self):
        mock_ddg_resp = MagicMock(status_code=200)
        mock_ddg_resp.json.return_value = {
            "Heading": "Quantum Computing",
            "AbstractText": "Quantum computing uses qubits and superposition.",
            "AbstractURL": "https://example.org/quantum",
            "RelatedTopics": [],
        }

        mock_wiki_resp = MagicMock(status_code=200)
        mock_wiki_resp.json.return_value = [
            "quantum",
            ["Quantum mechanics"],
            ["Fundamental physics theory."],
            ["https://en.wikipedia.org/wiki/Quantum_mechanics"],
        ]

        mock_client = MagicMock()
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client.get.side_effect = [mock_ddg_resp, mock_wiki_resp]

        with patch("app.agents.tools.web_search.httpx.Client", return_value=mock_client):
            hits = search_web_sources("Quantum Computing", max_results=3)

        assert len(hits) == 2
        assert hits[0]["url"] == "https://example.org/quantum"
        assert "Wikipedia" in hits[1]["url"] or "wikipedia.org" in hits[1]["url"]

    def test_inline_web_search_injection(self):
        log = ToolCallLog()
        with patch(
            "app.agents.tools.web_search.search_web_sources",
            return_value=[{"title": "FastAPI Docs", "snippet": "Modern Python web API.", "url": "https://fastapi.tiangolo.com"}],
        ):
            out = _inject_tool_results(
                "References:\n[[web_search: FastAPI Python]]",
                ["web_search"],
                log,
            )
        assert "https://fastapi.tiangolo.com" in out
        assert not log.is_empty()

    def test_offline_returns_graceful_message(self):
        with patch("app.agents.tools.web_search.httpx.Client", side_effect=Exception("Offline")):
            msg = format_web_search("test query")
        assert "No live web sources reachable" in msg


class TestKnowledgeGraph:
    def test_builds_concepts_and_relations(self):
        docs = [
            ("arch.md", "FastAPI uses SQLAlchemy. Aether Intelligence leverages ChromaDB and FastAPI."),
            ("notes.md", "ChromaDB produces Semantic Vectors for FastAPI."),
        ]
        graph = build_knowledge_graph(docs)
        node_labels = {n["label"] for n in graph["nodes"]}
        assert "arch.md" in node_labels
        assert "FastAPI" in node_labels
        assert "ChromaDB" in node_labels
        assert any(e["relation"] in ("uses", "mentions", "related_to") for e in graph["edges"])

    def test_knowledge_graph_and_web_search_endpoints(self, client):
        # Ingest document then fetch workspace graph
        client.post(
            "/api/v1/knowledge/ingest",
            json={
                "source": "research_paper.md",
                "doc_type": "markdown",
                "content": "LangGraph uses Checkpoints. PyTorch builds Neural Networks.",
            },
        )
        graph_res = client.get("/api/v1/knowledge/graph")
        assert graph_res.status_code == 200
        data = graph_res.json()
        assert len(data["nodes"]) >= 2
        assert len(data["edges"]) >= 1

        post_res = client.post(
            "/api/v1/knowledge/graph",
            json={"title": "AdHoc", "content": "Kubernetes orchestrates Docker Containers."},
        )
        assert post_res.status_code == 200
        assert any(n["label"] == "Kubernetes" for n in post_res.json()["nodes"])

        with patch(
            "app.routers.knowledge.search_web_sources",
            return_value=[{"title": "Source A", "snippet": "Snippet", "url": "https://example.com"}],
        ):
            ws_res = client.post("/api/v1/knowledge/web-search", json={"query": "AI agents"})
        assert ws_res.status_code == 200
        assert ws_res.json()["total"] == 1


class TestPresentationExport:
    def test_generate_and_download_pptx(self, client, db_session):
        proj = ProjectModel(name="Research Briefing", scenario="general")
        db_session.add(proj)
        db_session.commit()
        db_session.refresh(proj)

        out_path = generate_pptx_deck(
            proj.id,
            "Quantum AI Survey",
            {"Executive Summary": "Key breakthrough.\nSecond point.", "Citations": "Source 1"},
            "presentation.pptx",
        )
        assert Path(out_path).exists()
        assert out_path.endswith(".pptx")

        db_session.add(
            DeliverableModel(
                project_id=proj.id,
                filename="presentation.pptx",
                file_type="pptx",
                mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                size_bytes=Path(out_path).stat().st_size,
            )
        )
        db_session.commit()

        dl = client.get(f"/api/v1/projects/{proj.id}/deliverables/presentation.pptx")
        assert dl.status_code == 200
        assert "presentationml" in dl.headers["content-type"]
