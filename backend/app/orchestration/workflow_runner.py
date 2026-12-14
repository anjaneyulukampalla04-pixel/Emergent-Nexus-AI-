"""
WorkflowRunner — executes a multi-agent workflow end-to-end (Phase 4 Hardened).

Responsibilities:
- Run the OrchestratorAgent to build a plan
- Enforce workspace governance policies (human approval gate, approved models, guardrails)
- Support per-agent model versioning & provider parameterization
- Create AgentJob records and persist durable WorkflowCheckpoint snapshots per step
- Support resuming interrupted/failed workflows from the last saved checkpoint
- Execute automatic output guardrails & quality gates
- Emit execution traces, cost analytics, Prometheus metrics, and user notifications
"""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.agents.agent_configs import AGENT_CONFIGS
from app.agents.custom_agents import CUSTOM_AGENT_ALLOWED_TOOLS, ValidatedCustomAgentSpec
from app.agents.orchestrator_agent import OrchestratorAgent
from app.agents.specialized_agents import (
    IMPLEMENTATION_ROLES,
    SpecializedAgent,
    build_implementation_handoff,
)
from app.config import settings
from app.database import SessionLocal
from app.deliverables.packager import create_project_deliverables
from app.deliverables.generator import get_deliverable_path
from app.validation.queue import queue_generated_project_validations
from app.models import (
    AgentJobModel,
    AgentModelConfigModel,
    AgentTraceModel,
    ProjectMemoryModel,
    WorkflowCheckpointModel,
    WorkflowCustomAgentModel,
    WorkflowModel,
)
from app.observability.metrics import (
    ACTIVE_WORKFLOWS_GAUGE,
    AGENT_EXECUTIONS_TOTAL,
    AGENT_LATENCY_SECONDS,
    AGENT_TOKENS_TOTAL,
    WORKFLOW_RUNS_TOTAL,
)
from app.observability.notifications import create_notification
from app.observability.quality_evaluator import evaluate_workflow_quality
from app.orchestration.task_queue import task_broker
from app.security.guardrails import (
    get_or_create_workspace_policy,
    redact_sensitive_text,
    validate_agent_output_guardrails,
)

logger = logging.getLogger(__name__)

# In-process lifecycle tracking so /approve can trigger execution reliably after server restarts
_awaiting_approval_workflows: set[str] = set()
_running_workflows: set[str] = set()


def is_workflow_waiting_for_approval(workflow_id: str) -> bool:
    return workflow_id in _awaiting_approval_workflows


