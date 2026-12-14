"""
Governance, Model Versioning, Encrypted Secrets, Audit Trails & Marketplace — Phase 4.

Endpoints:
  GET  /api/v1/governance/policy             — Get workspace governance policy
  PUT  /api/v1/governance/policy             — Update governance policy (admin)
  GET  /api/v1/governance/models             — List per-agent model configs
  PUT  /api/v1/governance/models/{role}      — Set model & provider for an agent role
  GET  /api/v1/governance/secrets            — List encrypted workspace secret keys (masked)
  POST /api/v1/governance/secrets            — Store encrypted secret at rest
  GET  /api/v1/governance/audit              — Query immutable audit logs
  GET  /api/v1/governance/audit/verify       — Verify SHA-256 audit hash-chain integrity
  GET  /api/v1/governance/marketplace        — Browse Agent Marketplace templates
"""

import json
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.agents.agent_configs import AGENT_CONFIGS
from app.config import settings
from app.database import get_db
from app.models import AgentModelConfigModel, AuditLogModel, EncryptedSecretModel, UserModel
from app.schemas import (
    AgentModelConfigResponse,
    AgentModelConfigUpsert,
    AuditLogResponse,
    GovernancePolicyResponse,
    GovernancePolicyUpdate,
    SecretCreateRequest,
    SecretMetadataResponse,
)
from app.security.audit import record_audit_event, verify_audit_chain
from app.security.auth import get_current_user_optional, verify_workspace_access
from app.security.encryption import encrypt_value
from app.security.guardrails import enforce_approved_model, get_or_create_workspace_policy

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/governance", tags=["governance"])


