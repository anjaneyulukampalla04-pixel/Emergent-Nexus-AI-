"""
Aether Intelligence API — FastAPI application entry point (Phase 4).

Production Hardened Enterprise Edition:
- Multi-tenancy & RBAC (auth, workspaces, governance)
- Durable workflow checkpointing & worker queue broker
- Prometheus /metrics & Kubernetes readiness/liveness probes
- Immutable audit logging, encryption at rest, AI output guardrails
"""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, get_db, init_db
from app.observability.metrics import REQUEST_COUNT, render_prometheus_metrics
from app.routers import (
    analytics,
    auth,
    automation,
    governance,
    hr,
    knowledge,
    llm_providers,
    ops,
    projects,
    security_scan,
    tasks,
    traces,
    workflows,
    workspaces,
)
from app.security.auth import ensure_default_workspace

logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting %s v0.4.0 (env=%s) …", settings.APP_NAME, settings.ENVIRONMENT)
    init_db()
    db = SessionLocal()
    try:
        ensure_default_workspace(db)
    finally:
        db.close()
    yield
    logger.info("Shutting down %s …", settings.APP_NAME)


app = FastAPI(
    title="Aether Intelligence API",
    version="0.4.0",
    description=(
        "Autonomous multi-agent AI platform. "
        "Phase 4: Production Hardening, Multi-Tenancy, RBAC, Checkpointing & Observability."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def prometheus_request_middleware(request: Request, call_next):
    response = await call_next(request)
    REQUEST_COUNT.labels(method=request.method, path=request.url.path).inc()
    return response


app.include_router(auth.router)
app.include_router(workspaces.router)
app.include_router(governance.router)
app.include_router(ops.router)
app.include_router(analytics.router)
app.include_router(automation.router)
app.include_router(security_scan.router)
app.include_router(hr.router)
app.include_router(tasks.router)
app.include_router(workflows.router)
app.include_router(projects.router)
app.include_router(knowledge.router)
app.include_router(traces.router)
app.include_router(llm_providers.router)


@app.get("/", tags=["meta"])
def root():
    return {
        "name": "Aether Intelligence",
        "version": "0.4.0",
        "environment": settings.ENVIRONMENT,
        "status": "operational",
    }


@app.get("/health", tags=["meta"])
@app.get("/health/live", tags=["meta"])
def health():
    return {"status": "healthy"}


@app.get("/health/ready", tags=["meta"])
def readiness(db: Session = Depends(get_db)):
    """Kubernetes readiness probe verifying active DB connectivity."""
    db.execute(text("SELECT 1"))
    return {"status": "ready", "database": "connected"}


@app.get("/metrics", tags=["observability"])
def metrics():
    """Prometheus text-format metrics endpoint."""
    payload, media_type = render_prometheus_metrics()
    return Response(content=payload, media_type=media_type)
