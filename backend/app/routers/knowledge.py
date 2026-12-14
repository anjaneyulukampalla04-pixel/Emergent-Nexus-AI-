"""
Knowledge Hub Router — Phase 3 & Phase 4 (Tenant & RBAC Scoped).

Endpoints:
  POST   /api/v1/knowledge/ingest     — Ingest text document into vector store
  POST   /api/v1/knowledge/upload     — Upload file (txt, md, json, etc.)
  POST   /api/v1/knowledge/query      — Query knowledge via vector similarity
  GET    /api/v1/knowledge/documents  — List ingested documents
  DELETE /api/v1/knowledge/documents/{source} — Delete document chunks
"""

import logging
import os
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from app.agents.tools.web_search import search_web_sources
from app.database import get_db
from app.knowledge.graph_builder import build_knowledge_graph
from app.knowledge.knowledge_store import (
    delete_document as store_delete_doc,
    get_documents_text,
    ingest_document,
    query_knowledge,
)
from app.models import KnowledgeDocumentModel, ProjectMemoryModel
from app.schemas import (
    IngestDocumentResponse,
    KnowledgeDocResponse,
    QueryKnowledgeRequest,
    QueryKnowledgeResponse,
    _sanitize_text,
)
from app.security.auth import verify_workspace_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])
MAX_KNOWLEDGE_UPLOAD_BYTES = 25 * 1024 * 1024
SUPPORTED_KNOWLEDGE_EXTENSIONS = {".pdf", ".txt", ".md", ".markdown", ".json", ".csv"}


