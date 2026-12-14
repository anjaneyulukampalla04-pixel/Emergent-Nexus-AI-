"""
Tests for the Knowledge Hub API (routers/knowledge.py) and Knowledge Store.
"""

from unittest.mock import patch
import io
import pytest

from app.database import Base
from app.main import app


class TestKnowledgeIngest:
    def test_document_upload_rejects_unsupported_format_and_oversized_file(self, client, monkeypatch):
        import app.routers.knowledge as knowledge_router

        unsupported = client.post(
            "/api/v1/knowledge/upload",
            files={"file": ("notes.exe", io.BytesIO(b"not a document"), "application/octet-stream")},
        )
        assert unsupported.status_code == 415

        monkeypatch.setattr(knowledge_router, "MAX_KNOWLEDGE_UPLOAD_BYTES", 4)
        oversized = client.post(
            "/api/v1/knowledge/upload",
            files={"file": ("notes.txt", io.BytesIO(b"12345"), "text/plain")},
        )
        assert oversized.status_code == 413

    def test_ingest_text_success(self, client):
        payload = {
            "content": "Aether Intelligence incorporates multi-agent architecture and RAG knowledge.",
            "source": "architecture_overview.txt",
            "doc_type": "text",
            "project_id": "proj-test-1",
        }
        res = client.post("/api/v1/knowledge/ingest", json=payload)
        assert res.status_code == 201
        data = res.json()
        assert data["source"] == "architecture_overview.txt"
        assert data["chunk_count"] >= 1
        assert "knowledge_doc_id" in data

    def test_ingest_empty_content_fails(self, client):
        payload = {
            "content": "   ",
            "source": "empty.txt",
        }
        res = client.post("/api/v1/knowledge/ingest", json=payload)
        assert res.status_code == 422

    def test_ingest_empty_source_fails(self, client):
        payload = {
            "content": "Some valid content here.",
            "source": "   ",
        }
        res = client.post("/api/v1/knowledge/ingest", json=payload)
        assert res.status_code == 422


class TestKnowledgeQuery:
    def test_query_knowledge_success(self, client):
        # Ingest first
        client.post("/api/v1/knowledge/ingest", json={
            "content": "Quantum algorithms achieve exponential speedup over classical algorithms.",
            "source": "quantum_notes.md",
            "doc_type": "markdown",
        })

        query_payload = {
            "query": "exponential speedup in quantum algorithms",
            "n_results": 2,
        }
        res = client.post("/api/v1/knowledge/query", json=query_payload)
        assert res.status_code == 200
        data = res.json()
        assert data["query"] == "exponential speedup in quantum algorithms"
        assert "context" in data

    def test_query_empty_string_fails(self, client):
        res = client.post("/api/v1/knowledge/query", json={"query": "  "})
        assert res.status_code == 422


class TestKnowledgeDocumentsListAndDelete:
    def test_list_and_delete_documents(self, client):
        # Ingest a document
        client.post("/api/v1/knowledge/ingest", json={
            "content": "Financial assumptions: Year 1 margin is 65%.",
            "source": "financial_doc.txt",
            "doc_type": "text",
            "project_id": "proj-finance",
        })

        # List
        res = client.get("/api/v1/knowledge/documents?project_id=proj-finance")
        assert res.status_code == 200
        docs = res.json()
        assert any(d["source"] == "financial_doc.txt" for d in docs)

        # Delete
        del_res = client.delete("/api/v1/knowledge/documents/financial_doc.txt")
        assert del_res.status_code == 200
        assert "chunks_deleted" in del_res.json()
