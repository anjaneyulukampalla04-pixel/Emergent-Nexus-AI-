"""
Workflow API router — multi-agent orchestration endpoints (Phase 4 Hardened).

Endpoints:
    POST   /api/v1/workflows                    Create and start a workflow.
    GET    /api/v1/workflows                    List workflows (paginated, workspace-scoped).
    GET    /api/v1/workflows/{id}               Get single workflow with all jobs.
    POST   /api/v1/workflows/{id}/approve       Approve the orchestrator plan -> start agents.
    POST   /api/v1/workflows/{id}/resume        Resume workflow from last saved checkpoint.
    GET    /api/v1/workflows/{id}/checkpoints   Inspect saved durable checkpoints.
    GET    /api/v1/workflows/agents/config      List available agent configs.
"""

from datetime import datetime, timezone
import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.agents.agent_configs import AGENT_CONFIGS
from app.config import settings
from app.database import get_db
from app.models import (
    AgentJobModel,
    AgentTraceModel,
    UserModel,
    WorkflowCheckpointModel,
    WorkflowCustomAgentModel,
    WorkflowModel,
)
from app.orchestration.task_queue import QueueUnavailableError, task_broker
from app.orchestration.workflow_runner import (
    WorkflowRunner,
    is_workflow_actively_running,
    is_workflow_waiting_for_approval,
)
from app.schemas import (
    ApproveWorkflowResponse,
    RejectWorkflowRequest,
    WorkflowCreate,
    WorkflowListResponse,
    WorkflowResponse,
)
from app.security.audit import record_audit_event
from app.security.auth import get_current_user_optional, verify_workspace_access
from app.security.guardrails import get_or_create_workspace_policy, rate_limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])


def _get_runner() -> WorkflowRunner:
    return WorkflowRunner(api_key=settings.OPENAI_API_KEY, model=settings.OPENAI_MODEL)


def _dispatch_workflow(
    background_tasks: BackgroundTasks,
    workflow_id: str,
    workspace_id: str,
    action: str,
) -> None:
    """Dispatch to the Redis worker in production or FastAPI locally in development."""
    try:
        task_broker.enqueue_workflow(workflow_id, workspace_id, action=action)
    except QueueUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not task_broker.uses_external_worker:
        runner = _get_runner()
        background_tasks.add_task(getattr(runner, action), workflow_id)


@router.get(
    "/agents/config",
    summary="List all available agent configurations",
)
def list_agent_configs() -> dict:
    """Return the configuration for all available specialized agents."""
    return {
        "agents": [
            {
                "role":         cfg["role"],
                "display_name": cfg["display_name"],
                "emoji":        cfg.get("emoji", "🤖"),
                "track":        cfg.get("track", "general"),
                "description":  cfg["description"],
                "tools":        cfg.get("tools", []),
            }
            for cfg in AGENT_CONFIGS.values()
        ]
    }


@router.post(
    "",
    response_model=WorkflowResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and start a multi-agent workflow",
)
async def create_workflow(
    payload: WorkflowCreate,
    request: Request,
    background_tasks: BackgroundTasks,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
) -> WorkflowModel:
    """
    Create a new workspace-scoped workflow, enforce rate limiting, enqueue onto
    the worker broker, and start background orchestration.
    """
    policy = get_or_create_workspace_policy(db, workspace_id)
    rate_limiter.check_and_record(workspace_id, policy.rate_limit_per_minute)

    logger.info("POST /api/v1/workflows — workspace=%s description=%r", workspace_id, payload.description[:80])

    wf = WorkflowModel(
        workspace_id=workspace_id,
        created_by=user.id if user else None,
        description=payload.description,
        status="pending",
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)

    record_audit_event(
        db,
        action="workflow.create",
        resource_type="workflow",
        resource_id=wf.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"description": payload.description[:120]},
        ip_address=request.client.host if request.client else None,
    )

    _dispatch_workflow(background_tasks, wf.id, workspace_id, "run")

    return wf


