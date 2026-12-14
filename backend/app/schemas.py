"""
Pydantic schemas for Aether Intelligence API.

Phase 1: TaskCreate, TaskResponse, TaskListResponse
Phase 2: WorkflowCreate, AgentJobResponse, WorkflowResponse, WorkflowListResponse,
         OrchestratorPlanStepSchema, ApproveWorkflowResponse
Phase 3: ProjectCreate, ProjectResponse, ProjectListResponse,
         DeliverableResponse, KnowledgeDocCreate, KnowledgeDocResponse,
         AgentTraceResponse, AgentTraceListResponse,
         IngestDocumentResponse, QueryKnowledgeRequest, QueryKnowledgeResponse
"""

import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, field_validator


# ---------------------------------------------------------------------------
# Shared input sanitization
# ---------------------------------------------------------------------------
def _sanitize_text(value: str) -> str:
    """Strip HTML tags and normalize whitespace."""
    value = re.sub(r"<[^>]*>", "", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


# ---------------------------------------------------------------------------
# Phase 1: Task schemas
# ---------------------------------------------------------------------------
class TaskCreate(BaseModel):
    description: str

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: str) -> str:
        v = _sanitize_text(v)
        if len(v) < 1:
            raise ValueError("Description must not be empty after sanitization.")
        if len(v) > 5000:
            raise ValueError("Description must be at most 5000 characters.")
        return v


class TaskResponse(BaseModel):
    id: str
    description: str
    status: str
    result: Optional[str] = None
    error: Optional[str] = None
    active_provider: Optional[str] = None
    active_model: Optional[str] = None
    failover_status: Optional[str] = None
    failover_message: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class TaskListResponse(BaseModel):
    tasks: List[TaskResponse]
    total: int


# ---------------------------------------------------------------------------
# Phase 2: Workflow schemas
# ---------------------------------------------------------------------------
class WorkflowCreate(BaseModel):
    description: str

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: str) -> str:
        v = _sanitize_text(v)
        if len(v) < 1:
            raise ValueError("Description must not be empty.")
        if len(v) > 5000:
            raise ValueError("Description must be at most 5000 characters.")
        return v


class OrchestratorPlanStepSchema(BaseModel):
    """Serialized orchestrator plan step (embedded in WorkflowResponse)."""
    step: int
    agent_role: str
    task: str
    uses_previous_output: bool
    agent_type: str = "existing"  # existing | custom


class WorkflowCustomAgentResponse(BaseModel):
    """Validated workflow-scoped custom agent configuration."""
    id: str
    workflow_id: str
    role_key: str
    display_name: str
    purpose: str
    system_instructions: str
    allowed_tools: List[str] = []
    rag_enabled: bool = False
    step_order: int
    approval_status: str
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class RejectWorkflowRequest(BaseModel):
    reason: Optional[str] = None


class AgentJobResponse(BaseModel):
    id: str
    workflow_id: str
    agent_role: str
    display_name: str
    step_order: int
    status: str            # pending | running | completed | failed | skipped
    input_text: Optional[str] = None
    output_text: Optional[str] = None
    error: Optional[str] = None
    tool_calls_log: Optional[str] = None   # Raw JSON string from DB
    uses_previous_output: bool = False
    is_custom_agent: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

    @property
    def tool_calls(self) -> List[Dict[str, Any]]:
        """Parsed tool calls list (convenience accessor)."""
        import json
        if not self.tool_calls_log:
            return []
        try:
            return json.loads(self.tool_calls_log)
        except Exception:
            return []


class WorkflowResponse(BaseModel):
    id: str
    description: str
    status: str            # pending | orchestrating | awaiting_approval | approved | running | completed | failed
    orchestrator_plan: Optional[str] = None   # JSON string; frontend parses it
    active_provider: Optional[str] = None
    active_model: Optional[str] = None
    failover_status: Optional[str] = None
    failover_message: Optional[str] = None
    jobs: List[AgentJobResponse] = []
    custom_agents: List[WorkflowCustomAgentResponse] = []
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class WorkflowListResponse(BaseModel):
    workflows: List[WorkflowResponse]
    total: int


class ApproveWorkflowResponse(BaseModel):
    id: str
    status: str
    message: str


# ---------------------------------------------------------------------------
# Phase 3: Project schemas
# ---------------------------------------------------------------------------
class ProjectCreate(BaseModel):
    name: str
    description: Optional[str] = None
    workflow_id: Optional[str] = None
    scenario: Optional[str] = None  # "dev" | "business" | "research" | "agentops"

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = _sanitize_text(v)
        if len(v) < 1:
            raise ValueError("Project name must not be empty.")
        if len(v) > 200:
            raise ValueError("Project name must be at most 200 characters.")
        return v


class DeliverableResponse(BaseModel):
    id: str
    project_id: str
    filename: str
    version_group: Optional[str] = None
    version_number: int = 1
    file_type: str
    mime_type: Optional[str] = None
    size_bytes: Optional[int] = None
    label: Optional[str] = None
    agent_role: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class KnowledgeDocResponse(BaseModel):
    id: str
    project_id: Optional[str] = None
    source: str
    doc_type: str
    chunk_count: Optional[int] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class ProjectResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    workflow_id: Optional[str] = None
    status: str
    scenario: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    deliverables: List[DeliverableResponse] = []
    knowledge_docs: List[KnowledgeDocResponse] = []

    model_config = ConfigDict(from_attributes=True)


