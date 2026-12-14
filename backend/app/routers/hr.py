"""
Recruitment & HR Intelligence Router — Capability #5 (PRD #7).

Endpoints:
  POST /api/v1/hr/evaluate-candidate            — Upload PDF/TXT resume or paste text & score vs JD
  GET  /api/v1/hr/evaluations                   — List candidate comparison reports
  POST /api/v1/hr/evaluations/{id}/human-decision — Record human shortlist/rejection decision
"""

import json
import os
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.hr.resume_analyzer import evaluate_resume_against_job, extract_text_from_resume_bytes
from app.models import CandidateEvaluationModel, UserModel
from app.security.audit import record_audit_event
from app.security.auth import get_current_user_optional, verify_workspace_access

router = APIRouter(prefix="/api/v1/hr", tags=["hr"])
MAX_RESUME_UPLOAD_BYTES = 10 * 1024 * 1024
SUPPORTED_RESUME_EXTENSIONS = {".pdf", ".txt", ".md"}


class HumanDecisionRequest(BaseModel):
    decision: str   # "shortlisted_by_human" | "rejected_by_human"
    reviewer_notes: Optional[str] = None


@router.post("/evaluate-candidate", status_code=status.HTTP_201_CREATED)
async def evaluate_candidate(
    request: Request,
    job_title: str = Form(...),
    candidate_name: str = Form(...),
    required_skills: str = Form(...),         # comma-separated
    nice_to_have_skills: str = Form(""),      # comma-separated
    resume_text: str = Form(""),
    file: Optional[UploadFile] = File(None),
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """
    Extract resume skills, compare against job requirements, generate interview questions,
    and persist as `pending_human_review`.
    """
    extracted_text = resume_text.strip()
    if file is not None:
        filename = file.filename or "resume.txt"
        if os.path.splitext(filename)[1].lower() not in SUPPORTED_RESUME_EXTENSIONS:
            raise HTTPException(status_code=415, detail="Upload a PDF, TXT, or Markdown resume.")
        raw_bytes = await file.read(MAX_RESUME_UPLOAD_BYTES + 1)
        if len(raw_bytes) > MAX_RESUME_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Resume uploads are limited to 10 MB.")
        if raw_bytes:
            extracted_text = extract_text_from_resume_bytes(raw_bytes, filename)

    if not extracted_text.strip():
        raise HTTPException(status_code=422, detail="Provide either resume text or a non-empty resume file.")

    req_list = [s.strip() for s in required_skills.split(",") if s.strip()]
    nice_list = [s.strip() for s in nice_to_have_skills.split(",") if s.strip()]

    report = evaluate_resume_against_job(
        resume_text=extracted_text,
        candidate_name=candidate_name.strip(),
        job_title=job_title.strip(),
        required_skills=req_list,
        nice_to_have_skills=nice_list,
    )

    record = CandidateEvaluationModel(
        workspace_id=workspace_id,
        job_title=report["job_title"],
        candidate_name=report["candidate_name"],
        skills_json=json.dumps(report["extracted_skills"]),
        match_score=report["match_score"],
        interview_questions_json=json.dumps(report["interview_questions"]),
        report_json=json.dumps(report),
        review_status="pending_human_review",
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    record_audit_event(
        db,
        action="hr.candidate_evaluated",
        resource_type="candidate_evaluation",
        resource_id=record.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"job_title": record.job_title, "match_score": record.match_score},
        ip_address=request.client.host if request.client else None,
    )

    return {
        "id": record.id,
        "review_status": record.review_status,
        "report": report,
    }


@router.get("/evaluations")
def list_evaluations(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
) -> List[dict]:
    """List candidate evaluations ordered by match score descending."""
    rows = (
        db.query(CandidateEvaluationModel)
        .filter(CandidateEvaluationModel.workspace_id == workspace_id)
        .order_by(CandidateEvaluationModel.match_score.desc(), CandidateEvaluationModel.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": r.id,
            "job_title": r.job_title,
            "candidate_name": r.candidate_name,
            "match_score": r.match_score,
            "review_status": r.review_status,
            "reviewed_by": r.reviewed_by,
            "report": json.loads(r.report_json),
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.post("/evaluations/{evaluation_id}/human-decision")
def record_human_hr_decision(
    evaluation_id: str,
    payload: HumanDecisionRequest,
    request: Request,
    workspace_id: str = Depends(verify_workspace_access("editor")),
    user: Optional[UserModel] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Record mandatory human-reviewed shortlist or rejection decision."""
    if payload.decision not in ("shortlisted_by_human", "rejected_by_human"):
        raise HTTPException(
            status_code=422,
            detail="Decision must be 'shortlisted_by_human' or 'rejected_by_human'.",
        )

    rec = (
        db.query(CandidateEvaluationModel)
        .filter(
            CandidateEvaluationModel.id == evaluation_id,
            CandidateEvaluationModel.workspace_id == workspace_id,
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Candidate evaluation not found.")

    rec.review_status = payload.decision
    rec.reviewed_by = user.email if user else "human-reviewer"
    db.commit()
    db.refresh(rec)

    record_audit_event(
        db,
        action="hr.human_decision",
        resource_type="candidate_evaluation",
        resource_id=rec.id,
        workspace_id=workspace_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        details={"decision": payload.decision, "notes": (payload.reviewer_notes or "")[:200]},
        ip_address=request.client.host if request.client else None,
    )

    return {
        "id": rec.id,
        "review_status": rec.review_status,
        "reviewed_by": rec.reviewed_by,
    }
