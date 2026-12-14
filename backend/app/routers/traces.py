"""
AgentOps Observability & Traces Router — Phase 3 & Phase 4 (Tenant Scoped).

Endpoints:
  GET /api/v1/traces         — List execution traces with token/latency metrics
  GET /api/v1/traces/metrics — Summary metrics across all agent executions
"""

import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AgentJobModel, AgentTraceModel, QualityEvaluationModel, WorkflowModel
from app.observability.quality_evaluator import evaluate_workflow_quality
from app.schemas import AgentTraceListResponse
from app.security.auth import verify_workspace_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/traces", tags=["traces"])


@router.get("", response_model=AgentTraceListResponse)
def list_traces(
    workflow_id: Optional[str] = Query(None),
    agent_role: Optional[str] = Query(None),
    event_type: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """List workspace-scoped execution traces with token consumption and latency metrics."""
    query = db.query(AgentTraceModel).filter(AgentTraceModel.workspace_id == workspace_id)
    if workflow_id:
        query = query.filter(AgentTraceModel.workflow_id == workflow_id)
    if agent_role:
        query = query.filter(AgentTraceModel.agent_role == agent_role)
    if event_type:
        query = query.filter(AgentTraceModel.event_type == event_type)

    total = query.count()
    traces = query.order_by(AgentTraceModel.created_at.desc()).offset(skip).limit(limit).all()

    token_query = db.query(
        func.coalesce(func.sum(AgentTraceModel.prompt_tokens), 0),
        func.coalesce(func.sum(AgentTraceModel.completion_tokens), 0),
        func.coalesce(func.sum(AgentTraceModel.latency_ms), 0),
    ).filter(AgentTraceModel.workspace_id == workspace_id)
    if workflow_id:
        token_query = token_query.filter(AgentTraceModel.workflow_id == workflow_id)

    prompt_toks, comp_toks, lat_total = token_query.first() or (0, 0, 0)

    return AgentTraceListResponse(
        traces=traces,
        total=total,
        total_prompt_tokens=int(prompt_toks),
        total_completion_tokens=int(comp_toks),
        total_latency_ms=int(lat_total),
    )


@router.get("/metrics")
def get_trace_metrics(
    workflow_id: Optional[str] = Query(None),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Aggregate execution metrics for the active workspace."""
    q = db.query(AgentTraceModel).filter(AgentTraceModel.workspace_id == workspace_id)
    if workflow_id:
        q = q.filter(AgentTraceModel.workflow_id == workflow_id)

    total_events = q.count()
    completed_runs = q.filter(AgentTraceModel.event_type == "complete").count()
    errors = q.filter(AgentTraceModel.event_type == "error").count()

    stats = db.query(
        func.coalesce(func.sum(AgentTraceModel.prompt_tokens), 0),
        func.coalesce(func.sum(AgentTraceModel.completion_tokens), 0),
        func.coalesce(func.avg(AgentTraceModel.latency_ms), 0),
    ).filter(AgentTraceModel.workspace_id == workspace_id)
    if workflow_id:
        stats = stats.filter(AgentTraceModel.workflow_id == workflow_id)

    prompt_toks, comp_toks, avg_lat = stats.first() or (0, 0, 0)

    return {
        "total_events": total_events,
        "completed_runs": completed_runs,
        "errors": errors,
        "total_prompt_tokens": int(prompt_toks),
        "total_completion_tokens": int(comp_toks),
        "total_tokens": int(prompt_toks + comp_toks),
        "avg_latency_ms": round(float(avg_lat), 1),
    }


@router.get("/evaluations")
def list_quality_evaluations(
    workflow_id: Optional[str] = Query(None),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """List 5-dimension AI quality evaluations for completed workflows (PRD #11)."""
    q = db.query(QualityEvaluationModel).filter(QualityEvaluationModel.workspace_id == workspace_id)
    if workflow_id:
        q = q.filter(QualityEvaluationModel.workflow_id == workflow_id)
    rows = q.order_by(QualityEvaluationModel.created_at.desc()).limit(50).all()
    return [
        {
            "id": r.id,
            "workflow_id": r.workflow_id,
            "accuracy_score": r.accuracy_score,
            "relevance_score": r.relevance_score,
            "completeness_score": r.completeness_score,
            "task_success_score": r.task_success_score,
            "validity_score": r.validity_score,
            "overall_score": r.overall_score,
            "evaluation_method": r.evaluation_method,
            "disclaimer": r.disclaimer,
            "details": json.loads(r.details_json or "{}"),
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.post("/evaluations/{workflow_id}")
def run_quality_evaluation(
    workflow_id: str,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    db: Session = Depends(get_db),
):
    """Trigger or refresh 5-dimension AI quality evaluation for a workflow."""
    wf = (
        db.query(WorkflowModel)
        .filter(WorkflowModel.id == workflow_id, WorkflowModel.workspace_id == workspace_id)
        .first()
    )
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found.")
    jobs = db.query(AgentJobModel).filter(AgentJobModel.workflow_id == workflow_id).all()
    ev = evaluate_workflow_quality(wf, jobs, db)
    return {
        "id": ev.id,
        "workflow_id": ev.workflow_id,
        "accuracy_score": ev.accuracy_score,
        "relevance_score": ev.relevance_score,
        "completeness_score": ev.completeness_score,
        "task_success_score": ev.task_success_score,
        "validity_score": ev.validity_score,
        "overall_score": ev.overall_score,
        "evaluation_method": ev.evaluation_method,
        "disclaimer": ev.disclaimer,
        "details": json.loads(ev.details_json or "{}"),
    }
