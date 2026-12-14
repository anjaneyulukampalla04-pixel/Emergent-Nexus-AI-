import type { Task, TaskCreate, TaskListResponse } from '../types/task';
import type {
  Workflow,
  WorkflowCreate,
  WorkflowListResponse,
  ApproveWorkflowResponse,
  AgentConfigsResponse,
} from '../types/workflow';
import type {
  Project,
  KnowledgeDoc,
  AgentTrace,
  TraceMetrics,
  KnowledgeQueryResult,
  KnowledgeGraphData,
  WebSearchSource,
} from '../types/project';
import type {
  User,
  Organization,
  Workspace,
  WorkspaceMember,
  WorkspaceInviteResult,
  GovernancePolicy,
  AgentModelConfig,
  SecretMetadata,
  AuditLog,
  AuditVerifyResult,
  NotificationItem,
  CostAnalytics,
  QueueTelemetry,
  MarketplaceTemplate,
  BIReportData,
  AutomationRule,
  AutomationRun,
  SecurityScanReport,
  CandidateEvaluationItem,
  QualityEvaluationItem,
  CollaborationGraph,
  ProjectMemoryItem,
  LLMProviderConfig,
  LLMProviderCreatePayload,
  LLMProviderHealthSummary,
  LLMFailoverEvent,
  LLMUsageSummary,
} from '../types/enterprise';

const _viteEnv = (import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env;
const API_ORIGIN = (_viteEnv?.VITE_API_BASE_URL || '').replace(/\/$/, '');
const API_BASE = `${API_ORIGIN}/api/v1`;
const LLM_API_BASE = `${API_ORIGIN}/api/llm`;

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

function authHeaders(extra?: HeadersInit): Headers {
  const headers = new Headers(extra);
  const token = localStorage.getItem('aether_token');
  const workspaceId = localStorage.getItem('aether_workspace_id') || 'default';
  if (token) headers.set('Authorization', `Bearer ${token}`);
  headers.set('X-Workspace-ID', workspaceId);
  return headers;
}

async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
  return fetch(url, {
    ...init,
    headers: authHeaders(init.headers),
  });
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `Request failed with status ${res.status}`;
    try {
      const data = await res.json();
      if (typeof data?.detail === 'string') detail = data.detail;
      else if (Array.isArray(data?.detail) && data.detail[0]?.msg) detail = data.detail[0].msg;
    } catch { /* ignore */ }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

// ---- Phase 1: Tasks --------------------------------------------------------
export async function createTask(data: TaskCreate): Promise<Task> {
  return handleResponse<Task>(await apiFetch(`${API_BASE}/tasks`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  }));
}
export async function getTask(id: string): Promise<Task> {
  return handleResponse<Task>(await apiFetch(`${API_BASE}/tasks/${encodeURIComponent(id)}`));
}
export async function getTasks(skip = 0, limit = 20): Promise<TaskListResponse> {
  return handleResponse<TaskListResponse>(
    await apiFetch(`${API_BASE}/tasks?skip=${skip}&limit=${limit}`)
  );
}

// ---- Phase 2: Workflows ----------------------------------------------------
export async function createWorkflow(data: WorkflowCreate): Promise<Workflow> {
  return handleResponse<Workflow>(await apiFetch(`${API_BASE}/workflows`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  }));
}
export async function getWorkflow(id: string): Promise<Workflow> {
  return handleResponse<Workflow>(await apiFetch(`${API_BASE}/workflows/${encodeURIComponent(id)}`));
}
export async function getWorkflows(skip = 0, limit = 20): Promise<WorkflowListResponse> {
  return handleResponse<WorkflowListResponse>(
    await apiFetch(`${API_BASE}/workflows?skip=${skip}&limit=${limit}`)
  );
}
export async function approveWorkflow(id: string): Promise<ApproveWorkflowResponse> {
  return handleResponse<ApproveWorkflowResponse>(
    await apiFetch(`${API_BASE}/workflows/${encodeURIComponent(id)}/approve`, { method: 'POST' })
  );
}
export async function rejectWorkflow(id: string, reason?: string): Promise<ApproveWorkflowResponse> {
  return handleResponse<ApproveWorkflowResponse>(
    await apiFetch(`${API_BASE}/workflows/${encodeURIComponent(id)}/reject`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason: reason || null }),
    })
  );
}
export async function resumeWorkflow(id: string): Promise<ApproveWorkflowResponse> {
  return handleResponse<ApproveWorkflowResponse>(
    await apiFetch(`${API_BASE}/workflows/${encodeURIComponent(id)}/resume`, { method: 'POST' })
  );
}
export async function getAgentConfigs(): Promise<AgentConfigsResponse> {
  return handleResponse<AgentConfigsResponse>(await apiFetch(`${API_BASE}/workflows/agents/config`));
}
export async function getHealth(): Promise<{ status: string }> {
  return handleResponse<{ status: string }>(await fetch(`${API_ORIGIN}/health`));
}

