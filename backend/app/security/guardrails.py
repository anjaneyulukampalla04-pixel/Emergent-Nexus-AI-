"""
AI Governance Guardrails, PII/Secret Redaction & Rate Limiting — Phase 4.

Provides:
- Content guardrails checking agent outputs for dangerous commands or leaked secrets
- PII & API-key redaction for traces and audit logs
- Governance policy enforcement (approved LLM models, per-workspace rate limiting)
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, List, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.models import GovernancePolicyModel

logger = logging.getLogger(__name__)

# Patterns indicating potential secret leakage or unsafe destructive commands
_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),                    # OpenAI-style key
    re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),                # Anthropic key
    re.compile(r"AIza[0-9A-Za-z\-_]{35}"),                   # Google API key
    re.compile(r"ghp_[A-Za-z0-9]{36}"),                      # GitHub PAT
    re.compile(r"AKIA[0-9A-Z]{16}"),                         # AWS access key
]

_PII_PATTERNS = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED-SSN]"),
    (re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[REDACTED-CARD]"),
]

_UNSAFE_OUTPUT_PATTERNS = [
    re.compile(r"rm\s+-rf\s+/(\*|\s|`|\x22|'|$)"),
    re.compile(r":\(\)\s*\{\s*:\|\:&\s*\}\s*;:"),            # Fork bomb
    re.compile(r"DROP\s+DATABASE\s+", re.IGNORECASE),
]


def redact_sensitive_text(text: str, redact_pii: bool = True) -> str:
    """Redact API keys and optionally SSN/card-like PII sequences from logs/traces."""
    if not text:
        return text
    out = text
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED-SECRET]", out)
    if redact_pii:
        for pat, replacement in _PII_PATTERNS:
            out = pat.sub(replacement, out)
    return out


def validate_agent_output_guardrails(output_text: str) -> Tuple[bool, List[str]]:
    """
    Validate agent output against safety and quality guardrails.

    Returns:
        (passed: bool, warnings_or_reasons: List[str])
    """
    if not output_text or not output_text.strip():
        return False, ["Agent produced an empty output."]

    issues: List[str] = []
    for pat in _SECRET_PATTERNS:
        if pat.search(output_text):
            issues.append("Potential API key or secret detected in output.")
            break

    for pat in _UNSAFE_OUTPUT_PATTERNS:
        if pat.search(output_text):
            issues.append("Potentially destructive shell/SQL command detected in output.")
            break

    return len(issues) == 0, issues


def get_or_create_workspace_policy(db: Session, workspace_id: str) -> GovernancePolicyModel:
    """Return governance policy for *workspace_id*, creating defaults if absent."""
    policy = (
        db.query(GovernancePolicyModel)
        .filter(GovernancePolicyModel.workspace_id == workspace_id)
        .first()
    )
    if not policy:
        policy = GovernancePolicyModel(
            workspace_id=workspace_id,
            approved_models_json=json.dumps(settings.APPROVED_MODELS),
            rate_limit_per_minute=settings.DEFAULT_RATE_LIMIT_PER_MINUTE,
            max_tokens_per_workflow=50000,
            require_human_approval=True,
            enable_output_guardrails=True,
            redact_pii_in_traces=True,
        )
        db.add(policy)
        db.commit()
        db.refresh(policy)
    return policy


def enforce_approved_model(db: Session, workspace_id: str, model_name: str) -> None:
    """Ensure *model_name* is permitted by the workspace's governance policy."""
    policy = get_or_create_workspace_policy(db, workspace_id)
    try:
        approved = json.loads(policy.approved_models_json)
    except Exception:
        approved = settings.APPROVED_MODELS

    if approved and model_name not in approved:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Governance Policy violation: model '{model_name}' is not in "
                f"workspace '{workspace_id}' approved models: {approved}"
            ),
        )


# ---------------------------------------------------------------------------
# Thread-safe sliding-window rate limiter per workspace
# ---------------------------------------------------------------------------
class WorkspaceRateLimiter:
    """In-memory sliding-window (60s) rate limiter keyed by workspace_id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def check_and_record(self, workspace_id: str, limit_per_minute: int) -> None:
        """Raise HTTP 429 if workspace exceeded its configured requests/minute quota."""
        if limit_per_minute <= 0:
            return
        now = time.time()
        cutoff = now - 60.0
        with self._lock:
            q = self._hits[workspace_id]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= limit_per_minute:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded for workspace '{workspace_id}' ({limit_per_minute}/min).",
                )
            q.append(now)

    def reset(self, workspace_id: Optional[str] = None) -> None:
        with self._lock:
            if workspace_id:
                self._hits.pop(workspace_id, None)
            else:
                self._hits.clear()


rate_limiter = WorkspaceRateLimiter()