class IngestTextRequest(BaseModel):
    content: str
    source: str
    doc_type: str = "text"
    project_id: Optional[str] = None

    @field_validator("content")
    @classmethod
    def validate_content(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Content must not be empty.")
        if len(v) > 500000:
            raise ValueError("Content exceeds maximum allowed size (500KB).")
        return v

    @field_validator("source")
    @classmethod
    def validate_source(cls, v: str) -> str:
        v = _sanitize_text(v)
        if not v:
            raise ValueError("Source must not be empty.")
        return v


@router.post("/ingest", response_model=IngestDocumentResponse, status_code=status.HTTP_201_CREATED)
def ingest_text_document(
    payload: IngestTextRequest,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    db: Session = Depends(get_db),
):
    """Ingest a text document into the workspace-scoped vector knowledge store."""
    chunk_count = ingest_document(
        content=payload.content,
        source=payload.source,
        doc_type=payload.doc_type,
        project_id=payload.project_id,
        workspace_id=workspace_id,
    )

    doc_record = KnowledgeDocumentModel(
        workspace_id=workspace_id,
        project_id=payload.project_id,
        source=payload.source,
        doc_type=payload.doc_type,
        chunk_count=chunk_count,
    )
    db.add(doc_record)
    db.commit()
    db.refresh(doc_record)

    logger.info("Ingested %d chunks from %s (workspace=%s)", chunk_count, payload.source, workspace_id)
    return IngestDocumentResponse(
        source=payload.source,
        chunk_count=chunk_count,
        doc_type=payload.doc_type,
        project_id=payload.project_id,
        knowledge_doc_id=doc_record.id,
    )


@router.post("/upload", response_model=IngestDocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document_file(
    file: UploadFile = File(...),
    project_id: Optional[str] = Form(None),
    workspace_id: str = Depends(verify_workspace_access("editor")),
    db: Session = Depends(get_db),
):
    """Upload a PDF, text, or markdown file directly to the workspace Knowledge Hub."""
    import io

    filename = file.filename or "uploaded_doc.txt"
    if os.path.splitext(filename)[1].lower() not in SUPPORTED_KNOWLEDGE_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Upload a PDF, text, Markdown, JSON, or CSV document.")
    content_bytes = await file.read(MAX_KNOWLEDGE_UPLOAD_BYTES + 1)
    if len(content_bytes) > MAX_KNOWLEDGE_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Knowledge Hub uploads are limited to 25 MB.")

    if filename.lower().endswith(".pdf"):
        try:
            import pypdf  # type: ignore
            reader = pypdf.PdfReader(io.BytesIO(content_bytes))
            content_text = "\n".join(page.extract_text() or "" for page in reader.pages)
            doc_type = "pdf"
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse PDF file: {exc}")
    else:
        try:
            content_text = content_bytes.decode("utf-8")
        except UnicodeDecodeError:
            content_text = content_bytes.decode("latin-1", errors="replace")
        doc_type = "markdown" if filename.endswith((".md", ".markdown")) else "text"

    if not content_text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file contains no extractable text.",
        )

    chunk_count = ingest_document(
        content=content_text,
        source=filename,
        doc_type=doc_type,
        project_id=project_id,
        workspace_id=workspace_id,
    )

    doc_record = KnowledgeDocumentModel(
        workspace_id=workspace_id,
        project_id=project_id,
        source=filename,
        doc_type=doc_type,
        chunk_count=chunk_count,
    )
    db.add(doc_record)
    db.commit()
    db.refresh(doc_record)

    return IngestDocumentResponse(
        source=filename,
        chunk_count=chunk_count,
        doc_type=doc_type,
        project_id=project_id,
        knowledge_doc_id=doc_record.id,
    )


@router.post("/query", response_model=QueryKnowledgeResponse)
def search_knowledge(
    payload: QueryKnowledgeRequest,
    workspace_id: str = Depends(verify_workspace_access("reader")),
):
    """Query workspace-scoped knowledge via semantic vector search."""
    context = query_knowledge(
        query=payload.query,
        n_results=payload.n_results,
        project_id=payload.project_id,
        workspace_id=workspace_id,
    )
    source_count = context.count("**Source:") if context else 0
    return QueryKnowledgeResponse(
        query=payload.query,
        context=context,
        source_count=source_count,
    )


@router.get("/documents", response_model=List[KnowledgeDocResponse])
def get_documents(
    project_id: Optional[str] = Query(None),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """List documents stored in the active workspace Knowledge Hub."""
    query = db.query(KnowledgeDocumentModel).filter(KnowledgeDocumentModel.workspace_id == workspace_id)
    if project_id:
        query = query.filter(KnowledgeDocumentModel.project_id == project_id)
    return query.order_by(KnowledgeDocumentModel.created_at.desc()).all()


@router.delete("/documents/{source}")
def delete_document_by_source(
    source: str,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    db: Session = Depends(get_db),
):
    """Delete a document and its vector embeddings from the workspace Knowledge Hub."""
    chunks_deleted = store_delete_doc(source)
    db.query(KnowledgeDocumentModel).filter(
        KnowledgeDocumentModel.source == source,
        KnowledgeDocumentModel.workspace_id == workspace_id,
    ).delete()
    db.commit()
    return {"message": f"Deleted document '{source}'.", "chunks_deleted": chunks_deleted}


@router.get("/graph")
def get_workspace_knowledge_graph(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Build and return the Knowledge Graph (nodes & edges) for documents in this workspace."""
    ws_sources = [
        d.source
        for d in db.query(KnowledgeDocumentModel)
        .filter(KnowledgeDocumentModel.workspace_id == workspace_id)
        .all()
    ]
    doc_pairs = get_documents_text(ws_sources) if ws_sources else []
    return build_knowledge_graph(doc_pairs)


class GraphBuildRequest(BaseModel):
    title: str = "Research Text"
    content: str


@router.post("/graph")
def build_graph_from_text(
    payload: GraphBuildRequest,
    workspace_id: str = Depends(verify_workspace_access("reader")),
):
    """Extract a structured Knowledge Graph from arbitrary text."""
    return build_knowledge_graph([(payload.title, payload.content)])


class WebSearchRequest(BaseModel):
    query: str
    max_results: int = 4


@router.post("/web-search")
def run_web_search(
    payload: WebSearchRequest,
    workspace_id: str = Depends(verify_workspace_access("reader")),
):
    """Execute a source-grounded web search and return cited references."""
    hits = search_web_sources(payload.query, max_results=min(8, max(1, payload.max_results)))
    return {"query": payload.query, "sources": hits, "total": len(hits)}


class MemoryCreateRequest(BaseModel):
    memory_key: str
    memory_value: str
    project_id: Optional[str] = None
    agent_role: Optional[str] = "user"


@router.get("/memory")
def list_project_memories(
    project_id: Optional[str] = Query(None),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """List persistent project & session memory items for this workspace (PRD #14)."""
    q = db.query(ProjectMemoryModel).filter(ProjectMemoryModel.workspace_id == workspace_id)
    if project_id:
        q = q.filter(ProjectMemoryModel.project_id == project_id)
    rows = q.order_by(ProjectMemoryModel.created_at.desc()).limit(50).all()
    return [
        {
            "id": r.id,
            "workspace_id": r.workspace_id,
            "project_id": r.project_id,
            "workflow_id": r.workflow_id,
            "agent_role": r.agent_role,
            "memory_key": r.memory_key,
            "memory_value": r.memory_value,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.post("/memory", status_code=status.HTTP_201_CREATED)
def add_project_memory(
    payload: MemoryCreateRequest,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    db: Session = Depends(get_db),
):
    """Store a persistent project/workspace memory fact reused by agents across workflows."""
    if not payload.memory_key.strip() or not payload.memory_value.strip():
        raise HTTPException(status_code=422, detail="Memory key and value must not be empty.")
    mem = ProjectMemoryModel(
        workspace_id=workspace_id,
        project_id=payload.project_id,
        agent_role=payload.agent_role or "user",
        memory_key=payload.memory_key.strip()[:200],
        memory_value=payload.memory_value.strip(),
    )
    db.add(mem)
    db.commit()
    db.refresh(mem)
    return {
        "id": mem.id,
        "memory_key": mem.memory_key,
        "memory_value": mem.memory_value,
        "agent_role": mem.agent_role,
        "created_at": mem.created_at,
    }


@router.delete("/memory/{memory_id}")
def delete_project_memory(
    memory_id: str,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    db: Session = Depends(get_db),
):
    """Delete a stored project memory item."""
    deleted = (
        db.query(ProjectMemoryModel)
        .filter(ProjectMemoryModel.id == memory_id, ProjectMemoryModel.workspace_id == workspace_id)
        .delete()
    )
    db.commit()
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory entry not found.")
    return {"deleted": memory_id}