@router.get("/policy", response_model=GovernancePolicyResponse)
def get_governance_policy(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Return active governance policy for the current workspace."""
    policy = get_or_create_workspace_policy(db, workspace_id)
    return GovernancePolicyResponse(
        workspace_id=policy.workspace_id,
        approved_models=json.loads(policy.approved_models_json),
        rate_limit_per_minute=policy.rate_limit_per_minute,
        max_tokens_per_workflow=policy.max_tokens_per_workflow,
        require_human_approval=bool(policy.require_human_approval),
        enable_output_guardrails=bool(policy.enable_output_guardrails),
        redact_pii_in_traces=bool(policy.redact_pii_in_traces),
    )


@router.put("/policy", response_model=GovernancePolicyResponse)
def update_governance_policy(
    payload: GovernancePolicyUpdate,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("admin")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Update workspace governance policies (approved models, rate limit, guardrails)."""
    policy = get_or_create_workspace_policy(db, workspace_id)

    if payload.approved_models is not None:
        policy.approved_models_json = json.dumps(payload.approved_models)
    if payload.rate_limit_per_minute is not None:
        policy.rate_limit_per_minute = max(1, payload.rate_limit_per_minute)
    if payload.max_tokens_per_workflow is not None:
        policy.max_tokens_per_workflow = max(1000, payload.max_tokens_per_workflow)
    if payload.require_human_approval is not None:
        policy.require_human_approval = payload.require_human_approval
    if payload.enable_output_guardrails is not None:
        policy.enable_output_guardrails = payload.enable_output_guardrails
    if payload.redact_pii_in_traces is not None:
        policy.redact_pii_in_traces = payload.redact_pii_in_traces

    db.commit()
    db.refresh(policy)

    record_audit_event(
        db,
        action="governance.policy_update",
        resource_type="governance_policy",
        resource_id=policy.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details=payload.model_dump(exclude_none=True),
        ip_address=request.client.host if request.client else None,
    )

    return GovernancePolicyResponse(
        workspace_id=policy.workspace_id,
        approved_models=json.loads(policy.approved_models_json),
        rate_limit_per_minute=policy.rate_limit_per_minute,
        max_tokens_per_workflow=policy.max_tokens_per_workflow,
        require_human_approval=bool(policy.require_human_approval),
        enable_output_guardrails=bool(policy.enable_output_guardrails),
        redact_pii_in_traces=bool(policy.redact_pii_in_traces),
    )


@router.get("/models", response_model=List[AgentModelConfigResponse])
def list_agent_models(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """List per-agent LLM model & provider overrides for this workspace."""
    return (
        db.query(AgentModelConfigModel)
        .filter(AgentModelConfigModel.workspace_id == workspace_id)
        .order_by(AgentModelConfigModel.agent_role.asc())
        .all()
    )


@router.put("/models/{agent_role}", response_model=AgentModelConfigResponse)
def set_agent_model(
    agent_role: str,
    payload: AgentModelConfigUpsert,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("admin")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """
    Configure LLM provider, model, version & temperature for a specific agent role.
    Enforces workspace approved-model governance policy.
    """
    if agent_role not in AGENT_CONFIGS:
        raise HTTPException(status_code=404, detail=f"Unknown agent role '{agent_role}'.")

    enforce_approved_model(db, workspace_id, payload.model_name)

    cfg = (
        db.query(AgentModelConfigModel)
        .filter(
            AgentModelConfigModel.workspace_id == workspace_id,
            AgentModelConfigModel.agent_role == agent_role,
        )
        .first()
    )
    if cfg:
        cfg.provider = payload.provider
        cfg.model_name = payload.model_name
        cfg.model_version = payload.model_version
        cfg.temperature = payload.temperature
        cfg.updated_by = user.id if user else None
    else:
        cfg = AgentModelConfigModel(
            workspace_id=workspace_id,
            agent_role=agent_role,
            provider=payload.provider,
            model_name=payload.model_name,
            model_version=payload.model_version,
            temperature=payload.temperature,
            updated_by=user.id if user else None,
        )
        db.add(cfg)

    db.commit()
    db.refresh(cfg)

    record_audit_event(
        db,
        action="governance.model_version_update",
        resource_type="agent_model_config",
        resource_id=cfg.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"agent_role": agent_role, "model": payload.model_name, "version": payload.model_version},
        ip_address=request.client.host if request.client else None,
    )
    return cfg


@router.get("/secrets", response_model=List[SecretMetadataResponse])
def list_secrets(
    workspace_id: str = Depends(verify_workspace_access("admin")),
    db: Session = Depends(get_db),
):
    """List workspace secret keys with masked previews (never returns plaintext)."""
    rows = (
        db.query(EncryptedSecretModel)
        .filter(EncryptedSecretModel.workspace_id == workspace_id)
        .order_by(EncryptedSecretModel.created_at.desc())
        .all()
    )
    return [
        SecretMetadataResponse(
            id=r.id,
            workspace_id=r.workspace_id,
            key_name=r.key_name,
            masked_preview="•••••••• (encrypted-at-rest)",
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/secrets", response_model=SecretMetadataResponse, status_code=status.HTTP_201_CREATED)
def store_secret(
    payload: SecretCreateRequest,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("admin")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Encrypt and store a workspace integration credential at rest."""
    encrypted = encrypt_value(payload.value)
    secret = EncryptedSecretModel(
        workspace_id=workspace_id,
        key_name=payload.key_name.strip().upper(),
        encrypted_value=encrypted,
        created_by=user.id if user else None,
    )
    db.add(secret)
    db.commit()
    db.refresh(secret)

    record_audit_event(
        db,
        action="secret.store",
        resource_type="encrypted_secret",
        resource_id=secret.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"key_name": secret.key_name},
        ip_address=request.client.host if request.client else None,
    )

    return SecretMetadataResponse(
        id=secret.id,
        workspace_id=secret.workspace_id,
        key_name=secret.key_name,
        masked_preview="•••••••• (encrypted-at-rest)",
        created_at=secret.created_at,
    )


@router.get("/audit", response_model=List[AuditLogResponse])
def list_audit_logs(
    limit: int = Query(50, ge=1, le=200),
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Query immutable audit log records for this workspace."""
    return (
        db.query(AuditLogModel)
        .filter(AuditLogModel.workspace_id == workspace_id)
        .order_by(AuditLogModel.created_at.desc())
        .limit(limit)
        .all()
    )


@router.get("/audit/verify")
def verify_audit_integrity(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Verify SHA-256 hash chain across all audit log entries."""
    return verify_audit_chain(db)


@router.get("/marketplace")
def get_marketplace_templates():
    """
    Agent Marketplace catalog — showcases built-in and extensible agent templates
    with track metadata, tools, and starter prompts.
    """
    templates = []
    for role, cfg in AGENT_CONFIGS.items():
        templates.append({
            "id": f"tpl-{role}",
            "role": role,
            "name": cfg["display_name"],
            "emoji": cfg.get("emoji", "🤖"),
            "track": cfg.get("track", "general"),
            "description": cfg["description"],
            "tools": cfg.get("tools", []),
            "rag_enabled": cfg.get("rag_enabled", False),
            "default_model": settings.OPENAI_MODEL,
            "verified": True,
        })
    return {"templates": templates, "total": len(templates)}