// ---- Phase 3: Projects & Deliverables ---------------------------------------
export interface ProjectListResponse {
  projects: Project[];
  total: number;
}

export async function getProjects(skip = 0, limit = 20, scenario?: string): Promise<ProjectListResponse> {
  let url = `${API_BASE}/projects?skip=${skip}&limit=${limit}`;
  if (scenario) url += `&scenario=${encodeURIComponent(scenario)}`;
  return handleResponse<ProjectListResponse>(await apiFetch(url));
}

export async function getProject(id: string): Promise<Project> {
  return handleResponse<Project>(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(id)}`));
}

export function getDeliverableDownloadUrl(projectId: string, filename: string): string {
  return `${API_BASE}/projects/${encodeURIComponent(projectId)}/deliverables/${encodeURIComponent(filename)}`;
}

export async function uploadDeliverableVersion(projectId: string, filename: string, file: File): Promise<{ filename: string; version_group: string; version_number: number }> {
  const form = new FormData();
  form.append('file', file);
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/deliverables/${encodeURIComponent(filename)}/versions`, {
    method: 'POST', body: form,
  }));
}

export async function downloadDeliverable(projectId: string, filename: string): Promise<Blob> {
  const res = await apiFetch(getDeliverableDownloadUrl(projectId, filename));
  if (!res.ok) throw new ApiError(res.status, `Could not download ${filename}`);
  return res.blob();
}

export async function exportProjectDeliverables(projectId: string): Promise<Blob> {
  const res = await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/export.zip`);
  if (!res.ok) throw new ApiError(res.status, 'Could not export project deliverables');
  return res.blob();
}

export interface ProjectValidationResult {
  validation_id: string;
  project_id: string;
  status: 'queued' | 'running' | 'passed' | 'failed' | 'incomplete' | 'unsupported';
  project_type?: string;
  source_filename?: string;
  scope?: string;
  source_files_checked?: number;
  syntax?: { status: string; files_checked: number; errors: Array<{ file: string; line?: number; message: string }> };
  tests?: { status: string; exit_code?: number | null; output?: string };
  typecheck?: { status: string; exit_code?: number | null; output?: string };
  build?: { status: string; exit_code?: number | null; output?: string };
  message?: string;
  repair_proposal_id?: string;
  created_at?: string;
  completed_at?: string;
}

export interface ValidationRepairProposal {
  proposal_id: string;
  project_id: string;
  validation_id: string;
  project_type: 'python' | 'vite' | string;
  status: 'awaiting_approval' | string;
  summary: string;
  changes: Array<{ path: string; diff: string }>;
  created_at: string;
}

export async function startPythonValidation(projectId: string): Promise<{ validation_id: string; status: string; project_type: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/validate-python`, { method: 'POST' }));
}

export async function getProjectValidation(projectId: string, validationId: string): Promise<ProjectValidationResult> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/validation/${encodeURIComponent(validationId)}`));
}

export async function getProjectValidations(projectId: string): Promise<{ validations: ProjectValidationResult[] }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/validations`));
}

export async function startViteValidation(projectId: string): Promise<{ validation_id: string; status: string; project_type: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/validate-vite`, { method: 'POST' }));
}

export async function startNodeValidation(projectId: string): Promise<{ validation_id: string; status: string; project_type: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/validate-node`, { method: 'POST' }));
}

export async function startGoValidation(projectId: string): Promise<{ validation_id: string; status: string; project_type: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/validate-go`, { method: 'POST' }));
}

export async function startJavaValidation(projectId: string): Promise<{ validation_id: string; status: string; project_type: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/validate-java`, { method: 'POST' }));
}