def is_workflow_actively_running(workflow_id: str) -> bool:
    return workflow_id in _running_workflows


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowRunner:
    """
    Orchestrates the full execution of a multi-agent workflow.

    Args:
        api_key: OpenAI/LLM API key passed to all agents.
        model:   Default LLM model identifier used when no per-agent override exists.
    """

    def __init__(self, api_key: str, model: str) -> None:
        self.api_key = api_key
        self.model = model

    def _get_db(self) -> Session:
        """Create a fresh DB session for background-task use."""
        return SessionLocal()

    def _resolve_agent_model(
        self,
        db: Session,
        workspace_id: str,
        agent_role: str,
        job_override: Optional[str] = None,
    ) -> tuple[str, float]:
        """Resolve per-agent configured model & temperature for this workspace."""
        if job_override:
            return job_override, 0.7

        cfg = (
            db.query(AgentModelConfigModel)
            .filter(
                AgentModelConfigModel.workspace_id == workspace_id,
                AgentModelConfigModel.agent_role == agent_role,
            )
            .first()
        )
        if cfg:
            return cfg.model_name, cfg.temperature
        return self.model, 0.7

    async def run(self, workflow_id: str) -> None:
        """Execute the full workflow lifecycle for *workflow_id*."""
        db = self._get_db()
        ACTIVE_WORKFLOWS_GAUGE.inc()
        try:
            await self._execute(workflow_id, db)
        except Exception as exc:
            logger.error("WorkflowRunner unhandled error for %s: %s", workflow_id, exc, exc_info=True)
            try:
                wf = db.query(WorkflowModel).filter(WorkflowModel.id == workflow_id).first()
                if wf and wf.status not in ("completed", "failed"):
                    wf.status = "failed"
                    wf.updated_at = _utcnow()
                    db.commit()
                    WORKFLOW_RUNS_TOTAL.labels(status="failed", workspace_id=wf.workspace_id).inc()
                    task_broker.mark_worker_finished(workflow_id, success=False)
            except Exception:
                pass
        finally:
            ACTIVE_WORKFLOWS_GAUGE.dec()
            db.close()

    async def resume(self, workflow_id: str) -> None:
        """Resume an interrupted or failed workflow from its last saved checkpoint."""
        db = self._get_db()
        ACTIVE_WORKFLOWS_GAUGE.inc()
        try:
            await self._resume_from_checkpoint(workflow_id, db)
        except Exception as exc:
            logger.error("WorkflowRunner resume error for %s: %s", workflow_id, exc, exc_info=True)
            try:
                wf = db.query(WorkflowModel).filter(WorkflowModel.id == workflow_id).first()
                if wf and wf.status not in ("completed", "failed"):
                    wf.status = "failed"
                    wf.updated_at = _utcnow()
                    db.commit()
            except Exception:
                pass
        finally:
            ACTIVE_WORKFLOWS_GAUGE.dec()
            db.close()

    async def _execute(self, workflow_id: str, db: Session) -> None:
        """Internal workflow execution logic."""
        wf = db.query(WorkflowModel).filter(WorkflowModel.id == workflow_id).first()
        if not wf:
            logger.error("Workflow %s not found", workflow_id)
            return

        workspace_id = getattr(wf, "workspace_id", "default") or "default"
        policy = get_or_create_workspace_policy(db, workspace_id)
        logger.info("WorkflowRunner starting execution of workflow %s (workspace=%s)", workflow_id, workspace_id)

        # ----------------------------------------------------------------
        # 1. Run orchestrator to build plan
        # ----------------------------------------------------------------
        wf.status = "orchestrating"
        wf.updated_at = _utcnow()
        db.commit()

        orchestrator = OrchestratorAgent(
            api_key=self.api_key,
            model=self.model,
            db=db,
            workspace_id=workspace_id,
            workflow_id=workflow_id,
        )
        try:
            plan, custom_specs = await orchestrator.plan_workflow(wf.description)
        except Exception as exc:
            logger.error("Orchestrator failed for workflow %s: %s", workflow_id, exc)
            wf.status = "failed"
            wf.updated_at = _utcnow()
            db.commit()
            WORKFLOW_RUNS_TOTAL.labels(status="failed", workspace_id=workspace_id).inc()
            task_broker.mark_worker_finished(workflow_id, success=False)
            create_notification(
                db,
                title="Workflow Planning Failed",
                message=f"Workflow '{wf.description[:60]}' failed during orchestration.",
                severity="error",
                workspace_id=workspace_id,
                workflow_id=workflow_id,
            )
            return

        wf.orchestrator_plan = json.dumps([step.to_dict() for step in plan])
        wf.updated_at = _utcnow()
        db.commit()

        # Persist workflow-scoped custom agent proposals in pending_approval state
        custom_by_role: dict[str, ValidatedCustomAgentSpec] = {c.role_key: c for c in custom_specs}
        for spec in custom_specs:
            db.add(WorkflowCustomAgentModel(
                workflow_id=workflow_id,
                workspace_id=workspace_id,
                role_key=spec.role_key,
                display_name=spec.display_name,
                purpose=spec.purpose,
                system_instructions=spec.system_instructions,
                allowed_tools_json=json.dumps(spec.allowed_tools),
                rag_enabled=spec.rag_enabled,
                step_order=spec.step_order,
                approval_status="pending_approval",
            ))

        # ----------------------------------------------------------------
        # 2. Create AgentJob records
        # ----------------------------------------------------------------
        jobs: list[AgentJobModel] = []
        for step in plan:
            is_custom = step.agent_type == "custom" and step.agent_role in custom_by_role
            if is_custom:
                disp = custom_by_role[step.agent_role].display_name
            else:
                disp = AGENT_CONFIGS.get(step.agent_role, {}).get("display_name", step.agent_role.title())
            job = AgentJobModel(
                workflow_id=workflow_id,
                agent_role=step.agent_role,
                display_name=disp,
                step_order=step.step,
                status="pending",
                input_text=step.task,
                uses_previous_output=step.uses_previous_output,
                is_custom_agent=is_custom,
            )
            db.add(job)
            jobs.append(job)
        db.commit()
        for j in jobs:
            db.refresh(j)

        # ----------------------------------------------------------------
        # 3. Human-approval gate (ALWAYS mandatory when custom agents proposed)
        # ----------------------------------------------------------------
        requires_approval = policy.require_human_approval or bool(custom_specs)
        if requires_approval:
            wf.status = "awaiting_approval"
            wf.updated_at = _utcnow()
            db.commit()
            title = (
                "Custom Agent Approval Required"
                if custom_specs
                else "Approval Required"
            )
            msg = (
                f"Workflow plan ready ({len(jobs)} steps, {len(custom_specs)} proposed custom agent(s)). "
                f"Review and approve or reject before any agent executes."
                if custom_specs
                else f"Workflow plan ready ({len(jobs)} steps). Approve to begin agent execution."
            )
            create_notification(
                db,
                title=title,
                message=msg,
                severity="warning",
                workspace_id=workspace_id,
                workflow_id=workflow_id,
            )
            # A distributed worker must release its slot while the user reviews the plan.
            # Approval will enqueue a separate resume command through Redis.
            if task_broker.uses_external_worker:
                return
            _awaiting_approval_workflows.add(workflow_id)
            try:
                for _ in range(300):
                    await asyncio.sleep(1)
                    db.refresh(wf)
                    if wf.status == "approved":
                        break
                    if wf.status == "rejected":
                        logger.info("Workflow %s rejected by user — skipping all execution.", workflow_id)
                        for j in jobs:
                            if j.status == "pending":
                                j.status = "skipped"
                                j.updated_at = _utcnow()
                        db.commit()
                        task_broker.mark_worker_finished(workflow_id, success=False)
                        return
                else:
                    if custom_specs:
                        # NEVER silently auto-approve custom agents after timeout!
                        logger.warning(
                            "Workflow %s with %d custom agent(s) expired waiting for human approval — halting safely.",
                            workflow_id,
                            len(custom_specs),
                        )
                        wf.status = "approval_expired"
                        wf.updated_at = _utcnow()
                        for j in jobs:
                            if j.status == "pending":
                                j.status = "skipped"
                                j.updated_at = _utcnow()
                        db.commit()
                        task_broker.mark_worker_finished(workflow_id, success=False)
                        create_notification(
                            db,
                            title="Workflow Approval Expired",
                            message="Proposed custom agent plan was not approved before timeout and was not executed.",
                            severity="warning",
                            workspace_id=workspace_id,
                            workflow_id=workflow_id,
                        )
                        return
                    logger.warning("Workflow %s approval timeout — auto-approving non-custom MVP plan", workflow_id)
            finally:
                _awaiting_approval_workflows.discard(workflow_id)

        await self._run_jobs_sequentially(
            wf=wf,
            jobs=jobs,
            db=db,
            start_step=1,
            initial_previous_output=None,
        )

    async def _resume_from_checkpoint(self, workflow_id: str, db: Session) -> None:
        """Load the latest checkpoint and execute remaining steps."""
        wf = db.query(WorkflowModel).filter(WorkflowModel.id == workflow_id).first()
        if not wf:
            logger.error("Workflow %s not found for resume", workflow_id)
            return

        if wf.status in ("rejected", "approval_expired"):
            logger.warning("Cannot resume workflow %s in status %s", workflow_id, wf.status)
            return

        unapproved_customs = (
            db.query(WorkflowCustomAgentModel)
            .filter(
                WorkflowCustomAgentModel.workflow_id == workflow_id,
                WorkflowCustomAgentModel.approval_status != "approved",
            )
            .count()
        )
        if unapproved_customs > 0:
            logger.warning("Refusing to resume workflow %s with unapproved custom agents", workflow_id)
            return

        checkpoint = (
            db.query(WorkflowCheckpointModel)
            .filter(WorkflowCheckpointModel.workflow_id == workflow_id)
            .order_by(WorkflowCheckpointModel.last_completed_step.desc())
            .first()
        )
        last_step = checkpoint.last_completed_step if checkpoint else 0
        previous_output: Optional[str] = None
        if checkpoint and checkpoint.context_snapshot:
            try:
                snap = json.loads(checkpoint.context_snapshot)
                previous_output = snap.get("previous_output")
            except Exception:
                previous_output = None

        jobs = (
            db.query(AgentJobModel)
            .filter(AgentJobModel.workflow_id == workflow_id)
            .order_by(AgentJobModel.step_order)
            .all()
        )
        # Reset failed/skipped jobs after last_step back to pending
        for j in jobs:
            if j.step_order > last_step and j.status in ("failed", "skipped"):
                j.status = "pending"
                j.error = None
                j.updated_at = _utcnow()
        db.commit()

        logger.info("Resuming workflow %s from step > %d", workflow_id, last_step)
        await self._run_jobs_sequentially(
            wf=wf,
            jobs=jobs,
            db=db,
            start_step=last_step + 1,
            initial_previous_output=previous_output,
        )

    async def _run_jobs_sequentially(
        self,
        wf: WorkflowModel,
        jobs: list[AgentJobModel],
        db: Session,
        start_step: int,
        initial_previous_output: Optional[str],
    ) -> None:
        """Execute remaining agent jobs sequentially with checkpointing & quality gates."""
        if wf.id in _running_workflows:
            logger.info("Workflow %s is already actively executing; skipping duplicate run.", wf.id)
            return
        _running_workflows.add(wf.id)
        try:
            await self._run_jobs_sequentially_inner(
                wf=wf,
                jobs=jobs,
                db=db,
                start_step=start_step,
                initial_previous_output=initial_previous_output,
            )
        finally:
            _running_workflows.discard(wf.id)

    async def _run_jobs_sequentially_inner(
        self,
        wf: WorkflowModel,
        jobs: list[AgentJobModel],
        db: Session,
        start_step: int,
        initial_previous_output: Optional[str],
    ) -> None:
        workspace_id = getattr(wf, "workspace_id", "default") or "default"
        policy = get_or_create_workspace_policy(db, workspace_id)

        wf.status = "running"
        wf.updated_at = _utcnow()
        db.commit()

        previous_output: Optional[str] = initial_previous_output
        implementation_history: list[tuple[str, str]] = []

        # Fetch persistent project memories for this workspace (PRD #14)
        mem_rows = (
            db.query(ProjectMemoryModel)
            .filter(ProjectMemoryModel.workspace_id == workspace_id)
            .order_by(ProjectMemoryModel.created_at.desc())
            .limit(8)
            .all()
        )
        memory_block = "\n".join(f"- {m.memory_key}: {m.memory_value[:300]}" for m in mem_rows) if mem_rows else None

        for job in sorted(jobs, key=lambda j: j.step_order):
            if job.step_order < start_step and job.status == "completed":
                previous_output = job.output_text or previous_output
                implementation_history.append((job.agent_role, job.output_text or ""))
                continue

            job.status = "running"
            job.updated_at = _utcnow()
            db.commit()

            resolved_model, resolved_temp = self._resolve_agent_model(
                db, workspace_id, job.agent_role, job.model_override
            )

            is_custom = bool(getattr(job, "is_custom_agent", False)) or (job.agent_role not in AGENT_CONFIGS)

            # Trace start
            db.add(AgentTraceModel(
                workspace_id=workspace_id,
                workflow_id=wf.id,
                agent_job_id=job.id,
                agent_role=job.agent_role,
                event_type="start",
                model_used=resolved_model,
                event_data=json.dumps({
                    "task": job.input_text,
                    "is_custom_agent": is_custom,
                }),
            ))
            db.commit()

            try:
                custom_runtime_cfg = None
                if is_custom:
                    custom_row = (
                        db.query(WorkflowCustomAgentModel)
                        .filter(
                            WorkflowCustomAgentModel.workflow_id == wf.id,
                            WorkflowCustomAgentModel.role_key == job.agent_role,
                        )
                        .first()
                    )
                    if not custom_row:
                        raise ValueError(f"Custom agent {job.agent_role!r} not found for workflow {wf.id}")
                    if custom_row.approval_status != "approved":
                        raise ValueError(
                            f"Custom agent {job.agent_role!r} cannot execute without explicit human approval "
                            f"(status={custom_row.approval_status})."
                        )
                    safe_tools = [
                        str(t).strip().lower()
                        for t in custom_row.allowed_tools
                        if str(t).strip().lower() in CUSTOM_AGENT_ALLOWED_TOOLS
                    ]
                    spec = ValidatedCustomAgentSpec(
                        role_key=custom_row.role_key,
                        display_name=custom_row.display_name,
                        purpose=custom_row.purpose,
                        system_instructions=custom_row.system_instructions,
                        allowed_tools=safe_tools,
                        rag_enabled=bool(custom_row.rag_enabled),
                        step_order=custom_row.step_order,
                        task_description=job.input_text or custom_row.purpose,
                    )
                    custom_runtime_cfg = spec.to_agent_config()

                agent = SpecializedAgent(
                    role=job.agent_role,
                    api_key=self.api_key,
                    model=resolved_model,
                    base_url=settings.LLM_BASE_URL,
                    temperature=resolved_temp,
                    db=db,
                    workspace_id=workspace_id,
                    custom_config=custom_runtime_cfg,
                )
                context = previous_output if job.uses_previous_output else None
                if job.uses_previous_output and job.agent_role in IMPLEMENTATION_ROLES:
                    context = build_implementation_handoff(implementation_history) or context

                res = await agent.execute(
                    task=job.input_text or "",
                    previous_output=context,
                    project_id=None,
                    workspace_id=workspace_id,
                    project_memory=memory_block,
                    workflow_id=wf.id,
                    execution_id=job.id,
                    db=db,
                )
                output = res.output_text

                # Phase 4 AgentOps Quality Gate & Output Guardrails
                if policy.enable_output_guardrails:
                    passed, issues = validate_agent_output_guardrails(output)
                    if not passed:
                        logger.warning(
                            "Quality gate flagged output on step %d (%s): %s — redacting/retrying",
                            job.step_order, job.agent_role, issues,
                        )
                        output = redact_sensitive_text(output, redact_pii=policy.redact_pii_in_traces)
                        # Check again after redaction (if still unsafe e.g. empty or destructive cmd)
                        passed_after, issues_after = validate_agent_output_guardrails(output)
                        if not passed_after:
                            raise ValueError(f"Output blocked by AI Governance Guardrail: {'; '.join(issues_after)}")

                if policy.redact_pii_in_traces:
                    output_for_trace = redact_sensitive_text(output, redact_pii=True)
                else:
                    output_for_trace = output

                job.status = "completed"
                job.output_text = output
                job.tool_calls_log = res.tool_calls_json
                job.updated_at = _utcnow()

                db.add(AgentTraceModel(
                    workspace_id=workspace_id,
                    workflow_id=wf.id,
                    agent_job_id=job.id,
                    agent_role=job.agent_role,
                    event_type="complete",
                    event_data=json.dumps({
                        "tool_calls": res.tool_calls_json,
                        "output_preview": output_for_trace[:300],
                        "is_custom_agent": is_custom,
                    }),
                    model_used=res.model_used or resolved_model,
                    prompt_tokens=res.prompt_tokens,
                    completion_tokens=res.completion_tokens,
                    estimated_cost_usd=res.estimated_cost_usd,
                    latency_ms=res.latency_ms,
                ))

                # Save durable checkpoint after step completion
                db.add(WorkflowCheckpointModel(
                    workflow_id=wf.id,
                    last_completed_step=job.step_order,
                    context_snapshot=json.dumps({"previous_output": output}),
                    state_status="saved",
                ))
                db.commit()

                # Update Prometheus metrics
                AGENT_EXECUTIONS_TOTAL.labels(agent_role=job.agent_role, status="completed").inc()
                AGENT_TOKENS_TOTAL.labels(token_type="prompt", model=resolved_model).inc(res.prompt_tokens)
                AGENT_TOKENS_TOTAL.labels(token_type="completion", model=resolved_model).inc(res.completion_tokens)
                AGENT_LATENCY_SECONDS.labels(agent_role=job.agent_role).observe(res.latency_ms / 1000.0)

                previous_output = output
                implementation_history.append((job.agent_role, output))
                logger.info("Step %d (%s) completed & checkpointed", job.step_order, job.agent_role)

            except Exception as exc:
                logger.error("Step %d (%s) failed: %s", job.step_order, job.agent_role, exc)
                job.status = "failed"
                job.error = str(exc)
                job.updated_at = _utcnow()

                db.add(AgentTraceModel(
                    workspace_id=workspace_id,
                    workflow_id=wf.id,
                    agent_job_id=job.id,
                    agent_role=job.agent_role,
                    event_type="error",
                    model_used=wf.active_model or resolved_model,
                    event_data=json.dumps({"error": redact_sensitive_text(str(exc))}),
                ))
                AGENT_EXECUTIONS_TOTAL.labels(agent_role=job.agent_role, status="failed").inc()

                # Mark remaining jobs as skipped
                for remaining_job in sorted(jobs, key=lambda j: j.step_order):
                    if remaining_job.step_order > job.step_order and remaining_job.status == "pending":
                        remaining_job.status = "skipped"
                        remaining_job.updated_at = _utcnow()

                wf.status = "failed"
                wf.updated_at = _utcnow()
                db.commit()

                WORKFLOW_RUNS_TOTAL.labels(status="failed", workspace_id=workspace_id).inc()
                task_broker.mark_worker_finished(wf.id, success=False)
                create_notification(
                    db,
                    title="Workflow Failed",
                    message=f"Step {job.step_order} ({job.display_name}) failed: {str(exc)[:120]}",
                    severity="error",
                    workspace_id=workspace_id,
                    workflow_id=wf.id,
                )
                return

        # All steps succeeded
        wf.status = "completed"
        wf.updated_at = _utcnow()
        db.commit()

        WORKFLOW_RUNS_TOTAL.labels(status="completed", workspace_id=workspace_id).inc()
        task_broker.mark_worker_finished(wf.id, success=True)

        try:
            proj = create_project_deliverables(wf, jobs, db)
            logger.info("Generated %d project deliverables for project %s", len(proj.deliverables), proj.id)
            if proj.scenario == "dev":
                source_archive = get_deliverable_path(proj.id, "source_code.zip")
                if source_archive and source_archive.is_file():
                    for queued_run in queue_generated_project_validations(proj.id, workspace_id, source_archive):
                        if queued_run["status"] == "queued":
                            logger.info(
                                "Automatically queued %s validation %s for generated project %s",
                                queued_run["project_type"], queued_run["validation_id"], proj.id,
                            )
                        else:
                            logger.warning(
                                "Could not automatically queue %s validation for project %s: %s",
                                queued_run["project_type"], proj.id, queued_run["message"],
                            )
            # Persist final workflow summary into ProjectMemoryModel (PRD #14)
            final_summary = (previous_output or "")[:600].strip()
            if final_summary:
                db.add(ProjectMemoryModel(
                    workspace_id=workspace_id,
                    project_id=proj.id,
                    workflow_id=wf.id,
                    agent_role=jobs[-1].agent_role if jobs else "orchestrator",
                    memory_key=f"Workflow Outcome: {wf.description[:120]}",
                    memory_value=final_summary,
                ))
                db.commit()
        except Exception as p_err:
            logger.error("Failed to package project deliverables for workflow %s: %s", wf.id, p_err)

        try:
            ev = evaluate_workflow_quality(wf, jobs, db)
            logger.info("Quality evaluation persisted for workflow %s: overall=%.2f/10", wf.id, ev.overall_score)
        except Exception as q_err:
            logger.error("Quality evaluation failed for workflow %s: %s", wf.id, q_err)

        create_notification(
            db,
            title="Workflow Completed",
            message=f"'{wf.description[:60]}' finished successfully and deliverables are ready.",
            severity="success",
            workspace_id=workspace_id,
            workflow_id=wf.id,
        )
