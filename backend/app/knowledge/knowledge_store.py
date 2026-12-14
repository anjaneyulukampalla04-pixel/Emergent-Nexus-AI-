"""
Knowledge Store — Phase 3.

Manages document ingestion and retrieval-augmented generation (RAG).

Design:
- Uses ChromaDB (embedded, no external server needed) as the vector store.
- Embeddings: ChromaDB's built-in default embedding function (uses
  sentence-transformers/all-MiniLM-L6-v2 locally) so there is no extra API call.
- Each document is chunked into ~500-char windows with 50-char overlap and stored
  with its source metadata.
- `query_knowledge()` returns the top-k most relevant chunks for a given query.

The collection is persisted on disk at CHROMA_DIR (configurable via .env).
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import textwrap
import uuid
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Fast, Self-Contained Embedding Function (Offline & Deterministic)
# ---------------------------------------------------------------------------
class FastLocalEmbedding:
    """
    Lightweight feature-hashing embedding function for ChromaDB.
    Works 100% offline with zero external downloads, deterministic, and fast.
    """
    def __init__(self, dim: int = 128):
        self.dim = dim

    @staticmethod
    def name() -> str:
        return "fast_local"

    def is_legacy(self) -> bool:
        return False

    def default_space(self) -> str:
        return "cosine"

    def supported_spaces(self) -> list[str]:
        return ["cosine", "l2", "ip"]

    def get_config(self) -> dict:
        return {"dim": self.dim}

    @staticmethod
    def build_from_config(config: dict) -> FastLocalEmbedding:
        return FastLocalEmbedding(dim=config.get("dim", 128))

    def embed_query(self, input: list[str]) -> list[list[float]]:
        return self(input)

    def __call__(self, input: list[str]) -> list[list[float]]:
        embeddings: list[list[float]] = []
        for text in input:
            tokens = re.findall(r"\w+", (text or "").lower())
            vec = [0.0] * self.dim
            if not tokens:
                embeddings.append(vec)
                continue
            for tok in tokens:
                h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
                idx = h % self.dim
                sign = 1.0 if (h >> 8) & 1 else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            embeddings.append([x / norm for x in vec])
        return embeddings


# ---------------------------------------------------------------------------
# Lazy singleton — ChromaDB client & collection
# ---------------------------------------------------------------------------
_chroma_client = None
_collection = None

CHROMA_DIR = Path(os.getenv("CHROMA_DIR", "./chroma_store"))
COLLECTION_NAME = "aether_knowledge"
CHUNK_SIZE = 500
CHUNK_OVERLAP = 50


def _get_collection():
    """Return (and lazily initialise) the ChromaDB collection."""
    global _chroma_client, _collection
    if _collection is not None:
        return _collection

    try:
        import chromadb  # type: ignore

        CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        _chroma_client = chromadb.PersistentClient(path=str(CHROMA_DIR))
        ef = FastLocalEmbedding()
        _collection = _chroma_client.get_or_create_collection(
            name=COLLECTION_NAME,
            embedding_function=ef,
            metadata={"hnsw:space": "cosine"},
        )
        logger.info("ChromaDB collection '%s' ready with FastLocalEmbedding.", COLLECTION_NAME)
        return _collection
    except Exception as exc:  # pragma: no cover
        logger.error("ChromaDB init failed: %s", exc)
        raise


# ---------------------------------------------------------------------------
# Text chunking
# ---------------------------------------------------------------------------
def _chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Split *text* into overlapping character-level windows."""
    if not text:
        return []
    chunks: List[str] = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunks.append(text[start:end].strip())
        if end == len(text):
            break
        start = end - overlap
    return [c for c in chunks if c]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def ingest_document(
    content: str,
    source: str,
    doc_type: str = "text",
    project_id: Optional[str] = None,
    workspace_id: str = "default",
) -> int:
    """
    Chunk and embed *content* into the knowledge store.

    Args:
        content:      Raw text to ingest.
        source:       Human-readable source label (e.g. filename, URL).
        doc_type:     Category tag, e.g. "text", "pdf", "url".
        project_id:   Optional project scope; used as a metadata filter.
        workspace_id: Tenant workspace scope for isolation.

    Returns:
        Number of chunks ingested.
    """
    collection = _get_collection()
    chunks = _chunk_text(content)
    if not chunks:
        logger.warning("ingest_document: no chunks produced for source=%r", source)
        return 0

    ids = [str(uuid.uuid4()) for _ in chunks]
    metadatas = [
        {
            "source": source,
            "doc_type": doc_type,
            "project_id": project_id or "",
            "workspace_id": workspace_id or "default",
            "chunk_index": i,
        }
        for i, _ in enumerate(chunks)
    ]

    collection.add(documents=chunks, ids=ids, metadatas=metadatas)
    logger.info("Ingested %d chunks from source=%r (workspace=%s)", len(chunks), source, workspace_id)
    return len(chunks)


