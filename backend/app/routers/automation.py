"""
Business Process Automation Router — Capability #3 (PRD #5).

Endpoints:
  GET  /api/v1/automation/rules                — List workspace automation rules
  POST /api/v1/automation/rules                — Create an automation rule (CRM/webhook/notify)
  POST /api/v1/automation/classify-and-trigger — Classify customer enquiry & trigger workflow
  GET  /api/v1/automation/runs                 — List automation runs
  POST /api/v1/automation/runs/{id}/approve    — Human approval gate for consequential actions
  POST /api/v1/automation/runs/{id}/reject     — Reject pending automation action
"""

import json
import ipaddress
import logging
import socket
from typing import List, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AutomationRuleModel, AutomationRunModel, UserModel
from app.observability.notifications import create_notification
from app.security.audit import record_audit_event
from app.security.auth import get_current_user_optional, verify_workspace_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/automation", tags=["automation"])


class AutomationRuleCreate(BaseModel):
    name: str
    trigger_category: str = "general"   # billing | technical_support | sales | compliance | general
    action_type: str = "crm_update"     # crm_update | webhook | notify
    target_url: Optional[str] = None
    requires_approval: bool = True

    @field_validator("action_type")
    @classmethod
    def validate_action_type(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"crm_update", "webhook", "notify"}:
            raise ValueError("Action type must be crm_update, webhook, or notify.")
        return value

    @field_validator("target_url")
    @classmethod
    def validate_target_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        parsed = urlparse(value.strip())
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Webhook targets must be HTTPS URLs without embedded credentials.")
        return value.strip()


class EnquiryTriggerRequest(BaseModel):
    enquiry_text: str
    rule_id: Optional[str] = None
    require_human_approval: Optional[bool] = None


def _classify_enquiry(text: str) -> tuple[str, str, str]:
    """
    Classify customer enquiry into (category, priority, recommended_action).
    Uses deterministic keyword scoring so classification works reliably offline & online.
    """
    lower = (text or "").lower()

    if any(k in lower for k in ["refund", "invoice", "charge", "billing", "payment", "subscription"]):
        cat = "billing"
        action = "Create billing ticket and prepare invoice/refund adjustment"
    elif any(k in lower for k in ["outage", "error", "bug", "crash", "500", "broken", "down", "login failed"]):
        cat = "technical_support"
        action = "Escalate to Tier-2 engineering queue and attach diagnostic logs"
    elif any(k in lower for k in ["gdpr", "compliance", "legal", "security", "breach", "delete my data"]):
        cat = "compliance"
        action = "Route to Data Governance & Legal queue for audit-logged response"
    elif any(k in lower for k in ["pricing", "enterprise", "demo", "quote", "license", "buy"]):
        cat = "sales"
        action = "Update CRM lead status to Qualified and notify Account Executive"
    else:
        cat = "general"
        action = "Log customer inquiry in CRM and send acknowledgment notification"

    if any(k in lower for k in ["urgent", "immediately", "outage", "breach", "critical", "asap", "down"]):
        priority = "high"
    elif cat in ("billing", "compliance", "sales"):
        priority = "medium"
    else:
        priority = "low"

    return cat, priority, action


def _is_safe_external_url(url: str) -> bool:
    """Allow HTTPS webhooks only when their hostname resolves to public addresses."""
    try:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.username or parsed.password:
            return False
        host = (parsed.hostname or "").lower()
        if not host or host == "localhost" or host.endswith(".localhost"):
            return False
        addresses = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        return bool(addresses) and all(
            ipaddress.ip_address(item[4][0]).is_global for item in addresses
        )
    except Exception:
        return False


