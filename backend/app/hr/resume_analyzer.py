"""
Resume Parser & Candidate Comparison Engine — Capability #5 (PRD #7).

Extracts candidate skill profiles from uploaded resumes (PDF/TXT/MD),
compares candidates against job requirements, generates tailored interview
questions, and strictly preserves human-in-the-loop hiring governance.
"""

from __future__ import annotations

import io
import re
from typing import Any, Dict, List, Optional

HUMAN_REVIEW_DISCLAIMER = (
    "Decision-support summary only. Do NOT make autonomous hiring or rejection "
    "decisions based solely on AI-generated match scores. All shortlisting requires human review."
)

_SKILL_CATALOG = [
    "python", "typescript", "javascript", "react", "fastapi", "django", "flask",
    "node.js", "sql", "postgresql", "sqlite", "redis", "mongodb", "docker",
    "kubernetes", "terraform", "aws", "gcp", "azure", "ci/cd", "git",
    "machine learning", "llm", "rag", "langchain", "pytorch", "pandas",
    "scikit-learn", "rest api", "graphql", "tailwind", "testing", "pytest",
    "security", "oauth", "rbac", "agile", "leadership", "communication",
]


def extract_text_from_resume_bytes(raw_bytes: bytes, filename: str) -> str:
    """Extract text from PDF (via pypdf) or plain text/markdown resume files."""
    if (filename or "").lower().endswith(".pdf"):
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(io.BytesIO(raw_bytes))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    return raw_bytes.decode("utf-8", errors="replace")


def evaluate_resume_against_job(
    resume_text: str,
    candidate_name: str,
    job_title: str,
    required_skills: List[str],
    nice_to_have_skills: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Build structured candidate skill profile, compare against job requirements,
    and draft targeted interview questions.
    """
    text_lower = (resume_text or "").lower()
    nice_to_have = nice_to_have_skills or []

    # 1. Extract recognized skills + any explicitly required skills found
    found_skills: set[str] = set()
    for sk in _SKILL_CATALOG + [s.lower().strip() for s in required_skills + nice_to_have if s.strip()]:
        if sk and re.search(rf"(?<!\w){re.escape(sk)}(?!\w)", text_lower):
            found_skills.add(sk)

    req_clean = [s.strip() for s in required_skills if s.strip()]
    matched_required = [s for s in req_clean if s.lower() in found_skills]
    missing_required = [s for s in req_clean if s.lower() not in found_skills]

    nice_clean = [s.strip() for s in nice_to_have if s.strip()]
    matched_nice = [s for s in nice_clean if s.lower() in found_skills]

    # Estimate years of experience mentioned
    exp_matches = re.findall(r"(\d+)\+?\s+years?\s+(?:of\s+)?experience", text_lower)
    years_exp = max((int(x) for x in exp_matches), default=0)

    # Compute transparent weighted match score (0-100)
    if req_clean:
        req_ratio = len(matched_required) / len(req_clean)
        nice_ratio = (len(matched_nice) / len(nice_clean)) if nice_clean else 1.0
        match_score = round((req_ratio * 80.0) + (nice_ratio * 20.0), 1)
    else:
        match_score = round(min(100.0, len(found_skills) * 10.0), 1)

    # 2. Generate tailored interview questions
    questions: List[str] = []
    for sk in matched_required[:3]:
        questions.append(
            f"[Technical Deep-Dive — {sk}] Walk through a production system where you applied {sk}, "
            "including key trade-offs and edge cases you handled."
        )
    for sk in missing_required[:2]:
        questions.append(
            f"[Gap Assessment — {sk}] This role requires {sk}; describe your closest related experience "
            f"and how you would ramp up on {sk} in the first 30 days."
        )
    questions.append(
        f"[Role Alignment — {job_title}] Tell us about a complex cross-team technical or operational challenge "
        "you resolved and how you measured impact."
    )

    recommendation_label = (
        "Recommend Human Shortlist Review"
        if match_score >= 70.0
        else ("Borderline — Human Review Required" if match_score >= 45.0 else "Low Requirement Overlap — Human Review Required")
    )

    return {
        "candidate_name": candidate_name,
        "job_title": job_title,
        "years_experience_mentioned": years_exp,
        "extracted_skills": sorted(found_skills),
        "matched_required_skills": matched_required,
        "missing_required_skills": missing_required,
        "matched_nice_to_have": matched_nice,
        "match_score": match_score,
        "human_review_required": True,
        "recommended_next_step": recommendation_label,
        "interview_questions": questions,
        "governance_disclaimer": HUMAN_REVIEW_DISCLAIMER,
    }
