"""
Task API router — CRUD endpoints for AI tasks (Phase 4: Tenant & RBAC scoped).

Endpoints:
    POST   /api/v1/tasks           Create and execute a new task.
    GET    /api/v1/tasks            List tasks (paginated, newest first).
    GET    /api/v1/tasks/{task_id}  Retrieve a single task by ID.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.agents.task_agent import TaskAgent
from app.config import settings
from app.database import get_db
from app.llm.errors import AllProvidersExhaustedError, classify_llm_error, sanitize_secret_strings
from app.models import TaskModel, UserModel
from app.schemas import TaskCreate, TaskListResponse, TaskResponse
from app.security.audit import record_audit_event
from app.security.auth import get_current_user_optional, verify_workspace_access
from app.security.guardrails import get_or_create_workspace_policy, rate_limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])


def _get_agent() -> TaskAgent:
    """Build a TaskAgent from application settings."""
    return TaskAgent(api_key=settings.OPENAI_API_KEY, model=settings.OPENAI_MODEL)


@router.post(
    "",
    response_model=TaskResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new task",
)
async def create_task(
    payload: TaskCreate,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
) -> TaskModel:
    """
    Create a new AI task, execute it via the TaskAgent, and persist the result.
    Scoped to the caller's workspace and subject to workspace rate limits.
    """
    policy = get_or_create_workspace_policy(db, workspace_id)
    rate_limiter.check_and_record(workspace_id, policy.rate_limit_per_minute)

    logger.info("POST /api/v1/tasks — workspace=%s description=%r", workspace_id, payload.description[:80])

    task = TaskModel(
        workspace_id=workspace_id,
        created_by=user.id if user else None,
        description=payload.description,
        status="pending",
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    task.status = "processing"
    db.commit()

    agent = TaskAgent(
        api_key=settings.OPENAI_API_KEY,
        model=settings.OPENAI_MODEL,
        db=db,
        workspace_id=workspace_id,
    )
    try:
        result = await agent.execute(payload.description, task_id=task.id, db=db, workspace_id=workspace_id)
        task.status = "completed"
        task.result = result
        logger.info("Task %s completed successfully", task.id)
    except AllProvidersExhaustedError as exc:
        task.status = "failed"
        task.error = exc.user_friendly_message
        task.failover_status = "all_unavailable"
        task.failover_message = exc.user_friendly_message
        logger.error("Task %s failed (all providers exhausted): %s", task.id, exc.user_friendly_message)
    except Exception as exc:
        classified = classify_llm_error(exc)
        task.status = "failed"
        task.error = classified.user_friendly_message
        logger.error("Task %s failed (%s): %s", task.id, classified.category.value, sanitize_secret_strings(str(exc)))

    db.commit()
    db.refresh(task)

    record_audit_event(
        db,
        action="task.create",
        resource_type="task",
        resource_id=task.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"status": task.status},
        ip_address=request.client.host if request.client else None,
    )
    return task


@router.get(
    "/{task_id}",
    response_model=TaskResponse,
    summary="Get a task by ID",
)
def get_task(
    task_id: str,
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
) -> TaskModel:
    """Retrieve a single task by its UUID within the active workspace."""
    task = (
        db.query(TaskModel)
        .filter(TaskModel.id == task_id, TaskModel.workspace_id == workspace_id)
        .first()
    )
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} not found",
        )
    return task


@router.get(
    "",
    response_model=TaskListResponse,
    summary="List all tasks",
)
def list_tasks(
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(20, ge=1, le=100, description="Max records to return"),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
) -> dict:
    """Return a paginated list of tasks for the active workspace (newest first)."""
    q = db.query(TaskModel).filter(TaskModel.workspace_id == workspace_id)
    total = q.count()
    tasks = q.order_by(TaskModel.created_at.desc()).offset(skip).limit(limit).all()
    return {"tasks": tasks, "total": total}