export async function startDotnetValidation(projectId: string): Promise<{ validation_id: string; status: string; project_type: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/validate-dotnet`, { method: 'POST' }));
}

export async function createValidationRepairProposal(projectId: string, validationId: string): Promise<ValidationRepairProposal> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/validation/${encodeURIComponent(validationId)}/repair-proposals`, { method: 'POST' }));
}

export async function getValidationRepairProposals(projectId: string): Promise<{ proposals: ValidationRepairProposal[] }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/repair-proposals`));
}

export async function approveValidationRepairProposal(projectId: string, proposalId: string): Promise<{ validation_id: string; status: string; project_type: string; candidate_filename: string; proposal_id: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/repair-proposals/${encodeURIComponent(proposalId)}/approve`, { method: 'POST' }));
}

export async function rejectValidationRepairProposal(projectId: string, proposalId: string): Promise<{ proposal_id: string; status: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/repair-proposals/${encodeURIComponent(proposalId)}/reject`, { method: 'POST' }));
}

// ---- Phase 3: Knowledge Hub -------------------------------------------------
export async function ingestTextDocument(
  content: string,
  source: string,
  docType = 'text',
  projectId?: string
): Promise<{ source: string; chunk_count: number; knowledge_doc_id: string }> {
  return handleResponse(
    await apiFetch(`${API_BASE}/knowledge/ingest`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content, source, doc_type: docType, project_id: projectId }),
    })
  );
}

export async function uploadDocumentFile(
  file: File,
  projectId?: string
): Promise<{ source: string; chunk_count: number; knowledge_doc_id: string }> {
  const formData = new FormData();
  formData.append('file', file);
  if (projectId) formData.append('project_id', projectId);

  return handleResponse(
    await apiFetch(`${API_BASE}/knowledge/upload`, {
      method: 'POST',
      body: formData,
    })
  );
}

export async function queryKnowledge(
  query: string,
  nResults = 5,
  projectId?: string
): Promise<KnowledgeQueryResult> {
  return handleResponse<KnowledgeQueryResult>(
    await apiFetch(`${API_BASE}/knowledge/query`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, n_results: nResults, project_id: projectId }),
    })
  );
}

export async function getKnowledgeDocuments(projectId?: string): Promise<KnowledgeDoc[]> {
  let url = `${API_BASE}/knowledge/documents`;
  if (projectId) url += `?project_id=${encodeURIComponent(projectId)}`;
  return handleResponse<KnowledgeDoc[]>(await apiFetch(url));
}

export async function deleteKnowledgeDocument(source: string): Promise<{ message: string; chunks_deleted: number }> {
  return handleResponse(
    await apiFetch(`${API_BASE}/knowledge/documents/${encodeURIComponent(source)}`, {
      method: 'DELETE',
    })
  );
}

export async function getKnowledgeGraph(): Promise<KnowledgeGraphData> {
  return handleResponse<KnowledgeGraphData>(await apiFetch(`${API_BASE}/knowledge/graph`));
}

export async function runWebSearch(
  query: string,
  maxResults = 4
): Promise<{ query: string; sources: WebSearchSource[]; total: number }> {
  return handleResponse(
    await apiFetch(`${API_BASE}/knowledge/web-search`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, max_results: maxResults }),
    })
  );
}

// ---- Phase 3: AgentOps Traces -----------------------------------------------
export interface AgentTraceListResponse {
  traces: AgentTrace[];
  total: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_latency_ms: number;
}

export async function getTraces(
  workflowId?: string,
  agentRole?: string,
  eventType?: string,
  skip = 0,
  limit = 50
): Promise<AgentTraceListResponse> {
  let url = `${API_BASE}/traces?skip=${skip}&limit=${limit}`;
  if (workflowId) url += `&workflow_id=${encodeURIComponent(workflowId)}`;
  if (agentRole) url += `&agent_role=${encodeURIComponent(agentRole)}`;
  if (eventType) url += `&event_type=${encodeURIComponent(eventType)}`;
  return handleResponse<AgentTraceListResponse>(await apiFetch(url));
}

export async function getTraceMetrics(workflowId?: string): Promise<TraceMetrics> {
  let url = `${API_BASE}/traces/metrics`;
  if (workflowId) url += `?workflow_id=${encodeURIComponent(workflowId)}`;
  return handleResponse<TraceMetrics>(await apiFetch(url));
}

// ---- Phase 4: Auth & SSO ----------------------------------------------------
export async function registerUser(payload: {
  email: string;
  full_name: string;
  password: string;
}): Promise<{ access_token: string; user: User }> {
  return handleResponse(
    await apiFetch(`${API_BASE}/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function acceptWorkspaceInvitation(payload: {
  token: string;
  full_name: string;
  password: string;
}): Promise<{ access_token: string; user: User }> {
  return handleResponse(
    await apiFetch(`${API_BASE}/auth/accept-invite`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function loginUser(payload: {
  email: string;
  password: string;
}): Promise<{ access_token: string; user: User }> {
  return handleResponse(
    await apiFetch(`${API_BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function getMe(): Promise<User> {
  return handleResponse<User>(await apiFetch(`${API_BASE}/auth/me`));
}

export async function getSsoProviders(): Promise<{
  require_auth: boolean;
  providers: Array<{ type: string; name: string; configured: boolean; login_url?: string | null; issuer_url?: string | null }>;
}> {
  return handleResponse(await apiFetch(`${API_BASE}/auth/sso/providers`));
}

export async function startSsoIdentityLink(provider: string): Promise<{ authorization_url: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/auth/sso/${encodeURIComponent(provider)}/link/start`, {
    method: 'POST',
  }));
}

export async function exchangeSsoCode(code: string): Promise<{ access_token: string; user: User }> {
  return handleResponse(await apiFetch(`${API_BASE}/auth/sso/exchange`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
  }));
}

// ---- Phase 4: Organizations, Workspaces & Members ---------------------------
export async function getOrgs(): Promise<Organization[]> {
  return handleResponse<Organization[]>(await apiFetch(`${API_BASE}/workspaces/orgs`));
}

export async function createOrg(payload: { name: string; slug: string; sso_provider?: string }): Promise<Organization> {
  return handleResponse<Organization>(
    await apiFetch(`${API_BASE}/workspaces/orgs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function getWorkspaces(): Promise<Workspace[]> {
  return handleResponse<Workspace[]>(await apiFetch(`${API_BASE}/workspaces`));
}

export async function createWorkspace(payload: {
  name: string;
  slug: string;
  description?: string;
  organization_id?: string;
}): Promise<Workspace> {
  return handleResponse<Workspace>(
    await apiFetch(`${API_BASE}/workspaces`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function getWorkspaceMembers(workspaceId: string): Promise<WorkspaceMember[]> {
  return handleResponse<WorkspaceMember[]>(
    await apiFetch(`${API_BASE}/workspaces/${encodeURIComponent(workspaceId)}/members`)
  );
}

export async function inviteWorkspaceMember(
  workspaceId: string,
  payload: { email: string; role: string }
): Promise<WorkspaceInviteResult> {
  return handleResponse<WorkspaceInviteResult>(
    await apiFetch(`${API_BASE}/workspaces/${encodeURIComponent(workspaceId)}/invite`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

// ---- Phase 4: Governance, Model Versioning, Secrets, Audit & Marketplace ----
export async function getGovernancePolicy(): Promise<GovernancePolicy> {
  return handleResponse<GovernancePolicy>(await apiFetch(`${API_BASE}/governance/policy`));
}

export async function updateGovernancePolicy(payload: Partial<GovernancePolicy>): Promise<GovernancePolicy> {
  return handleResponse<GovernancePolicy>(
    await apiFetch(`${API_BASE}/governance/policy`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function getAgentModels(): Promise<AgentModelConfig[]> {
  return handleResponse<AgentModelConfig[]>(await apiFetch(`${API_BASE}/governance/models`));
}

export async function setAgentModel(
  role: string,
  payload: { provider: string; model_name: string; model_version: string; temperature: number }
): Promise<AgentModelConfig> {
  return handleResponse<AgentModelConfig>(
    await apiFetch(`${API_BASE}/governance/models/${encodeURIComponent(role)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function getSecrets(): Promise<SecretMetadata[]> {
  return handleResponse<SecretMetadata[]>(await apiFetch(`${API_BASE}/governance/secrets`));
}

export async function storeSecret(key_name: string, value: string): Promise<SecretMetadata> {
  return handleResponse<SecretMetadata>(
    await apiFetch(`${API_BASE}/governance/secrets`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key_name, value }),
    })
  );
}

export async function getAuditLogs(limit = 50): Promise<AuditLog[]> {
  return handleResponse<AuditLog[]>(await apiFetch(`${API_BASE}/governance/audit?limit=${limit}`));
}

export async function verifyAuditChain(): Promise<AuditVerifyResult> {
  return handleResponse<AuditVerifyResult>(await apiFetch(`${API_BASE}/governance/audit/verify`));
}

export async function getMarketplaceTemplates(): Promise<{ templates: MarketplaceTemplate[]; total: number }> {
  return handleResponse(await apiFetch(`${API_BASE}/governance/marketplace`));
}

// ---- Phase 4: Ops Notifications, Cost Analytics & Queue ---------------------
export async function getNotifications(unreadOnly = false): Promise<NotificationItem[]> {
  return handleResponse<NotificationItem[]>(
    await apiFetch(`${API_BASE}/ops/notifications?unread_only=${unreadOnly}`)
  );
}

export async function markNotificationRead(id: string): Promise<NotificationItem> {
  return handleResponse<NotificationItem>(
    await apiFetch(`${API_BASE}/ops/notifications/${encodeURIComponent(id)}/read`, { method: 'POST' })
  );
}

export async function markAllNotificationsRead(): Promise<{ marked_read: number }> {
  return handleResponse(await apiFetch(`${API_BASE}/ops/notifications/read-all`, { method: 'POST' }));
}

export async function getCostAnalytics(): Promise<CostAnalytics> {
  return handleResponse<CostAnalytics>(await apiFetch(`${API_BASE}/ops/cost-analytics`));
}

export async function getQueueTelemetry(): Promise<QueueTelemetry> {
  return handleResponse<QueueTelemetry>(await apiFetch(`${API_BASE}/ops/queue`));
}

// ---- Capabilities #2-#6: BI, Automation, Security Scan, HR, Quality Eval ----
export async function uploadDatasetBI(file: File): Promise<{ id: string; project_id: string; report: BIReportData }> {
  const fd = new FormData();
  fd.append('file', file);
  return handleResponse(await apiFetch(`${API_BASE}/analytics/upload`, { method: 'POST', body: fd }));
}

export async function listBIAnalyses(): Promise<Array<{ id: string; filename: string; row_count: number; column_count: number; project_id: string; created_at: string }>> {
  return handleResponse(await apiFetch(`${API_BASE}/analytics/analyses`));
}

export async function getBIAnalysis(id: string): Promise<{ id: string; project_id: string; report: BIReportData }> {
  return handleResponse(await apiFetch(`${API_BASE}/analytics/analyses/${encodeURIComponent(id)}`));
}

export async function listAutomationRules(): Promise<AutomationRule[]> {
  return handleResponse(await apiFetch(`${API_BASE}/automation/rules`));
}

export async function createAutomationRule(payload: {
  name: string;
  trigger_category: string;
  action_type: string;
  target_url?: string;
  requires_approval: boolean;
}): Promise<AutomationRule> {
  return handleResponse(
    await apiFetch(`${API_BASE}/automation/rules`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function classifyAndTriggerAutomation(payload: {
  enquiry_text: string;
  require_human_approval?: boolean;
}): Promise<{ id: string; classification: string; priority: string; recommended_action: string; status: string }> {
  return handleResponse(
    await apiFetch(`${API_BASE}/automation/classify-and-trigger`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function approveAutomationRun(runId: string): Promise<{ id: string; status: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/automation/runs/${encodeURIComponent(runId)}/approve`, { method: 'POST' }));
}

export async function rejectAutomationRun(runId: string): Promise<{ id: string; status: string }> {
  return handleResponse(await apiFetch(`${API_BASE}/automation/runs/${encodeURIComponent(runId)}/reject`, { method: 'POST' }));
}

export async function listAutomationRuns(): Promise<AutomationRun[]> {
  return handleResponse(await apiFetch(`${API_BASE}/automation/runs`));
}

export async function scanAuthorizedCode(payload: {
  target_name: string;
  code: string;
  dependencies_text?: string;
  authorized_confirmed: boolean;
}): Promise<SecurityScanReport> {
  return handleResponse(
    await apiFetch(`${API_BASE}/security/scan-code`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function listSecurityScans(): Promise<Array<{ id: string; target_name: string; risk_score: number; overall_severity: string; findings: SecurityScanReport['report']['findings']; project_id?: string }>> {
  return handleResponse(await apiFetch(`${API_BASE}/security/scans`));
}

export async function evaluateCandidate(formData: FormData): Promise<{ id: string; review_status: string; report: CandidateEvaluationItem['report'] }> {
  return handleResponse(await apiFetch(`${API_BASE}/hr/evaluate-candidate`, { method: 'POST', body: formData }));
}

export async function listCandidateEvaluations(): Promise<CandidateEvaluationItem[]> {
  return handleResponse(await apiFetch(`${API_BASE}/hr/evaluations`));
}

export async function submitHRDecision(
  evaluationId: string,
  decision: 'shortlisted_by_human' | 'rejected_by_human',
  reviewer_notes?: string
): Promise<{ id: string; review_status: string; reviewed_by: string }> {
  return handleResponse(
    await apiFetch(`${API_BASE}/hr/evaluations/${encodeURIComponent(evaluationId)}/human-decision`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ decision, reviewer_notes }),
    })
  );
}

export async function listQualityEvaluations(workflowId?: string): Promise<QualityEvaluationItem[]> {
  let url = `${API_BASE}/traces/evaluations`;
  if (workflowId) url += `?workflow_id=${encodeURIComponent(workflowId)}`;
  return handleResponse(await apiFetch(url));
}

// ---- Capabilities #7 & #8: Collaboration Graph & Persistent Project Memory ---
export async function getWorkflowCollaboration(workflowId: string): Promise<CollaborationGraph> {
  return handleResponse<CollaborationGraph>(
    await apiFetch(`${API_BASE}/workflows/${encodeURIComponent(workflowId)}/collaboration`)
  );
}

export async function listProjectMemories(projectId?: string): Promise<ProjectMemoryItem[]> {
  let url = `${API_BASE}/knowledge/memory`;
  if (projectId) url += `?project_id=${encodeURIComponent(projectId)}`;
  return handleResponse(await apiFetch(url));
}

export async function addProjectMemory(payload: {
  memory_key: string;
  memory_value: string;
  project_id?: string;
}): Promise<ProjectMemoryItem> {
  return handleResponse(
    await apiFetch(`${API_BASE}/knowledge/memory`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function deleteProjectMemory(memoryId: string): Promise<{ deleted: string }> {
  return handleResponse(
    await apiFetch(`${API_BASE}/knowledge/memory/${encodeURIComponent(memoryId)}`, {
      method: 'DELETE',
    })
  );
}

// ---- Multi-Provider LLM Management & Automatic Failover -------------------
export async function listLLMProviders(): Promise<LLMProviderConfig[]> {
  return handleResponse(await apiFetch(`${LLM_API_BASE}/providers`));
}

export async function createLLMProvider(payload: LLMProviderCreatePayload): Promise<LLMProviderConfig> {
  return handleResponse(
    await apiFetch(`${LLM_API_BASE}/providers`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function updateLLMProvider(
  providerId: string,
  payload: Partial<LLMProviderCreatePayload>
): Promise<LLMProviderConfig> {
  return handleResponse(
    await apiFetch(`${LLM_API_BASE}/providers/${encodeURIComponent(providerId)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  );
}

export async function deleteLLMProvider(providerId: string): Promise<{ deleted: string }> {
  return handleResponse(
    await apiFetch(`${LLM_API_BASE}/providers/${encodeURIComponent(providerId)}`, {
      method: 'DELETE',
    })
  );
}

export async function testLLMProvider(providerId: string): Promise<{
  id: string;
  ok: boolean;
  health_status: string;
  latency_ms?: number;
  failure_category?: string;
  message: string;
}> {
  return handleResponse(
    await apiFetch(`${LLM_API_BASE}/providers/${encodeURIComponent(providerId)}/test`, {
      method: 'POST',
    })
  );
}

export async function getLLMProvidersHealth(): Promise<LLMProviderHealthSummary> {
  return handleResponse(await apiFetch(`${LLM_API_BASE}/providers/health`));
}

export async function getLLMFailoverHistory(limit = 50): Promise<LLMFailoverEvent[]> {
  return handleResponse(await apiFetch(`${LLM_API_BASE}/failover/history?limit=${limit}`));
}

export async function getLLMUsage(): Promise<LLMUsageSummary> {
  return handleResponse(await apiFetch(`${LLM_API_BASE}/usage`));
}