def query_knowledge(
    query: str,
    n_results: int = 5,
    project_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
) -> str:
    """
    Retrieve the most relevant document chunks for *query*.

    Returns a formatted string ready to be injected into an agent prompt.
    Returns an empty string if the collection is empty or the query fails.
    """
    if not query:
        return ""

    try:
        collection = _get_collection()

        filters = []
        if project_id:
            filters.append({"project_id": project_id})
        if workspace_id:
            filters.append({"workspace_id": workspace_id})

        if len(filters) == 1:
            where = filters[0]
        elif len(filters) > 1:
            where = {"$and": filters}
        else:
            where = None

        results = collection.query(
            query_texts=[query],
            n_results=min(n_results, max(1, collection.count())),
            where=where,
            include=["documents", "metadatas", "distances"],
        )
    except Exception as exc:
        logger.warning("Knowledge query failed: %s", exc)
        return ""

    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]

    if not documents:
        return ""

    lines = ["### Relevant Knowledge"]
    for doc, meta in zip(documents, metadatas):
        source = meta.get("source", "unknown")
        lines.append(f"\n**Source: {source}**\n{textwrap.indent(doc, '  ')}")

    return "\n".join(lines)


def list_documents(project_id: Optional[str] = None) -> List[dict]:
    """
    Return a summary list of unique sources in the knowledge store.

    Each entry: { source, doc_type, chunk_count, project_id }
    """
    try:
        collection = _get_collection()
        where = {"project_id": project_id} if project_id else None
        results = collection.get(where=where, include=["metadatas"])
        metadatas = results.get("metadatas", [])
    except Exception as exc:
        logger.warning("list_documents failed: %s", exc)
        return []

    # Aggregate by source
    agg: dict[str, dict] = {}
    for meta in metadatas:
        src = meta.get("source", "unknown")
        if src not in agg:
            agg[src] = {
                "source": src,
                "doc_type": meta.get("doc_type", "text"),
                "chunk_count": 0,
                "project_id": meta.get("project_id", ""),
            }
        agg[src]["chunk_count"] += 1

    return list(agg.values())


def delete_document(source: str) -> int:
    """Delete all chunks from a given source. Returns number deleted."""
    try:
        collection = _get_collection()
        results = collection.get(where={"source": source}, include=["metadatas"])
        ids = results.get("ids", [])
        if ids:
            collection.delete(ids=ids)
        logger.info("Deleted %d chunks for source=%r", len(ids), source)
        return len(ids)
    except Exception as exc:
        logger.warning("delete_document failed: %s", exc)
        return 0


def get_documents_text(sources: Optional[List[str]] = None) -> List[tuple[str, str]]:
    """
    Return `(source, combined_text)` pairs from stored chunks for Knowledge Graph generation.
    Optionally filtered to *sources*.
    """
    try:
        collection = _get_collection()
        results = collection.get(include=["documents", "metadatas"])
        docs = results.get("documents", []) or []
        metas = results.get("metadatas", []) or []
    except Exception as exc:
        logger.warning("get_documents_text failed: %s", exc)
        return []

    grouped: dict[str, list[str]] = {}
    allowed = set(sources) if sources is not None else None
    for doc, meta in zip(docs, metas):
        src = (meta or {}).get("source", "unknown")
        if allowed is not None and src not in allowed:
            continue
        grouped.setdefault(src, []).append(doc)

    return [(src, "\n".join(parts)) for src, parts in grouped.items()]
