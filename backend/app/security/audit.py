"""
Immutable Append-Only Audit Trail — Phase 4.

Records security-sensitive user actions and agent governance events with a
tamper-evident SHA-256 hash chain linking each record to the previous one.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.models import AuditLogModel
from app.security.guardrails import redact_sensitive_text

logger = logging.getLogger(__name__)

GENESIS_HASH = "0" * 64


def _compute_record_hash(
    prev_hash: str,
    workspace_id: str,
    user_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    details: str,
) -> str:
    """Compute SHA-256 digest linking previous hash and immutable record fields."""
    payload = "|".join([
        prev_hash,
        workspace_id or "",
        user_id or "",
        action,
        resource_type,
        resource_id or "",
        details or "",
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def record_audit_event(
    db: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    workspace_id: str = "default",
    user_id: Optional[str] = None,
    user_email: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> AuditLogModel:
    """
    Append an immutable audit log entry linked to the chain tip via SHA-256.
    Automatically redacts sensitive credentials or PII from `details`.
    """
    last_entry = (
        db.query(AuditLogModel)
        .order_by(AuditLogModel.created_at.desc(), AuditLogModel.id.desc())
        .first()
    )
    prev_hash = last_entry.record_hash if last_entry else GENESIS_HASH

    raw_details = json.dumps(details or {}, ensure_ascii=False, default=str)
    safe_details = redact_sensitive_text(raw_details)

    record_hash = _compute_record_hash(
        prev_hash=prev_hash,
        workspace_id=workspace_id,
        user_id=user_id or "",
        action=action,
        resource_type=resource_type,
        resource_id=resource_id or "",
        details=safe_details,
    )

    entry = AuditLogModel(
        workspace_id=workspace_id,
        user_id=user_id,
        user_email=user_email,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=safe_details,
        ip_address=ip_address,
        prev_hash=prev_hash,
        record_hash=record_hash,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    logger.info("AUDIT [%s] %s/%s by user=%s", action, resource_type, resource_id, user_email or "system")
    return entry


def verify_audit_chain(db: Session, limit: int = 500) -> Dict[str, Any]:
    """
    Verify integrity of the audit log hash chain.
    Returns { valid: bool, checked_records: int, broken_at_id: Optional[str] }.
    """
    entries = (
        db.query(AuditLogModel)
        .order_by(AuditLogModel.created_at.asc(), AuditLogModel.id.asc())
        .limit(limit)
        .all()
    )
    expected_prev = GENESIS_HASH
    for idx, entry in enumerate(entries):
        if idx > 0 and entry.prev_hash != expected_prev:
            return {"valid": False, "checked_records": idx + 1, "broken_at_id": entry.id}
        recomputed = _compute_record_hash(
            prev_hash=entry.prev_hash,
            workspace_id=entry.workspace_id,
            user_id=entry.user_id or "",
            action=entry.action,
            resource_type=entry.resource_type,
            resource_id=entry.resource_id or "",
            details=entry.details or "",
        )
        if entry.record_hash != recomputed:
            return {"valid": False, "checked_records": idx + 1, "broken_at_id": entry.id}
        expected_prev = entry.record_hash

    return {"valid": True, "checked_records": len(entries), "broken_at_id": None}
