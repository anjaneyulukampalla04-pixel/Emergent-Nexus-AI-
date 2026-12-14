"""
SQLAlchemy ORM models for Aether Intelligence.

Phase 1: TaskModel
Phase 2: WorkflowModel, AgentJobModel
Phase 3: ProjectModel, DeliverableModel, KnowledgeDocumentModel, AgentTraceModel
Phase 4: OrganizationModel, WorkspaceModel, UserModel, WorkspaceMemberModel,
         GovernancePolicyModel, AgentModelConfigModel, WorkflowCheckpointModel,
         AuditLogModel, NotificationModel, EncryptedSecretModel
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _gen_uuid() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Phase 1: Task (single-agent)
# ---------------------------------------------------------------------------
class TaskModel(Base):
    """
    Represents a single-agent AI task submitted by a user (Phase 1, tenant-scoped in Phase 4).
    """
    __tablename__ = "tasks"

    id           = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id = Column(String(36), nullable=False, default="default", index=True)
    created_by   = Column(String(36), nullable=True)
    description  = Column(Text, nullable=False)
    status            = Column(String(20), nullable=False, default="pending")
    result            = Column(Text, nullable=True)
    error             = Column(Text, nullable=True)
    active_provider   = Column(String(50), nullable=True)
    active_model      = Column(String(120), nullable=True)
    failover_status   = Column(String(50), nullable=True)   # primary_active | switching | fallback_active | recovered | all_unavailable
    failover_message  = Column(Text, nullable=True)
    created_at        = Column(DateTime, default=_utcnow)
    updated_at        = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    def __repr__(self) -> str:
        return f"<TaskModel(id={self.id!r}, status={self.status!r})>"


# ---------------------------------------------------------------------------
# Phase 2: Workflow (multi-agent orchestration)
# ---------------------------------------------------------------------------
class WorkflowModel(Base):
    """
    Represents a multi-agent workflow request.

    Lifecycle: pending → orchestrating → awaiting_approval → approved →
               running → completed | failed
    """
    __tablename__ = "workflows"

    id                = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id      = Column(String(36), nullable=False, default="default", index=True)
    created_by        = Column(String(36), nullable=True)
    description       = Column(Text, nullable=False)
    status            = Column(String(30), nullable=False, default="pending")
    orchestrator_plan = Column(Text, nullable=True)   # JSON: list of plan steps
    active_provider   = Column(String(50), nullable=True)
    active_model      = Column(String(120), nullable=True)
    failover_status   = Column(String(50), nullable=True)
    failover_message  = Column(Text, nullable=True)
    created_at        = Column(DateTime, default=_utcnow)
    updated_at        = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    # One workflow has many agent jobs
    jobs = relationship(
        "AgentJobModel",
        back_populates="workflow",
        order_by="AgentJobModel.step_order",
        cascade="all, delete-orphan",
    )
    # Workflow-scoped custom agent proposals (never added to global roster)
    custom_agents = relationship(
        "WorkflowCustomAgentModel",
        back_populates="workflow",
        order_by="WorkflowCustomAgentModel.step_order",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<WorkflowModel(id={self.id!r}, status={self.status!r})>"


class AgentJobModel(Base):
    """
    Represents a single agent's execution step within a workflow.

    Lifecycle: pending → running → completed | failed | skipped
    """
    __tablename__ = "agent_jobs"

    id                   = Column(String(36), primary_key=True, default=_gen_uuid)
    workflow_id          = Column(String(36), ForeignKey("workflows.id"), nullable=False)
    agent_role           = Column(String(50), nullable=False)
    display_name         = Column(String(100), nullable=False)
    step_order           = Column(Integer, nullable=False)
    status               = Column(String(20), nullable=False, default="pending")
    input_text           = Column(Text, nullable=True)    # task given to this agent
    output_text          = Column(Text, nullable=True)    # agent's response
    error                = Column(Text, nullable=True)
    tool_calls_log       = Column(Text, nullable=True)    # JSON list of tool calls
    uses_previous_output = Column(Boolean, default=False)
    is_custom_agent      = Column(Boolean, default=False)
    model_override       = Column(String(100), nullable=True)
    created_at           = Column(DateTime, default=_utcnow)
    updated_at           = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    workflow = relationship("WorkflowModel", back_populates="jobs")

    def __repr__(self) -> str:
        return f"<AgentJobModel(id={self.id!r}, role={self.agent_role!r}, status={self.status!r})>"


# ---------------------------------------------------------------------------
# Phase 3: Project (groups a workflow + its deliverables)
# ---------------------------------------------------------------------------
class ProjectModel(Base):
    """
    A named project that wraps a workflow and all its generated deliverables.

    One project is created per completed workflow run (Phase 3+).
    """
    __tablename__ = "projects"

    id           = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id = Column(String(36), nullable=False, default="default", index=True)
    created_by   = Column(String(36), nullable=True)
    name         = Column(String(200), nullable=False)
    description  = Column(Text, nullable=True)
    workflow_id  = Column(String(36), ForeignKey("workflows.id"), nullable=True)
    status       = Column(String(30), nullable=False, default="active")
    # Scenario tag: "dev", "business", "research", "agentops"
    scenario     = Column(String(50), nullable=True)
    created_at  = Column(DateTime, default=_utcnow)
    updated_at  = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    deliverables = relationship(
        "DeliverableModel",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="DeliverableModel.created_at",
    )
    knowledge_docs = relationship(
        "KnowledgeDocumentModel",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<ProjectModel(id={self.id!r}, name={self.name!r})>"


class DeliverableModel(Base):
    """
    Tracks a single generated artifact (file) for a project.

    The actual file lives on disk at deliverables/<project_id>/<filename>.
    """
    __tablename__ = "deliverables"

    id           = Column(String(36), primary_key=True, default=_gen_uuid)
    project_id   = Column(String(36), ForeignKey("projects.id"), nullable=False)
    filename     = Column(String(255), nullable=False)
    version_group = Column(String(255), nullable=True, index=True)
    version_number = Column(Integer, nullable=False, default=1, server_default="1")
    file_type    = Column(String(50), nullable=False)   # "pdf", "md", "zip", "json"
    mime_type    = Column(String(100), nullable=True)
    size_bytes   = Column(Integer, nullable=True)
    label        = Column(String(200), nullable=True)   # human-readable label
    agent_role   = Column(String(50), nullable=True)    # which agent produced it
    created_at   = Column(DateTime, default=_utcnow)

    project = relationship("ProjectModel", back_populates="deliverables")

    def __repr__(self) -> str:
        return f"<DeliverableModel(id={self.id!r}, filename={self.filename!r})>"


class KnowledgeDocumentModel(Base):
    """
    Tracks documents ingested into the Knowledge Hub for a project/workspace.

    The actual embedding vectors are stored in ChromaDB; this table
    provides a user-visible index.
    """
    __tablename__ = "knowledge_documents"

    id           = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id = Column(String(36), nullable=False, default="default", index=True)
    project_id   = Column(String(36), ForeignKey("projects.id"), nullable=True)
    source       = Column(String(500), nullable=False)   # filename or URL
    doc_type     = Column(String(50), nullable=False, default="text")  # "text", "pdf", "url"
    chunk_count  = Column(Integer, nullable=True)
    created_at   = Column(DateTime, default=_utcnow)

    project = relationship("ProjectModel", back_populates="knowledge_docs")

    def __repr__(self) -> str:
        return f"<KnowledgeDocumentModel(id={self.id!r}, source={self.source!r})>"


class AgentTraceModel(Base):
    """
    AgentOps execution trace — records every significant agent event.

    Covers: task assignment, tool calls, LLM calls, errors, retries,
    completion, token usage, model version, and estimated USD cost.
    """
    __tablename__ = "agent_traces"

    id                = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id      = Column(String(36), nullable=False, default="default", index=True)
    workflow_id       = Column(String(36), ForeignKey("workflows.id"), nullable=True)
    agent_job_id      = Column(String(36), ForeignKey("agent_jobs.id"), nullable=True)
    agent_role        = Column(String(50), nullable=True)
    event_type        = Column(String(50), nullable=False)
    event_data        = Column(Text, nullable=True)   # JSON: event-specific payload
    model_used        = Column(String(100), nullable=True)
    prompt_tokens     = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)
    estimated_cost_usd = Column(Float, nullable=True)
    latency_ms        = Column(Integer, nullable=True)
    created_at        = Column(DateTime, default=_utcnow)

    def __repr__(self) -> str:
        return f"<AgentTraceModel(id={self.id!r}, event={self.event_type!r})>"


# ---------------------------------------------------------------------------
# Phase 4: Enterprise Multi-Tenancy, RBAC, Governance, Checkpointing & Alerts
# ---------------------------------------------------------------------------
class OrganizationModel(Base):
    """Top-level enterprise organization containing workspaces and teams."""
    __tablename__ = "organizations"

    id         = Column(String(36), primary_key=True, default=_gen_uuid)
    name       = Column(String(200), nullable=False)
    slug       = Column(String(100), nullable=False, unique=True)
    sso_provider = Column(String(50), nullable=True)   # "oidc" | "saml" | None
    created_at = Column(DateTime, default=_utcnow)

    workspaces = relationship(
        "WorkspaceModel",
        back_populates="organization",
        cascade="all, delete-orphan",
    )


class WorkspaceModel(Base):
    """Tenant isolation boundary for projects, workflows, tasks, and knowledge."""
    __tablename__ = "workspaces"

    id              = Column(String(36), primary_key=True, default=_gen_uuid)
    organization_id = Column(String(36), ForeignKey("organizations.id"), nullable=True)
    name            = Column(String(200), nullable=False)
    slug            = Column(String(100), nullable=False, unique=True)
    description     = Column(Text, nullable=True)
    created_at      = Column(DateTime, default=_utcnow)

    organization = relationship("OrganizationModel", back_populates="workspaces")
    members = relationship(
        "WorkspaceMemberModel",
        back_populates="workspace",
        cascade="all, delete-orphan",
    )


class UserModel(Base):
    """Platform user account with hashed credentials and global role."""
    __tablename__ = "users"

    id            = Column(String(36), primary_key=True, default=_gen_uuid)
    email         = Column(String(255), nullable=False, unique=True, index=True)
    full_name     = Column(String(200), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role          = Column(String(30), nullable=False, default="editor")  # admin | editor | reader
    sso_subject   = Column(String(255), nullable=True, index=True, unique=True)
    is_active     = Column(Boolean, default=True)
    created_at    = Column(DateTime, default=_utcnow)

    memberships = relationship(
        "WorkspaceMemberModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class WorkspaceMemberModel(Base):
    """Maps users to workspaces with workspace-scoped RBAC roles."""
    __tablename__ = "workspace_members"

    id           = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id = Column(String(36), ForeignKey("workspaces.id"), nullable=False, index=True)
    user_id      = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    role         = Column(String(30), nullable=False, default="editor")  # admin | editor | reader
    invited_by   = Column(String(36), nullable=True)
    created_at   = Column(DateTime, default=_utcnow)

    workspace = relationship("WorkspaceModel", back_populates="members")
    user      = relationship("UserModel", back_populates="memberships")


class WorkspaceInvitationModel(Base):
    """One-time, expiring invitation for a user who has not created an account yet."""
    __tablename__ = "workspace_invitations"

    id           = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id = Column(String(36), ForeignKey("workspaces.id"), nullable=False, index=True)
    email        = Column(String(255), nullable=False, index=True)
    role         = Column(String(30), nullable=False)
    token_hash   = Column(String(64), nullable=False, unique=True, index=True)
    invited_by   = Column(String(36), nullable=True)
    expires_at   = Column(DateTime, nullable=False)
    accepted_at  = Column(DateTime, nullable=True)
    created_at   = Column(DateTime, default=_utcnow)


class SSOLoginTicketModel(Base):
    """Short-lived, one-time exchange codes for browser-based enterprise login."""
    __tablename__ = "sso_login_tickets"

    id           = Column(String(36), primary_key=True, default=_gen_uuid)
    code_hash    = Column(String(64), nullable=False, unique=True, index=True)
    user_id      = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    expires_at   = Column(DateTime, nullable=False)
    consumed_at  = Column(DateTime, nullable=True)
    created_at   = Column(DateTime, default=_utcnow)


class OIDCIdentityModel(Base):
    """One user may link distinct identities from multiple OIDC providers."""
    __tablename__ = "oidc_identities"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_oidc_identity_provider_subject"),)

    id         = Column(String(36), primary_key=True, default=_gen_uuid)
    user_id    = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider   = Column(String(40), nullable=False)
    subject    = Column(String(255), nullable=False)
    email      = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=_utcnow)


class GovernancePolicyModel(Base):
    """Workspace-level AI governance policies (approved models, rate limits, guardrails)."""
    __tablename__ = "governance_policies"

    id                      = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id            = Column(String(36), nullable=False, unique=True, index=True)
    approved_models_json    = Column(Text, nullable=False)  # JSON list of allowed model IDs
    rate_limit_per_minute   = Column(Integer, nullable=False, default=60)
    max_tokens_per_workflow = Column(Integer, nullable=False, default=50000)
    require_human_approval  = Column(Boolean, default=True)
    enable_output_guardrails = Column(Boolean, default=True)
    redact_pii_in_traces    = Column(Boolean, default=True)
    updated_at              = Column(DateTime, default=_utcnow, onupdate=_utcnow)


class AgentModelConfigModel(Base):
    """Model versioning & provider configuration per agent role ("Engineer's Choice")."""
    __tablename__ = "agent_model_configs"

    id            = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id  = Column(String(36), nullable=False, default="default", index=True)
    agent_role    = Column(String(50), nullable=False, index=True)
    provider      = Column(String(50), nullable=False, default="openai")  # openai | anthropic-compat | local
    model_name    = Column(String(100), nullable=False, default="gpt-4o-mini")
    model_version = Column(String(50), nullable=False, default="v1")
    temperature   = Column(Float, nullable=False, default=0.7)
    updated_by    = Column(String(36), nullable=True)
    updated_at    = Column(DateTime, default=_utcnow, onupdate=_utcnow)


class WorkflowCheckpointModel(Base):
    """Durable execution state snapshot enabling resume after interruption/failure."""
    __tablename__ = "workflow_checkpoints"

    id                  = Column(String(36), primary_key=True, default=_gen_uuid)
    workflow_id         = Column(String(36), ForeignKey("workflows.id"), nullable=False, index=True)
    last_completed_step = Column(Integer, nullable=False, default=0)
    context_snapshot    = Column(Text, nullable=True)     # JSON serialized context / previous output
    state_status        = Column(String(30), nullable=False, default="saved")
    created_at          = Column(DateTime, default=_utcnow)


class AuditLogModel(Base):
    """Immutable append-only audit log with SHA-256 hash chain for compliance."""
    __tablename__ = "audit_logs"

    id            = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id  = Column(String(36), nullable=False, default="default", index=True)
    user_id       = Column(String(36), nullable=True)
    user_email    = Column(String(255), nullable=True)
    action        = Column(String(100), nullable=False)   # e.g. "workflow.approve", "policy.update"
    resource_type = Column(String(50), nullable=False)
    resource_id   = Column(String(100), nullable=True)
    details       = Column(Text, nullable=True)           # Redacted JSON summary
    ip_address    = Column(String(64), nullable=True)
    prev_hash     = Column(String(64), nullable=False)
    record_hash   = Column(String(64), nullable=False)
    created_at    = Column(DateTime, default=_utcnow)


class NotificationModel(Base):
    """User/workspace alerts for workflow completion, failures, and approvals."""
    __tablename__ = "notifications"

    id           = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id = Column(String(36), nullable=False, default="default", index=True)
    user_id      = Column(String(36), nullable=True)
    title        = Column(String(200), nullable=False)
    message      = Column(Text, nullable=False)
    severity     = Column(String(20), nullable=False, default="info")  # info | success | warning | error
    workflow_id  = Column(String(36), nullable=True)
    is_read      = Column(Boolean, default=False)
    created_at   = Column(DateTime, default=_utcnow)


class EncryptedSecretModel(Base):
    """Encrypted-at-rest storage for workspace integration credentials."""
    __tablename__ = "encrypted_secrets"

    id              = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id    = Column(String(36), nullable=False, default="default", index=True)
    key_name        = Column(String(100), nullable=False)
    encrypted_value = Column(Text, nullable=False)
    created_by      = Column(String(36), nullable=True)
    created_at      = Column(DateTime, default=_utcnow)


# ---------------------------------------------------------------------------
# Capabilities #2-#6: BI Analytics, Automation, Security Scan, HR, Quality Eval
# ---------------------------------------------------------------------------
class DatasetAnalysisModel(Base):
    """Stores ingested dataset EDA, cleaning summary, trend forecast & anomaly results."""
    __tablename__ = "dataset_analyses"

    id                = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id      = Column(String(36), nullable=False, default="default", index=True)
    filename          = Column(String(255), nullable=False)
    row_count         = Column(Integer, nullable=False, default=0)
    column_count      = Column(Integer, nullable=False, default=0)
    summary_json      = Column(Text, nullable=False)
    report_project_id = Column(String(36), nullable=True)
    created_at        = Column(DateTime, default=_utcnow)


class AutomationRuleModel(Base):
    """Business process automation trigger & action configuration."""
    __tablename__ = "automation_rules"

    id                = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id      = Column(String(36), nullable=False, default="default", index=True)
    name              = Column(String(200), nullable=False)
    trigger_category  = Column(String(50), nullable=False, default="general")
    action_type       = Column(String(50), nullable=False, default="crm_update")  # crm_update | webhook | notify
    target_url        = Column(String(500), nullable=True)
    requires_approval = Column(Boolean, default=True)
    is_active         = Column(Boolean, default=True)
    created_at        = Column(DateTime, default=_utcnow)


class AutomationRunModel(Base):
    """Execution record for enquiry classification & human-gated process automation."""
    __tablename__ = "automation_runs"

    id                 = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id       = Column(String(36), nullable=False, default="default", index=True)
    rule_id            = Column(String(36), ForeignKey("automation_rules.id"), nullable=True)
    enquiry_text       = Column(Text, nullable=False)
    classification     = Column(String(50), nullable=False)
    priority           = Column(String(20), nullable=False, default="medium")
    status             = Column(String(30), nullable=False, default="awaiting_approval")
    action_result_json = Column(Text, nullable=True)
    approved_by        = Column(String(255), nullable=True)
    created_at         = Column(DateTime, default=_utcnow)


class SecurityScanModel(Base):
    """Static security & dependency risk assessment report for authorized code."""
    __tablename__ = "security_scans"

    id                = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id      = Column(String(36), nullable=False, default="default", index=True)
    target_name       = Column(String(255), nullable=False)
    risk_score        = Column(Integer, nullable=False, default=0)
    overall_severity  = Column(String(20), nullable=False, default="LOW")
    findings_json     = Column(Text, nullable=False)
    dependencies_json = Column(Text, nullable=True)
    report_project_id = Column(String(36), nullable=True)
    created_at        = Column(DateTime, default=_utcnow)


class CandidateEvaluationModel(Base):
    """Recruitment & HR resume comparison record with mandatory human-review workflow."""
    __tablename__ = "candidate_evaluations"

    id                       = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id             = Column(String(36), nullable=False, default="default", index=True)
    job_title                = Column(String(200), nullable=False)
    candidate_name           = Column(String(200), nullable=False)
    skills_json              = Column(Text, nullable=False)
    match_score              = Column(Float, nullable=False, default=0.0)
    interview_questions_json = Column(Text, nullable=False)
    report_json              = Column(Text, nullable=False)
    review_status            = Column(String(40), nullable=False, default="pending_human_review")
    reviewed_by              = Column(String(255), nullable=True)
    created_at               = Column(DateTime, default=_utcnow)


class QualityEvaluationModel(Base):
    """Multi-dimensional AI quality evaluation record for workflow outputs (PRD #11)."""
    __tablename__ = "quality_evaluations"

    id                 = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id       = Column(String(36), nullable=False, default="default", index=True)
    workflow_id        = Column(String(36), ForeignKey("workflows.id"), nullable=False, index=True)
    accuracy_score     = Column(Float, nullable=False)
    relevance_score    = Column(Float, nullable=False)
    completeness_score = Column(Float, nullable=False)
    task_success_score = Column(Float, nullable=False)
    validity_score     = Column(Float, nullable=False)
    overall_score      = Column(Float, nullable=False)
    evaluation_method  = Column(String(100), nullable=False)
    disclaimer         = Column(Text, nullable=False)
    details_json       = Column(Text, nullable=True)
    created_at         = Column(DateTime, default=_utcnow)


class ProjectMemoryModel(Base):
    """
    Persistent project & session memory across agent workflow runs (PRD #14).
    Stores reusable domain facts, decisions, and agent summaries scoped by workspace/project.
    """
    __tablename__ = "project_memories"

    id           = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id = Column(String(36), nullable=False, default="default", index=True)
    project_id   = Column(String(36), nullable=True, index=True)
    workflow_id  = Column(String(36), nullable=True)
    agent_role   = Column(String(50), nullable=True)
    memory_key   = Column(String(200), nullable=False)
    memory_value = Column(Text, nullable=False)
    created_at   = Column(DateTime, default=_utcnow)


# ---------------------------------------------------------------------------
# Multi-Provider LLM Configuration & Automatic Failover System
# ---------------------------------------------------------------------------
class LLMProviderConfigModel(Base):
    """
    Encrypted multi-provider LLM API key & priority configuration scoped per workspace.
    API keys are stored encrypted at rest via Fernet; raw keys are never exposed in responses.
    """
    __tablename__ = "llm_provider_configs"

    id                       = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id             = Column(String(36), nullable=False, default="default", index=True)
    config_name              = Column(String(150), nullable=False)
    provider                 = Column(String(50), nullable=False, index=True)  # openai | gemini | anthropic | openai_compatible
    model_name               = Column(String(120), nullable=False)
    base_url                 = Column(String(500), nullable=True)
    encrypted_api_key        = Column(Text, nullable=False)
    key_fingerprint          = Column(String(64), nullable=False)
    priority                 = Column(Integer, nullable=False, default=1)  # 1=Primary, 2=Secondary, 3=Tertiary...
    is_enabled               = Column(Boolean, nullable=False, default=True)
    supports_tools           = Column(Boolean, nullable=False, default=True)
    supports_structured_output = Column(Boolean, nullable=False, default=True)
    max_context_tokens       = Column(Integer, nullable=False, default=128000)
    health_status            = Column(String(30), nullable=False, default="unknown")  # healthy | degraded | cooldown | unhealthy | unknown
    consecutive_failures     = Column(Integer, nullable=False, default=0)
    cooldown_until           = Column(DateTime, nullable=True)
    success_count            = Column(Integer, nullable=False, default=0)
    failure_count            = Column(Integer, nullable=False, default=0)
    failover_count           = Column(Integer, nullable=False, default=0)
    last_success_at          = Column(DateTime, nullable=True)
    last_failure_at          = Column(DateTime, nullable=True)
    last_error_category      = Column(String(60), nullable=True)
    created_by               = Column(String(36), nullable=True)
    created_at               = Column(DateTime, default=_utcnow)
    updated_at               = Column(DateTime, default=_utcnow, onupdate=_utcnow)


class LLMFailoverEventModel(Base):
    """
    Audit & observability record of every LLM failure, retry, failover switch,
    recovery outcome, latency, token usage, and estimated cost.
    """
    __tablename__ = "llm_failover_events"

    id                   = Column(String(36), primary_key=True, default=_gen_uuid)
    workspace_id         = Column(String(36), nullable=False, default="default", index=True)
    task_id              = Column(String(36), nullable=True, index=True)
    workflow_id          = Column(String(36), nullable=True, index=True)
    execution_id         = Column(String(64), nullable=True)
    agent_role           = Column(String(50), nullable=True)
    original_provider    = Column(String(50), nullable=False)
    original_model       = Column(String(120), nullable=False)
    original_config_name = Column(String(150), nullable=True)
    fallback_provider    = Column(String(50), nullable=True)
    fallback_model       = Column(String(120), nullable=True)
    fallback_config_name = Column(String(150), nullable=True)
    failure_category     = Column(String(60), nullable=False)
    http_status          = Column(Integer, nullable=True)
    retry_attempt        = Column(Integer, nullable=False, default=0)
    recovery_outcome     = Column(String(40), nullable=False)  # recovered | retried_primary_recovered | exhausted | non_retryable
    latency_ms           = Column(Integer, nullable=False, default=0)
    prompt_tokens        = Column(Integer, nullable=False, default=0)
    completion_tokens    = Column(Integer, nullable=False, default=0)
    estimated_cost_usd   = Column(Float, nullable=False, default=0.0)
    error_summary        = Column(Text, nullable=True)
    created_at           = Column(DateTime, default=_utcnow)


class WorkflowCustomAgentModel(Base):
    """
    Workflow-scoped custom agent role proposed by Orchestrator when built-in roles
    do not cover a task gap. Strictly scoped to one workflow and requires human approval.
    """
    __tablename__ = "workflow_custom_agents"

    id                  = Column(String(36), primary_key=True, default=_gen_uuid)
    workflow_id         = Column(String(36), ForeignKey("workflows.id"), nullable=False, index=True)
    workspace_id        = Column(String(36), nullable=False, default="default", index=True)
    role_key            = Column(String(60), nullable=False)
    display_name        = Column(String(100), nullable=False)
    purpose             = Column(String(350), nullable=False)
    system_instructions = Column(Text, nullable=False)
    allowed_tools_json  = Column(Text, nullable=False, default="[]")
    rag_enabled         = Column(Boolean, nullable=False, default=False)
    step_order          = Column(Integer, nullable=False, default=1)
    approval_status     = Column(String(30), nullable=False, default="pending_approval")  # pending_approval | approved | rejected
    approved_by         = Column(String(255), nullable=True)
    approved_at         = Column(DateTime, nullable=True)
    created_at          = Column(DateTime, default=_utcnow)

    workflow = relationship("WorkflowModel", back_populates="custom_agents")

    @property
    def allowed_tools(self) -> list[str]:
        import json
        try:
            return json.loads(self.allowed_tools_json or "[]")
        except Exception:
            return []
