"""Optional TLS-protected SMTP delivery for workspace onboarding messages."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger(__name__)


def send_workspace_email(recipient: str, subject: str, body: str) -> str:
    """Send a plain-text workspace email; return sent, not_configured, or failed."""
    if not settings.SMTP_HOST:
        return "not_configured"
    if not settings.SMTP_FROM_EMAIL:
        logger.warning("SMTP is configured without SMTP_FROM_EMAIL; message not sent")
        return "failed"
    if settings.SMTP_USERNAME and not settings.SMTP_PASSWORD:
        logger.warning("SMTP username is set without an SMTP password; message not sent")
        return "failed"
    if settings.ENVIRONMENT == "production" and not (settings.SMTP_USE_SSL or settings.SMTP_STARTTLS):
        logger.warning("Refusing to send SMTP email without TLS in production")
        return "failed"

    message = EmailMessage()
    try:
        message["From"] = settings.SMTP_FROM_EMAIL
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        smtp_class = smtplib.SMTP_SSL if settings.SMTP_USE_SSL else smtplib.SMTP
        tls_context = ssl.create_default_context()
        with smtp_class(settings.SMTP_HOST, settings.SMTP_PORT, timeout=settings.SMTP_TIMEOUT_SECONDS) as server:
            if settings.SMTP_STARTTLS and not settings.SMTP_USE_SSL:
                server.ehlo()
                server.starttls(context=tls_context)
                server.ehlo()
            if settings.SMTP_USERNAME:
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
            server.send_message(message)
        return "sent"
    except Exception as exc:
        logger.warning("SMTP delivery failed (%s); invitation link remains available to the administrator", type(exc).__name__)
        return "failed"


def send_workspace_invitation(recipient: str, workspace_name: str, role: str, invitation_url: str, expires_at: str) -> str:
    safe_workspace_name = " ".join(workspace_name.splitlines()).strip() or "your team"
    subject = f"Invitation to join {safe_workspace_name} on Aether Intelligence"
    body = (
        f"You have been invited to join the {safe_workspace_name} workspace as a {role}.\n\n"
        f"Accept this one-time invitation before {expires_at}:\n{invitation_url}\n\n"
        "If you were not expecting this message, you can ignore it."
    )
    return send_workspace_email(recipient, subject, body)


def send_workspace_membership_notice(recipient: str, workspace_name: str, role: str) -> str:
    safe_workspace_name = " ".join(workspace_name.splitlines()).strip() or "your team"
    subject = f"Workspace access updated: {safe_workspace_name}"
    body = f"Your access to the {safe_workspace_name} workspace is now set to {role}. Sign in to Aether Intelligence to continue."
    return send_workspace_email(recipient, subject, body)