class ProjectListResponse(BaseModel):
    projects: List[ProjectResponse]
    total: int


# ---------------------------------------------------------------------------
# Phase 3: Knowledge Hub schemas
# ---------------------------------------------------------------------------
class IngestDocumentResponse(BaseModel):
    source: str
    chunk_count: int
    doc_type: str
    project_id: Optional[str] = None
    knowledge_doc_id: str


class QueryKnowledgeRequest(BaseModel):
    query: str
    n_results: int = 5
    project_id: Optional[str] = None

    @field_validator("query")
    @classmethod
    def validate_query(cls, v: str) -> str:
        v = _sanitize_text(v)
        if not v:
            raise ValueError("Query must not be empty.")
        return v


class QueryKnowledgeResponse(BaseModel):
    query: str
    context: str
    source_count: int


# ---------------------------------------------------------------------------
# Phase 3: AgentTrace schemas
# ---------------------------------------------------------------------------
class AgentTraceResponse(BaseModel):
    id: str
    workflow_id: Optional[str] = None
    agent_job_id: Optional[str] = None
    agent_role: Optional[str] = None
    event_type: str
    event_data: Optional[str] = None   # JSON string
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    latency_ms: Optional[int] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class AgentTraceListResponse(BaseModel):
    traces: List[AgentTraceResponse]
    total: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_latency_ms: int


# ---------------------------------------------------------------------------
# Phase 4: Auth, Multi-Tenancy, Governance, Audit, Notifications & Models
# ---------------------------------------------------------------------------
class UserRegisterRequest(BaseModel):
    email: str
    full_name: str
    password: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Invalid email address.")
        return v

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        if len(v) < 12:
            raise ValueError("Password must be at least 12 characters.")
        return v

class UserLoginRequest(BaseModel):
    email: str
    password: str


class UserResponse(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class OrganizationCreate(BaseModel):
    name: str
    slug: str
    sso_provider: Optional[str] = None


class OrganizationResponse(BaseModel):
    id: str
    name: str
    slug: str
    sso_provider: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class WorkspaceCreate(BaseModel):
    name: str
    slug: str
    description: Optional[str] = None
    organization_id: Optional[str] = None


class WorkspaceResponse(BaseModel):
    id: str
    organization_id: Optional[str] = None
    name: str
    slug: str
    description: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class WorkspaceInviteRequest(BaseModel):
    email: str
    role: str = "editor"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Invalid email address.")
        return v

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        if v not in ("admin", "editor", "reader"):
            raise ValueError("Role must be one of: admin, editor, reader.")
        return v


class WorkspaceInviteResponse(BaseModel):
    status: str
    email: str
    role: str
    invitation_url: Optional[str] = None
    expires_at: Optional[datetime] = None
    message: str
    email_delivery: Optional[str] = None


class AcceptWorkspaceInvitationRequest(BaseModel):
    token: str
    full_name: str
    password: str

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Full name is required.")
        return v

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        if len(v) < 12:
            raise ValueError("Password must be at least 12 characters.")
        return v


class SSOCodeExchangeRequest(BaseModel):
    code: str


class WorkspaceMemberResponse(BaseModel):
    id: str
    workspace_id: str
    user_id: str
    role: str
    user_email: Optional[str] = None
    user_name: Optional[str] = None
    created_at: Optional[datetime] = None


class GovernancePolicyUpdate(BaseModel):
    approved_models: Optional[List[str]] = None
    rate_limit_per_minute: Optional[int] = None
    max_tokens_per_workflow: Optional[int] = None
    require_human_approval: Optional[bool] = None
    enable_output_guardrails: Optional[bool] = None
    redact_pii_in_traces: Optional[bool] = None


class GovernancePolicyResponse(BaseModel):
    workspace_id: str
    approved_models: List[str]
    rate_limit_per_minute: int
    max_tokens_per_workflow: int
    require_human_approval: bool
    enable_output_guardrails: bool
    redact_pii_in_traces: bool


class AgentModelConfigUpsert(BaseModel):
    provider: str = "openai"
    model_name: str
    model_version: str = "v1"
    temperature: float = 0.7


class AgentModelConfigResponse(BaseModel):
    id: str
    workspace_id: str
    agent_role: str
    provider: str
    model_name: str
    model_version: str
    temperature: float
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class SecretCreateRequest(BaseModel):
    key_name: str
    value: str


class SecretMetadataResponse(BaseModel):
    id: str
    workspace_id: str
    key_name: str
    masked_preview: str
    created_at: Optional[datetime] = None


class AuditLogResponse(BaseModel):
    id: str
    workspace_id: str
    user_id: Optional[str] = None
    user_email: Optional[str] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    details: Optional[str] = None
    ip_address: Optional[str] = None
    prev_hash: str
    record_hash: str
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class NotificationResponse(BaseModel):
    id: str
    workspace_id: str
    title: str
    message: str
    severity: str
    workflow_id: Optional[str] = None
    is_read: bool
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
