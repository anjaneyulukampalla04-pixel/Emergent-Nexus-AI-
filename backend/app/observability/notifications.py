"""
Notifications & Enterprise Webhook Alerting — Phase 4.

Persists in-app notifications (`NotificationModel`) when workflows complete,
fail, or await human approval, and dispatches optional Slack/Teams/PagerDuty
webhooks if `ALERT_WEBHOOK_URL` is configured.
"""

from __future__ import annotations

import logging
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models import NotificationModel

logger = logging.getLogger(__name__)


def create_notification(
    db: Session,
    *,
    title: str,
    message: str,
    severity: str = "info",
    workspace_id: str = "default",
    user_id: Optional[str] = None,
    workflow_id: Optional[str] = None,
) -> NotificationModel:
    """Store an in-app notification in the database and optionally trigger a webhook."""
    notif = NotificationModel(
        workspace_id=workspace_id,
        user_id=user_id,
        title=title,
        message=message,
        severity=severity,
        workflow_id=workflow_id,
        is_read=False,
    )
    db.add(notif)
    db.commit()
    db.refresh(notif)

    if settings.ALERT_WEBHOOK_URL and severity in ("warning", "error", "success"):
        _dispatch_webhook_best_effort(title, message, severity, workspace_id)

    return notif


def _dispatch_webhook_best_effort(
    title: str,
    message: str,
    severity: str,
    workspace_id: str,
) -> None:
    """Send an outgoing webhook alert (Slack/Teams compatible JSON) without blocking failure."""
    try:
        payload = {
            "text": f"[Aether Intelligence · {severity.upper()}] ({workspace_id}) {title}: {message}"
        }
        with httpx.Client(timeout=2.0) as client:
            client.post(settings.ALERT_WEBHOOK_URL, json=payload)
    except Exception as exc:
        logger.warning("Alert webhook delivery failed (non-fatal): %s", exc)