@router.post(
    "/{workflow_id}/approve",
    response_model=ApproveWorkflowResponse,
    summary="Approve the orchestrator plan and start agent execution",
)
def approve_workflow(
    workflow_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
) -> dict:
    """Human approval gate: transitions workflow from awaiting_approval -> approved and ensures execution starts."""
    wf = (
        db.query(WorkflowModel)
        .filter(WorkflowModel.id == workflow_id, WorkflowModel.workspace_id == workspace_id)
        .first()
    )
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")

    if wf.status in ("awaiting_approval", "approved"):
        custom_rows = (
            db.query(WorkflowCustomAgentModel)
            .filter(WorkflowCustomAgentModel.workflow_id == wf.id)
            .all()
        )
        now = datetime.now(timezone.utc)
        approver = user.email if user else "workspace-operator"
        for ca in custom_rows:
            ca.approval_status = "approved"
            ca.approved_by = approver
            ca.approved_at = now

        wf.status = "approved"
        db.commit()
        db.refresh(wf)
        record_audit_event(
            db,
            action="workflow.approve",
            resource_type="workflow",
            resource_id=wf.id,
            workspace_id=workspace_id,
            user_id=user.id if user else None,
            user_email=user.email if user else None,
            details={"approved_custom_agents": len(custom_rows)},
            ip_address=request.client.host if request.client else None,
        )

        # If no active background waiter is listening (e.g., server restarted or >300s elapsed),
        # dispatch execution immediately from checkpoint step 0!
        if task_broker.uses_external_worker or (
            not is_workflow_waiting_for_approval(wf.id)
            and not is_workflow_actively_running(wf.id)
        ):
            _dispatch_workflow(background_tasks, wf.id, workspace_id, "resume")

        return {"id": wf.id, "status": wf.status, "message": "Workflow approved. Agents are now executing."}

    if wf.status in ("rejected", "approval_expired"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot approve workflow in '{wf.status}' state.",
        )

    if wf.status in ("running", "completed", "failed"):
        return {"id": wf.id, "status": wf.status, "message": f"Workflow is already in '{wf.status}' state."}

    return {"id": wf.id, "status": wf.status, "message": f"Cannot approve workflow in '{wf.status}' state."}


@router.post(
    "/{workflow_id}/reject",
    response_model=ApproveWorkflowResponse,
    summary="Reject the proposed workflow plan and prevent agent execution",
)
def reject_workflow(
    workflow_id: str,
    request: Request,
    payload: Optional[RejectWorkflowRequest] = None,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
) -> dict:
    """Human rejection gate: halts workflow and blocks any proposed custom agents from running."""
    wf = (
        db.query(WorkflowModel)
        .filter(WorkflowModel.id == workflow_id, WorkflowModel.workspace_id == workspace_id)
        .first()
    )
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")

    if wf.status in ("running", "completed"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot reject workflow already in '{wf.status}' state.",
        )

    custom_rows = (
        db.query(WorkflowCustomAgentModel)
        .filter(WorkflowCustomAgentModel.workflow_id == wf.id)
        .all()
    )
    for ca in custom_rows:
        ca.approval_status = "rejected"

    pending_jobs = (
        db.query(AgentJobModel)
        .filter(AgentJobModel.workflow_id == wf.id, AgentJobModel.status == "pending")
        .all()
    )
    for pj in pending_jobs:
        pj.status = "skipped"

    wf.status = "rejected"
    db.commit()
    db.refresh(wf)

    record_audit_event(
        db,
        action="workflow.reject",
        resource_type="workflow",
        resource_id=wf.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"reason": payload.reason if payload else None, "rejected_custom_agents": len(custom_rows)},
        ip_address=request.client.host if request.client else None,
    )
    return {"id": wf.id, "status": wf.status, "message": "Workflow plan rejected. No agents were executed."}


@router.post(
    "/{workflow_id}/resume",
    response_model=ApproveWorkflowResponse,
    summary="Resume an interrupted or failed workflow from its last saved checkpoint",
)
def resume_workflow(
    workflow_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
) -> dict:
    """Durable execution resume: restarts execution from the latest saved step checkpoint."""
    wf = (
        db.query(WorkflowModel)
        .filter(WorkflowModel.id == workflow_id, WorkflowModel.workspace_id == workspace_id)
        .first()
    )
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")

    if wf.status in ("rejected", "approval_expired"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot resume workflow in '{wf.status}' state.",
        )

    unapproved_customs = (
        db.query(WorkflowCustomAgentModel)
        .filter(
            WorkflowCustomAgentModel.workflow_id == wf.id,
            WorkflowCustomAgentModel.approval_status != "approved",
        )
        .count()
    )
    if unapproved_customs > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot resume workflow while proposed custom agents await approval.",
        )

    if wf.status == "completed":
        return {"id": wf.id, "status": wf.status, "message": "Workflow is already completed."}

    wf.status = "running"
    db.commit()
    record_audit_event(
        db,
        action="workflow.resume",
        resource_type="workflow",
        resource_id=wf.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        ip_address=request.client.host if request.client else None,
    )

    _dispatch_workflow(background_tasks, wf.id, workspace_id, "resume")
    return {"id": wf.id, "status": "running", "message": "Resuming workflow from latest checkpoint."}