def _execute_automation_action(
    db: Session,
    run: AutomationRunModel,
    rule: Optional[AutomationRuleModel],
    workspace_id: str,
) -> dict:
    """Attempt an approved action and report only effects that actually occurred."""
    action_type = rule.action_type if rule else "crm_update"
    target_url = rule.target_url if rule else None
    result: dict = {
        "action_type": action_type,
        "classification": run.classification,
        "priority": run.priority,
    }

    if action_type == "crm_update":
        result.update({
            "status": "integration_not_configured",
            "crm_record_updated": False,
            "message": "No CRM connector is configured. The run was recorded, but no CRM data changed.",
        })
    elif action_type == "webhook" and target_url:
        if not _is_safe_external_url(target_url):
            result["webhook_dispatched"] = False
            result["status"] = "blocked"
            result["message"] = "Webhook target is invalid or blocked by the outbound URL safety policy."
        else:
            try:
                with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False) as client:
                    resp = client.post(
                        target_url,
                        json={
                            "run_id": run.id,
                            "classification": run.classification,
                            "priority": run.priority,
                            "enquiry": run.enquiry_text[:500],
                        },
                    )
                result["webhook_dispatched"] = 200 <= resp.status_code < 300
                result["webhook_status_code"] = resp.status_code
                result["status"] = "executed" if result["webhook_dispatched"] else "failed"
                result["message"] = (
                    "Webhook endpoint accepted the event."
                    if result["webhook_dispatched"]
                    else "Webhook endpoint returned a non-success status."
                )
            except Exception as exc:
                result["webhook_dispatched"] = False
                result["status"] = "failed"
                result["message"] = "Webhook delivery failed; see server logs for the request ID."
                logger.warning("Webhook delivery failed for automation run %s (%s)", run.id, type(exc).__name__)
    elif action_type == "webhook":
        result.update({
            "status": "integration_not_configured",
            "webhook_dispatched": False,
            "message": "No webhook target is configured; no external system was contacted.",
        })
    elif action_type == "notify":
        result.update({"status": "executed", "message": "In-app notification was recorded."})
    else:
        result.update({"status": "not_supported", "message": "This automation action is not supported."})

    create_notification(
        db,
        title=f"Automation {result['status'].replace('_', ' ').title()} ({run.classification.upper()})",
        message=f"Priority={run.priority}. {result['message']}",
        severity="success" if result["status"] == "executed" else "warning",
        workspace_id=workspace_id,
    )
    return result


