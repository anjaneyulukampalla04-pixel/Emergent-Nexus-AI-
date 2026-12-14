"""
LLM Provider Management, Connectivity Testing, Health & Failover Analytics API Router.

Endpoints:
    GET    /api/llm/providers
    POST   /api/llm/providers
    PUT    /api/llm/providers/{provider_id}
    DELETE /api/llm/providers/{provider_id}
    POST   /api/llm/providers/{provider_id}/test
    GET    /api/llm/providers/health
    GET    /api/llm/failover/history
    GET    /api/llm/usage
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy.orm import Session

from app.database import get_db
from app.llm.adapters import ProviderCandidate, get_adapter
from app.llm.errors import classify_llm_error, mask_api_key, sanitize_secret_strings
from app.llm.manager import ensure_env_providers_seeded, llm_manager, provider_order_key
from app.models import LLMFailoverEventModel, LLMProviderConfigModel, UserModel
from app.security.audit import record_audit_event
from app.security.auth import get_current_user_optional, verify_workspace_access
from app.security.encryption import decrypt_value, encrypt_value

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/llm", tags=["llm-providers"])

VALID_PROVIDERS = {"openai", "gemini", "anthropic", "openai_compatible"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LLMProviderCreate(BaseModel):
    config_name: str
    provider: str
    model_name: str
    api_key: str
    priority: int = 1
    base_url: Optional[str] = None
    is_enabled: bool = True
    supports_tools: bool = True
    supports_structured_output: bool = True
    max_context_tokens: int = 128000

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, v: str) -> str:
        norm = v.strip().lower()
        if norm not in VALID_PROVIDERS:
            raise ValueError(f"Unsupported provider {v!r}. Valid options: {sorted(VALID_PROVIDERS)}")
        return norm

    @field_validator("config_name")
    @classmethod
    def validate_config_name(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Field must not be empty.")
        name = v.strip()
        if name.endswith("(Env)"):
            raise ValueError("The '(Env)' suffix is reserved for backend environment providers.")
        return name

    @field_validator("model_name", "api_key")
    @classmethod
    def validate_non_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Field must not be empty.")
        return v.strip()

    @field_validator("priority")
    @classmethod
    def validate_priority(cls, v: int) -> int:
        if v < 1 or v > 100:
            raise ValueError("Priority must be between 1 and 100.")
        return v


class LLMProviderUpdate(BaseModel):
    config_name: Optional[str] = None
    model_name: Optional[str] = None
    api_key: Optional[str] = None
    priority: Optional[int] = None
    base_url: Optional[str] = None
    is_enabled: Optional[bool] = None
    supports_tools: Optional[bool] = None
    supports_structured_output: Optional[bool] = None
    max_context_tokens: Optional[int] = None

    @field_validator("config_name")
    @classmethod
    def validate_config_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        name = v.strip()
        if not name:
            raise ValueError("Field must not be empty.")
        if name.endswith("(Env)"):
            raise ValueError("The '(Env)' suffix is reserved for backend environment providers.")
        return name


class LLMProviderResponse(BaseModel):
    id: str
    workspace_id: str
    config_name: str
    provider: str
    model_name: str
    base_url: Optional[str] = None
    masked_key: str
    source: str = "workspace"
    priority: int
    is_enabled: bool
    supports_tools: bool
    supports_structured_output: bool
    max_context_tokens: int
    health_status: str
    consecutive_failures: int
    cooldown_until: Optional[datetime] = None
    success_count: int
    failure_count: int
    failover_count: int
    last_success_at: Optional[datetime] = None
    last_failure_at: Optional[datetime] = None
    last_error_category: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


def _to_response(row: LLMProviderConfigModel) -> LLMProviderResponse:
    return LLMProviderResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        config_name=row.config_name,
        provider=row.provider,
        model_name=row.model_name,
        base_url=row.base_url,
        masked_key=row.key_fingerprint,
        source="environment" if (row.config_name or "").endswith("(Env)") else "workspace",
        priority=row.priority,
        is_enabled=row.is_enabled,
        supports_tools=row.supports_tools,
        supports_structured_output=row.supports_structured_output,
        max_context_tokens=row.max_context_tokens,
        health_status=row.health_status,
        consecutive_failures=row.consecutive_failures,
        cooldown_until=row.cooldown_until,
        success_count=row.success_count,
        failure_count=row.failure_count,
        failover_count=row.failover_count,
        last_success_at=row.last_success_at,
        last_failure_at=row.last_failure_at,
        last_error_category=row.last_error_category,
        created_at=row.created_at,
    )


@router.get("/providers", response_model=List[LLMProviderResponse])
def list_llm_providers(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """List workspace LLM provider configurations with API keys strictly masked."""
    ensure_env_providers_seeded(db, workspace_id=workspace_id)
    rows = (
        db.query(LLMProviderConfigModel)
        .filter(LLMProviderConfigModel.workspace_id == workspace_id)
        .all()
    )
    rows.sort(key=provider_order_key)
    return [_to_response(r) for r in rows]


@router.post("/providers", response_model=LLMProviderResponse, status_code=status.HTTP_201_CREATED)
def create_llm_provider(
    payload: LLMProviderCreate,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("admin")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Encrypt and register a new LLM provider/API key configuration."""
    row = LLMProviderConfigModel(
        workspace_id=workspace_id,
        config_name=payload.config_name,
        provider=payload.provider,
        model_name=payload.model_name,
        base_url=payload.base_url,
        encrypted_api_key=encrypt_value(payload.api_key),
        key_fingerprint=mask_api_key(payload.api_key),
        priority=payload.priority,
        is_enabled=payload.is_enabled,
        supports_tools=payload.supports_tools,
        supports_structured_output=payload.supports_structured_output,
        max_context_tokens=payload.max_context_tokens,
        health_status="unknown",
        created_by=user.id if user else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    record_audit_event(
        db,
        action="llm_provider.create",
        resource_type="llm_provider",
        resource_id=row.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"config_name": row.config_name, "provider": row.provider, "model": row.model_name, "priority": row.priority},
        ip_address=request.client.host if request.client else None,
    )
    return _to_response(row)


