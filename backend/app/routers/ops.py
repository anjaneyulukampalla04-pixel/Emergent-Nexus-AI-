"""
Enterprise Ops, Cost Analytics, Queue Telemetry & Notifications Router — Phase 4.

Endpoints:
  GET  /api/v1/ops/notifications           — List workspace notifications
  POST /api/v1/ops/notifications/{id}/read — Mark notification as read
  POST /api/v1/ops/notifications/read-all  — Mark all workspace notifications read
  GET  /api/v1/ops/cost-analytics          — Token spend & estimated USD cost by model/role
  GET  /api/v1/ops/queue                   — Worker broker queue depth & concurrency stats
"""

import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AgentTraceModel, NotificationModel
from app.orchestration.task_queue import task_broker
from app.schemas import NotificationResponse
from app.security.auth import verify_workspace_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/ops", tags=["ops"])


@router.get("/notifications", response_model=List[NotificationResponse])
def list_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(30, ge=1, le=100),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Return workspace notifications ordered newest first."""
    q = db.query(NotificationModel).filter(NotificationModel.workspace_id == workspace_id)
    if unread_only:
        q = q.filter(NotificationModel.is_read.is_(False))
    return q.order_by(NotificationModel.created_at.desc()).limit(limit).all()


@router.post("/notifications/{notification_id}/read", response_model=NotificationResponse)
def mark_notification_read(
    notification_id: str,
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Mark a single notification as read."""
    notif = (
        db.query(NotificationModel)
        .filter(
            NotificationModel.id == notification_id,
            NotificationModel.workspace_id == workspace_id,
        )
        .first()
    )
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found.")
    notif.is_read = True
    db.commit()
    db.refresh(notif)
    return notif


@router.post("/notifications/read-all")
def mark_all_notifications_read(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Mark all notifications in the workspace as read."""
    updated = (
        db.query(NotificationModel)
        .filter(
            NotificationModel.workspace_id == workspace_id,
            NotificationModel.is_read.is_(False),
        )
        .update({"is_read": True})
    )
    db.commit()
    return {"marked_read": updated}


@router.get("/cost-analytics")
def get_cost_analytics(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Return token usage & estimated USD cost grouped by model and agent role."""
    totals = (
        db.query(
            func.coalesce(func.sum(AgentTraceModel.prompt_tokens), 0),
            func.coalesce(func.sum(AgentTraceModel.completion_tokens), 0),
            func.coalesce(func.sum(AgentTraceModel.estimated_cost_usd), 0.0),
        )
        .filter(AgentTraceModel.workspace_id == workspace_id)
        .first()
    )
    prompt_t, comp_t, cost_usd = totals or (0, 0, 0.0)

    by_model_rows = (
        db.query(
            AgentTraceModel.model_used,
            func.coalesce(func.sum(AgentTraceModel.prompt_tokens), 0),
            func.coalesce(func.sum(AgentTraceModel.completion_tokens), 0),
            func.coalesce(func.sum(AgentTraceModel.estimated_cost_usd), 0.0),
        )
        .filter(
            AgentTraceModel.workspace_id == workspace_id,
            AgentTraceModel.model_used.isnot(None),
        )
        .group_by(AgentTraceModel.model_used)
        .all()
    )

    by_role_rows = (
        db.query(
            AgentTraceModel.agent_role,
            func.count(AgentTraceModel.id),
            func.coalesce(func.sum(AgentTraceModel.estimated_cost_usd), 0.0),
            func.coalesce(func.avg(AgentTraceModel.latency_ms), 0.0),
        )
        .filter(
            AgentTraceModel.workspace_id == workspace_id,
            AgentTraceModel.event_type == "complete",
        )
        .group_by(AgentTraceModel.agent_role)
        .all()
    )

    return {
        "workspace_id": workspace_id,
        "total_prompt_tokens": int(prompt_t),
        "total_completion_tokens": int(comp_t),
        "total_tokens": int(prompt_t + comp_t),
        "total_estimated_cost_usd": round(float(cost_usd), 6),
        "by_model": [
            {
                "model": m,
                "prompt_tokens": int(pt),
                "completion_tokens": int(ct),
                "estimated_cost_usd": round(float(c), 6),
            }
            for m, pt, ct, c in by_model_rows
        ],
        "by_agent_role": [
            {
                "agent_role": role,
                "completed_runs": int(cnt),
                "estimated_cost_usd": round(float(c), 6),
                "avg_latency_ms": round(float(lat), 1),
            }
            for role, cnt, c, lat in by_role_rows
        ],
    }


@router.get("/queue")
def get_queue_telemetry(
    workspace_id: str = Depends(verify_workspace_access("reader")),
):
    """Return broker status, worker concurrency, and queue depth."""
    return task_broker.get_stats()