@router.get("/rules")
def list_rules(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
) -> List[dict]:
    rows = (
        db.query(AutomationRuleModel)
        .filter(AutomationRuleModel.workspace_id == workspace_id)
        .order_by(AutomationRuleModel.created_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "name": r.name,
            "trigger_category": r.trigger_category,
            "action_type": r.action_type,
            "target_url": r.target_url,
            "requires_approval": bool(r.requires_approval),
            "is_active": bool(r.is_active),
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.post("/rules", status_code=status.HTTP_201_CREATED)
def create_rule(
    payload: AutomationRuleCreate,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    db: Session = Depends(get_db),
):
    rule = AutomationRuleModel(
        workspace_id=workspace_id,
        name=payload.name.strip(),
        trigger_category=payload.trigger_category.strip().lower(),
        action_type=payload.action_type.strip().lower(),
        target_url=payload.target_url,
        requires_approval=payload.requires_approval,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return {
        "id": rule.id,
        "name": rule.name,
        "trigger_category": rule.trigger_category,
        "action_type": rule.action_type,
        "requires_approval": bool(rule.requires_approval),
    }


@router.post("/classify-and-trigger", status_code=status.HTTP_201_CREATED)
def classify_and_trigger(
    payload: EnquiryTriggerRequest,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """
    Classify an incoming customer enquiry, match an automation rule, and either
    pause at `awaiting_approval` (default for consequential actions) or execute immediately.
    """
    if not payload.enquiry_text.strip():
        raise HTTPException(status_code=422, detail="Enquiry text must not be empty.")

    category, priority, recommended_action = _classify_enquiry(payload.enquiry_text)

    rule = None
    if payload.rule_id:
        rule = (
            db.query(AutomationRuleModel)
            .filter(
                AutomationRuleModel.id == payload.rule_id,
                AutomationRuleModel.workspace_id == workspace_id,
            )
            .first()
        )
    if not rule:
        rule = (
            db.query(AutomationRuleModel)
            .filter(
                AutomationRuleModel.workspace_id == workspace_id,
                AutomationRuleModel.trigger_category == category,
                AutomationRuleModel.is_active.is_(True),
            )
            .first()
        )

    needs_approval = (
        payload.require_human_approval
        if payload.require_human_approval is not None
        else (bool(rule.requires_approval) if rule else True)
    )

    run = AutomationRunModel(
        workspace_id=workspace_id,
        rule_id=rule.id if rule else None,
        enquiry_text=payload.enquiry_text.strip(),
        classification=category,
        priority=priority,
        status="awaiting_approval" if needs_approval else "pending",
        action_result_json=json.dumps({"recommended_action": recommended_action}),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    if needs_approval:
        create_notification(
            db,
            title=f"Automation Approval Needed ({category})",
            message=f"Priority={priority}: {recommended_action}",
            severity="warning",
            workspace_id=workspace_id,
        )
    else:
        res = _execute_automation_action(db, run, rule, workspace_id)
        res["recommended_action"] = recommended_action
        run.status = res["status"]
        run.action_result_json = json.dumps(res)
        db.commit()
        db.refresh(run)

    record_audit_event(
        db,
        action="automation.trigger",
        resource_type="automation_run",
        resource_id=run.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"classification": category, "priority": priority, "status": run.status},
        ip_address=request.client.host if request.client else None,
    )

    return {
        "id": run.id,
        "classification": run.classification,
        "priority": run.priority,
        "recommended_action": recommended_action,
        "status": run.status,
        "action_result": json.loads(run.action_result_json or "{}"),
    }


@router.post("/runs/{run_id}/approve")
def approve_automation_run(
    run_id: str,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Human approval gate: execute a pending CRM/webhook automation run."""
    run = (
        db.query(AutomationRunModel)
        .filter(AutomationRunModel.id == run_id, AutomationRunModel.workspace_id == workspace_id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Automation run not found.")
    if run.status != "awaiting_approval":
        return {"id": run.id, "status": run.status, "message": f"Run is already '{run.status}'."}

    rule = db.query(AutomationRuleModel).filter(AutomationRuleModel.id == run.rule_id).first() if run.rule_id else None
    result = _execute_automation_action(db, run, rule, workspace_id)

    run.status = result["status"]
    run.approved_by = user.email if user else "workspace-operator"
    run.action_result_json = json.dumps(result)
    db.commit()

    record_audit_event(
        db,
        action="automation.approve",
        resource_type="automation_run",
        resource_id=run.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        ip_address=request.client.host if request.client else None,
    )
    return {"id": run.id, "status": run.status, "action_result": result}


@router.post("/runs/{run_id}/reject")
def reject_automation_run(
    run_id: str,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Reject a pending automation action."""
    run = (
        db.query(AutomationRunModel)
        .filter(AutomationRunModel.id == run_id, AutomationRunModel.workspace_id == workspace_id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Automation run not found.")
    run.status = "rejected"
    run.approved_by = user.email if user else "workspace-operator"
    db.commit()
    return {"id": run.id, "status": run.status}


@router.get("/runs")
def list_automation_runs(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
) -> List[dict]:
    rows = (
        db.query(AutomationRunModel)
        .filter(AutomationRunModel.workspace_id == workspace_id)
        .order_by(AutomationRunModel.created_at.desc())
        .limit(40)
        .all()
    )
    return [
        {
            "id": r.id,
            "enquiry_text": r.enquiry_text,
            "classification": r.classification,
            "priority": r.priority,
            "status": r.status,
            "approved_by": r.approved_by,
            "action_result": json.loads(r.action_result_json or "{}"),
            "created_at": r.created_at,
        }
        for r in rows
    ]