@router.put("/providers/{provider_id}", response_model=LLMProviderResponse)
def update_llm_provider(
    provider_id: str,
    payload: LLMProviderUpdate,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("admin")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Update priority, enabled status, model, or rotate the encrypted API key."""
    row = (
        db.query(LLMProviderConfigModel)
        .filter(LLMProviderConfigModel.id == provider_id, LLMProviderConfigModel.workspace_id == workspace_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="LLM provider configuration not found.")

    if payload.config_name is not None:
        row.config_name = payload.config_name.strip()
    if payload.model_name is not None:
        row.model_name = payload.model_name.strip()
    if payload.base_url is not None:
        row.base_url = payload.base_url.strip() or None
    if payload.priority is not None:
        if payload.priority < 1 or payload.priority > 100:
            raise HTTPException(status_code=422, detail="Priority must be between 1 and 100.")
        row.priority = payload.priority
    if payload.is_enabled is not None:
        row.is_enabled = payload.is_enabled
        if payload.is_enabled and row.health_status == "cooldown":
            row.health_status = "unknown"
            row.consecutive_failures = 0
            row.cooldown_until = None
            llm_manager.reset_circuit_state(row.id)
    if payload.supports_tools is not None:
        row.supports_tools = payload.supports_tools
    if payload.supports_structured_output is not None:
        row.supports_structured_output = payload.supports_structured_output
    if payload.max_context_tokens is not None:
        row.max_context_tokens = payload.max_context_tokens
    if payload.api_key is not None and payload.api_key.strip():
        clean_key = payload.api_key.strip()
        row.encrypted_api_key = encrypt_value(clean_key)
        row.key_fingerprint = mask_api_key(clean_key)
        row.consecutive_failures = 0
        row.cooldown_until = None
        row.health_status = "unknown"
        llm_manager.reset_circuit_state(row.id)

    db.commit()
    db.refresh(row)

    record_audit_event(
        db,
        action="llm_provider.update",
        resource_type="llm_provider",
        resource_id=row.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"config_name": row.config_name, "priority": row.priority, "is_enabled": row.is_enabled},
        ip_address=request.client.host if request.client else None,
    )
    return _to_response(row)


@router.delete("/providers/{provider_id}")
def delete_llm_provider(
    provider_id: str,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("admin")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Delete an LLM provider configuration cleanly and audit the action."""
    row = (
        db.query(LLMProviderConfigModel)
        .filter(LLMProviderConfigModel.id == provider_id, LLMProviderConfigModel.workspace_id == workspace_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="LLM provider configuration not found.")

    cfg_name = row.config_name
    db.delete(row)
    db.commit()
    llm_manager.reset_circuit_state(provider_id)

    record_audit_event(
        db,
        action="llm_provider.delete",
        resource_type="llm_provider",
        resource_id=provider_id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"config_name": cfg_name},
        ip_address=request.client.host if request.client else None,
    )
    return {"deleted": provider_id}


@router.post("/providers/{provider_id}/test")
async def test_llm_provider_connectivity(
    provider_id: str,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("admin")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Run a live non-destructive connectivity check against the selected provider."""
    row = (
        db.query(LLMProviderConfigModel)
        .filter(LLMProviderConfigModel.id == provider_id, LLMProviderConfigModel.workspace_id == workspace_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="LLM provider configuration not found.")

    try:
        raw_key = decrypt_value(row.encrypted_api_key)
    except Exception:
        raise HTTPException(status_code=500, detail="Stored credential could not be decrypted.")

    cand = ProviderCandidate(
        id=row.id,
        config_name=row.config_name,
        provider=row.provider,
        model_name=row.model_name,
        api_key=raw_key,
        priority=row.priority,
        base_url=row.base_url,
        supports_tools=row.supports_tools,
        supports_structured_output=row.supports_structured_output,
        max_context_tokens=row.max_context_tokens,
    )
    adapter = get_adapter(row.provider)

    try:
        res = await adapter.test_connectivity(cand)
        row.health_status = "healthy"
        row.consecutive_failures = 0
        row.cooldown_until = None
        row.last_error_category = None
        row.last_success_at = _utcnow()
        row.success_count = (row.success_count or 0) + 1
        db.commit()
        llm_manager.reset_circuit_state(row.id)
        record_audit_event(
            db,
            action="llm_provider.test",
            resource_type="llm_provider",
            resource_id=row.id,
            workspace_id=workspace_id,
            user_id=user.id if user else None,
            user_email=user.email if user else None,
            details={"ok": True, "latency_ms": res["latency_ms"]},
            ip_address=request.client.host if request.client else None,
        )
        return {
            "id": row.id,
            "ok": True,
            "health_status": "healthy",
            "latency_ms": res["latency_ms"],
            "message": f"Connected to {row.provider} ({row.model_name}) in {res['latency_ms']}ms.",
        }
    except Exception as exc:
        classified = classify_llm_error(exc)
        row.health_status = "unhealthy"
        row.failure_count = (row.failure_count or 0) + 1
        row.last_failure_at = _utcnow()
        row.last_error_category = classified.category.value
        db.commit()
        return {
            "id": row.id,
            "ok": False,
            "health_status": "unhealthy",
            "failure_category": classified.category.value,
            "message": sanitize_secret_strings(classified.user_friendly_message),
        }


@router.get("/providers/health")
def get_llm_providers_health(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Aggregated provider health summary for workspace dashboards."""
    rows = (
        db.query(LLMProviderConfigModel)
        .filter(LLMProviderConfigModel.workspace_id == workspace_id)
        .all()
    )
    rows.sort(key=provider_order_key)
    enabled = [r for r in rows if r.is_enabled]
    healthy_or_unknown = [r for r in enabled if r.health_status not in ("unhealthy", "cooldown")]
    cooldown_count = sum(1 for r in enabled if r.health_status == "cooldown")

    return {
        "workspace_id": workspace_id,
        "total_configured": len(rows),
        "enabled_count": len(enabled),
        "available_count": len(healthy_or_unknown),
        "cooldown_count": cooldown_count,
        "active_primary": _to_response(healthy_or_unknown[0]).model_dump() if healthy_or_unknown else None,
        "providers": [_to_response(r).model_dump() for r in rows],
    }


@router.get("/failover/history")
def get_failover_history(
    limit: int = Query(50, ge=1, le=200),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Return recent LLM failover and recovery events for this workspace."""
    events = (
        db.query(LLMFailoverEventModel)
        .filter(LLMFailoverEventModel.workspace_id == workspace_id)
        .order_by(LLMFailoverEventModel.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": e.id,
            "task_id": e.task_id,
            "workflow_id": e.workflow_id,
            "execution_id": e.execution_id,
            "agent_role": e.agent_role,
            "original_provider": e.original_provider,
            "original_model": e.original_model,
            "original_config_name": e.original_config_name,
            "fallback_provider": e.fallback_provider,
            "fallback_model": e.fallback_model,
            "fallback_config_name": e.fallback_config_name,
            "failure_category": e.failure_category,
            "http_status": e.http_status,
            "retry_attempt": e.retry_attempt,
            "recovery_outcome": e.recovery_outcome,
            "latency_ms": e.latency_ms,
            "prompt_tokens": e.prompt_tokens,
            "completion_tokens": e.completion_tokens,
            "estimated_cost_usd": e.estimated_cost_usd,
            "error_summary": sanitize_secret_strings(e.error_summary or ""),
            "created_at": e.created_at,
        }
        for e in events
    ]


@router.get("/usage")
def get_llm_usage_analytics(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Provider-level success/failure counts, failover counts, token usage, and cost."""
    providers = (
        db.query(LLMProviderConfigModel)
        .filter(LLMProviderConfigModel.workspace_id == workspace_id)
        .order_by(LLMProviderConfigModel.priority.asc())
        .all()
    )
    events = (
        db.query(LLMFailoverEventModel)
        .filter(LLMFailoverEventModel.workspace_id == workspace_id)
        .all()
    )

    total_success = sum(p.success_count or 0 for p in providers)
    total_failure = sum(p.failure_count or 0 for p in providers)
    total_failovers = sum(p.failover_count or 0 for p in providers)
    recovered_events = sum(1 for e in events if e.recovery_outcome in ("recovered", "retried_primary_recovered"))

    return {
        "workspace_id": workspace_id,
        "total_requests": total_success + total_failure,
        "total_success": total_success,
        "total_failure": total_failure,
        "total_failovers": total_failovers,
        "recovered_events": recovered_events,
        "recovery_rate_pct": round((recovered_events / len(events)) * 100, 1) if events else 100.0,
        "by_provider": [
            {
                "id": p.id,
                "config_name": p.config_name,
                "provider": p.provider,
                "model_name": p.model_name,
                "priority": p.priority,
                "health_status": p.health_status,
                "success_count": p.success_count or 0,
                "failure_count": p.failure_count or 0,
                "failover_count": p.failover_count or 0,
                "last_success_at": p.last_success_at,
                "last_failure_at": p.last_failure_at,
            }
            for p in providers
        ],
    }
