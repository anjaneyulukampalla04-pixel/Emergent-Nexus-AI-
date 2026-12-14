"""
Security & Risk Management Router — Capability #4 (PRD #6).

Endpoints:
  POST /api/v1/security/scan-code — Statically scan authorized code & dependencies
  GET  /api/v1/security/scans     — List security validation reports
"""

import json
import os
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.deliverables.generator import generate_markdown_report, generate_pdf_report
from app.models import DeliverableModel, ProjectModel, SecurityScanModel, UserModel
from app.security.audit import record_audit_event
from app.security.auth import get_current_user_optional, verify_workspace_access
from app.security.code_scanner import scan_authorized_code

router = APIRouter(prefix="/api/v1/security", tags=["security"])


class CodeScanRequest(BaseModel):
    target_name: str = "app_module.py"
    code: str
    dependencies_text: str = ""
    authorized_confirmed: bool = True


@router.post("/scan-code", status_code=status.HTTP_201_CREATED)
def run_security_scan(
    payload: CodeScanRequest,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """
    Analyze authorized application source code and dependencies statically,
    classify OWASP/security risks, suggest fixes, and generate a validation report.
    """
    if not payload.authorized_confirmed:
        raise HTTPException(
            status_code=403,
            detail="Authorization confirmation is required. Only authorized code may be scanned.",
        )
    if not payload.code.strip():
        raise HTTPException(status_code=422, detail="Source code input must not be empty.")

    report = scan_authorized_code(
        code=payload.code,
        target_name=payload.target_name.strip() or "submitted.py",
        dependencies_text=payload.dependencies_text,
    )

    project = ProjectModel(
        workspace_id=workspace_id,
        created_by=user.id if user else None,
        name=f"Security Validation — {report['target_name']}",
        description=report["validation_summary"],
        status="completed",
        scenario="agentops",
    )
    db.add(project)
    db.flush()

    sections = {
        "Validation Summary": report["validation_summary"],
        "Security Findings": json.dumps(report["findings"], indent=2) if report["findings"] else "No vulnerabilities flagged.",
        "Dependency Assessment": json.dumps(report["dependencies"], indent=2) if report["dependencies"] else "No dependencies supplied.",
    }
    md_path = generate_markdown_report(project.id, f"Security Validation — {report['target_name']}", sections, "security_report.md")
    pdf_path = generate_pdf_report(project.id, f"Security Validation — {report['target_name']}", sections, "security_report.pdf")

    for fname, ftype, mime, p in [
        ("security_report.md", "md", "text/markdown", md_path),
        ("security_report.pdf", "pdf", "application/pdf", pdf_path),
    ]:
        db.add(DeliverableModel(
            project_id=project.id,
            filename=fname,
            file_type=ftype,
            mime_type=mime,
            size_bytes=os.path.getsize(p) if os.path.exists(p) else 0,
            label=f"Security Validation Report ({ftype.upper()})",
            agent_role="security_auditor",
        ))

    scan = SecurityScanModel(
        workspace_id=workspace_id,
        target_name=report["target_name"],
        risk_score=report["risk_score"],
        overall_severity=report["overall_severity"],
        findings_json=json.dumps(report["findings"]),
        dependencies_json=json.dumps(report["dependencies"]),
        report_project_id=project.id,
    )
    db.add(scan)
    db.commit()
    db.refresh(scan)

    record_audit_event(
        db,
        action="security.code_scan",
        resource_type="security_scan",
        resource_id=scan.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"target": scan.target_name, "severity": scan.overall_severity, "risk_score": scan.risk_score},
        ip_address=request.client.host if request.client else None,
    )

    return {
        "id": scan.id,
        "project_id": project.id,
        "report": report,
    }


@router.get("/scans")
def list_security_scans(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
) -> List[dict]:
    rows = (
        db.query(SecurityScanModel)
        .filter(SecurityScanModel.workspace_id == workspace_id)
        .order_by(SecurityScanModel.created_at.desc())
        .limit(30)
        .all()
    )
    return [
        {
            "id": r.id,
            "target_name": r.target_name,
            "risk_score": r.risk_score,
            "overall_severity": r.overall_severity,
            "findings": json.loads(r.findings_json),
            "dependencies": json.loads(r.dependencies_json or "[]"),
            "project_id": r.report_project_id,
            "created_at": r.created_at,
        }
        for r in rows
    ]