@router.get("/{workflow_id}/checkpoints")
def list_workflow_checkpoints(
    workflow_id: str,
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Return durable execution checkpoints for a workflow."""
    wf = (
        db.query(WorkflowModel)
        .filter(WorkflowModel.id == workflow_id, WorkflowModel.workspace_id == workspace_id)
        .first()
    )
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")

    cps = (
        db.query(WorkflowCheckpointModel)
        .filter(WorkflowCheckpointModel.workflow_id == workflow_id)
        .order_by(WorkflowCheckpointModel.last_completed_step.asc())
        .all()
    )
    return {
        "workflow_id": workflow_id,
        "checkpoints": [
            {
                "id": cp.id,
                "last_completed_step": cp.last_completed_step,
                "state_status": cp.state_status,
                "created_at": cp.created_at,
            }
            for cp in cps
        ],
    }


@router.get("/{workflow_id}/collaboration")
def get_workflow_collaboration_graph(
    workflow_id: str,
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """
    Return live agent collaboration graph (nodes, dependency edges, and
    communication events) for WorkflowTree visualization (PRD #13).
    """
    import json as _json

    wf = (
        db.query(WorkflowModel)
        .filter(WorkflowModel.id == workflow_id, WorkflowModel.workspace_id == workspace_id)
        .first()
    )
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")

    jobs = sorted(wf.jobs, key=lambda j: j.step_order)
    traces = (
        db.query(AgentTraceModel)
        .filter(AgentTraceModel.workflow_id == workflow_id)
        .order_by(AgentTraceModel.created_at.asc())
        .all()
    )

    # Trace lookup by job_id
    job_metrics: dict[str, dict] = {}
    for tr in traces:
        if tr.agent_job_id and tr.event_type == "complete":
            job_metrics[tr.agent_job_id] = {
                "tokens": (tr.prompt_tokens or 0) + (tr.completion_tokens or 0),
                "latency_ms": tr.latency_ms or 0,
                "model": tr.model_used or "",
            }

    nodes = [
        {
            "id": "orchestrator",
            "label": "Orchestrator Agent",
            "role": "orchestrator",
            "emoji": "🧠",
            "status": "completed" if wf.orchestrator_plan else ("running" if wf.status == "orchestrating" else "pending"),
            "step_order": 0,
            "task": "Decompose goal & coordinate specialist execution",
            "tokens": 0,
            "latency_ms": 0,
        }
    ]
    edges = []

    prev_id = "orchestrator"
    for job in jobs:
        cfg = AGENT_CONFIGS.get(job.agent_role, {})
        m = job_metrics.get(job.id, {})
        is_custom = bool(getattr(job, "is_custom_agent", False)) or (job.agent_role not in AGENT_CONFIGS)
        nodes.append({
            "id": job.id,
            "label": job.display_name,
            "role": job.agent_role,
            "emoji": "✨" if is_custom else cfg.get("emoji", "🤖"),
            "status": job.status,
            "step_order": job.step_order,
            "task": (job.input_text or "")[:120],
            "tokens": m.get("tokens", 0),
            "latency_ms": m.get("latency_ms", 0),
            "is_custom": is_custom,
        })
        if prev_id == "orchestrator":
            edges.append({
                "source": "orchestrator",
                "target": job.id,
                "label": "assigns task",
                "active": job.status in ("running", "completed"),
            })
        else:
            edges.append({
                "source": prev_id,
                "target": job.id,
                "label": "context handoff" if job.uses_previous_output else "sequence",
                "active": job.status in ("running", "completed"),
            })
        prev_id = job.id

    if jobs:
        nodes.append({
            "id": "deliverables",
            "label": "Deliverables Center",
            "role": "deliverables",
            "emoji": "📦",
            "status": "completed" if wf.status == "completed" else "pending",
            "step_order": len(jobs) + 1,
            "task": "Package final PDF, ZIP, PPTX, MD & JSON artifacts",
            "tokens": 0,
            "latency_ms": 0,
        })
        edges.append({
            "source": prev_id,
            "target": "deliverables",
            "label": "packages output",
            "active": wf.status == "completed",
        })

    comm_events = []
    for tr in traces:
        comm_events.append({
            "id": tr.id,
            "agent_role": tr.agent_role,
            "event_type": tr.event_type,
            "model_used": tr.model_used,
            "latency_ms": tr.latency_ms,
            "details": _json.loads(tr.event_data) if tr.event_data else {},
            "timestamp": tr.created_at,
        })

    return {
        "workflow_id": workflow_id,
        "workflow_status": wf.status,
        "nodes": nodes,
        "edges": edges,
        "communication_events": comm_events,
    }


@router.get(
    "/{workflow_id}",
    response_model=WorkflowResponse,
    summary="Get a workflow and all its agent jobs",
)
def get_workflow(
    workflow_id: str,
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
) -> WorkflowModel:
    """Return the workflow along with real-time status of all agent jobs."""
    wf = (
        db.query(WorkflowModel)
        .filter(WorkflowModel.id == workflow_id, WorkflowModel.workspace_id == workspace_id)
        .first()
    )
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")
    return wf


@router.get(
    "",
    response_model=WorkflowListResponse,
    summary="List all workflows (paginated, newest first)",
)
def list_workflows(
    skip:  int = Query(0,  ge=0,  description="Pagination offset"),
    limit: int = Query(20, ge=1, le=100, description="Max results"),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
) -> dict:
    """Return paginated list of workflows in the active workspace."""
    q = db.query(WorkflowModel).filter(WorkflowModel.workspace_id == workspace_id)
    total = q.count()
    workflows = (
        q.order_by(WorkflowModel.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {"workflows": workflows, "total": total}
