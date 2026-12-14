"""
AI Quality Evaluation Engine — Capability #6 (PRD #11).

Evaluates workflow outputs across 5 dimensions (0-10):
  1. Accuracy (guardrail safety, calculation/tool grounding, absence of error markers)
  2. Relevance (lexical overlap with original workflow objective)
  3. Completeness (step completion ratio, structured sections/length)
  4. Task Success (all planned agent jobs completed without failure)
  5. Output Validity & Reliability (valid formatting, non-empty deliverables)

Explicitly labels all scores as automated AI-assisted estimates rather than
objective guarantees of correctness.
"""

from __future__ import annotations

import json
import re
from typing import List

from sqlalchemy.orm import Session

from app.models import AgentJobModel, QualityEvaluationModel, WorkflowModel
from app.security.guardrails import validate_agent_output_guardrails

EVALUATION_DISCLAIMER = (
    "Automated heuristic & structural quality estimate. Scores are NOT presented "
    "as objective guarantees of factual correctness; human verification is advised."
)


def _tokenize(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-zA-Z0-9]{3,}", (text or "").lower())}


def evaluate_workflow_quality(
    wf: WorkflowModel,
    jobs: List[AgentJobModel],
    db: Session,
) -> QualityEvaluationModel:
    """
    Evaluate a workflow across all 5 PRD #11 quality dimensions and persist
    a QualityEvaluationModel record.
    """
    total_jobs = max(1, len(jobs))
    completed_jobs = [j for j in jobs if j.status == "completed" and (j.output_text or "").strip()]
    failed_jobs = [j for j in jobs if j.status == "failed"]

    # 1. Task Success (0-10)
    success_ratio = len(completed_jobs) / total_jobs
    task_success = round(10.0 * success_ratio if not failed_jobs else max(1.0, 6.0 * success_ratio), 1)

    # 2. Completeness (0-10)
    avg_len = (
        sum(len((j.output_text or "").strip()) for j in completed_jobs) / max(1, len(completed_jobs))
        if completed_jobs else 0
    )
    length_factor = min(1.0, avg_len / 250.0)
    completeness = round((success_ratio * 6.0) + (length_factor * 4.0), 1)

    # 3. Relevance (0-10) — token overlap between goal and combined agent outputs
    goal_tokens = _tokenize(wf.description)
    combined_out = "\n".join((j.output_text or "") for j in completed_jobs)
    out_tokens = _tokenize(combined_out)
    overlap_ratio = (len(goal_tokens & out_tokens) / max(1, len(goal_tokens))) if goal_tokens else 0.5
    relevance = round(min(10.0, 4.0 + overlap_ratio * 6.0), 1) if completed_jobs else 0.0

    # 4. Accuracy / Grounding & Guardrails (0-10)
    guardrail_passes = 0
    tool_uses = 0
    for j in completed_jobs:
        ok, _ = validate_agent_output_guardrails(j.output_text or "")
        if ok:
            guardrail_passes += 1
        if j.tool_calls_log and j.tool_calls_log != "[]":
            tool_uses += 1
    guard_ratio = guardrail_passes / max(1, len(completed_jobs)) if completed_jobs else 0.0
    tool_bonus = 1.0 if tool_uses > 0 else 0.4
    accuracy = round(min(10.0, guard_ratio * 9.0 + tool_bonus), 1) if completed_jobs else 0.0

    # 5. Output Validity & Reliability (0-10)
    has_structure = any(marker in combined_out for marker in ("#", "-", "1.", "```", "FILE:"))
    validity = round(
        (8.0 if guard_ratio == 1.0 else 5.0) + (2.0 if has_structure else 0.5),
        1,
    ) if completed_jobs else 0.0
    validity = min(10.0, validity)

    overall = round((accuracy + relevance + completeness + task_success + validity) / 5.0, 2)

    details = {
        "total_steps": len(jobs),
        "completed_steps": len(completed_jobs),
        "failed_steps": len(failed_jobs),
        "tool_grounded_steps": tool_uses,
        "goal_keyword_overlap_pct": round(overlap_ratio * 100.0, 1),
        "is_certified_guarantee": False,
    }

    ev = QualityEvaluationModel(
        workspace_id=getattr(wf, "workspace_id", "default") or "default",
        workflow_id=wf.id,
        accuracy_score=accuracy,
        relevance_score=relevance,
        completeness_score=completeness,
        task_success_score=task_success,
        validity_score=validity,
        overall_score=overall,
        evaluation_method="automated_5d_rubric_v1",
        disclaimer=EVALUATION_DISCLAIMER,
        details_json=json.dumps(details),
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return ev
