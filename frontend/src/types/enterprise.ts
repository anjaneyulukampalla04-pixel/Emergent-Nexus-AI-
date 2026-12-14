/**
 * Phase 4 TypeScript interfaces: Auth, Workspaces, RBAC, Governance,
 * Model Versioning, Secrets, Audit Logs, Notifications, Cost Analytics, Marketplace.
 */

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: 'admin' | 'editor' | 'reader' | string;
  is_active: boolean;
  created_at?: string;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  sso_provider?: string | null;
  created_at?: string;
}

export interface Workspace {
  id: string;
  organization_id?: string | null;
  name: string;
  slug: string;
  description?: string | null;
  created_at?: string;
}

export interface WorkspaceMember {
  id: string;
  workspace_id: string;
  user_id: string;
  role: 'admin' | 'editor' | 'reader' | string;
  user_email?: string;
  user_name?: string;
  created_at?: string;
}

export interface WorkspaceInviteResult {
  status: string;
  email: string;
  role: string;
  invitation_url?: string | null;
  expires_at?: string | null;
  message: string;
  email_delivery?: 'sent' | 'not_configured' | 'failed' | string;
}

export interface GovernancePolicy {
  workspace_id: string;
  approved_models: string[];
  rate_limit_per_minute: number;
  max_tokens_per_workflow: number;
  require_human_approval: boolean;
  enable_output_guardrails: boolean;
  redact_pii_in_traces: boolean;
}

export interface AgentModelConfig {
  id: string;
  workspace_id: string;
  agent_role: string;
  provider: string;
  model_name: string;
  model_version: string;
  temperature: number;
  updated_at?: string;
}

export interface SecretMetadata {
  id: string;
  workspace_id: string;
  key_name: string;
  masked_preview: string;
  created_at?: string;
}

export interface AuditLog {
  id: string;
  workspace_id: string;
  user_id?: string;
  user_email?: string;
  action: string;
  resource_type: string;
  resource_id?: string;
  details?: string;
  ip_address?: string;
  prev_hash: string;
  record_hash: string;
  created_at: string;
}

export interface AuditVerifyResult {
  valid: boolean;
  checked_records: number;
  broken_at_id?: string | null;
}

export interface NotificationItem {
  id: string;
  workspace_id: string;
  title: string;
  message: string;
  severity: 'info' | 'success' | 'warning' | 'error' | string;
  workflow_id?: string;
  is_read: boolean;
  created_at: string;
}

export interface CostAnalytics {
  workspace_id: string;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_tokens: number;
  total_estimated_cost_usd: number;
  by_model: Array<{
    model: string;
    prompt_tokens: number;
    completion_tokens: number;
    estimated_cost_usd: number;
  }>;
  by_agent_role: Array<{
    agent_role: string;
    completed_runs: number;
    estimated_cost_usd: number;
    avg_latency_ms: number;
  }>;
}

export interface QueueTelemetry {
  backend: string;
  broker_connected: boolean;
  worker_concurrency: number;
  queue_depth: number;
  dispatched_total: number;
  completed_total: number;
  failed_total: number;
}

export interface MarketplaceTemplate {
  id: string;
  role: string;
  name: string;
  emoji: string;
  track: string;
  description: string;
  tools: string[];
  rag_enabled: boolean;
  default_model: string;
  verified: boolean;
}

// ---- Capabilities #2-#6 Interfaces -----------------------------------------
export interface BIReportData {
  filename: string;
  original_shape: { rows: number; columns: number };
  cleaned_shape: { rows: number; columns: number };
  missing_values_before: number;
  cleaning_log: string[];
  numeric_columns: string[];
  categorical_columns: string[];
  statistics: Record<string, { count: number; mean: number; std: number; min: number; median: number; max: number; sum: number }>;
  correlations: Array<{ col_a: string; col_b: string; pearson_r: number }>;
  forecast: {
    target_column?: string;
    trend_direction?: string;
    slope_per_period?: number;
    next_3_periods?: number[];
  };
  chart_series: {
    label_column?: string;
    value_column?: string;
    labels?: string[];
    values?: number[];
    forecast_labels?: string[];
    forecast_values?: number[];
  };
  anomalies: Array<{ row_index: number; column: string; value: number; z_score: number; reason: string }>;
  recommendations: string[];
}

export interface AutomationRule {
  id: string;
  name: string;
  trigger_category: string;
  action_type: string;
  target_url?: string;
  requires_approval: boolean;
  is_active: boolean;
}

export interface AutomationRun {
  id: string;
  enquiry_text: string;
  classification: string;
  priority: string;
  status: string;
  approved_by?: string;
  action_result: Record<string, unknown>;
  created_at?: string;
}

export interface SecurityFinding {
  rule_id: string;
  title: string;
  severity: string;
  line: number;
  snippet: string;
  recommended_fix: string;
}

export interface SecurityScanReport {
  id: string;
  project_id?: string;
  report: {
    target_name: string;
    risk_score: number;
    overall_severity: string;
    findings_count: number;
    findings: SecurityFinding[];
    dependencies: Array<{ package: string; severity: string; status: string; recommended_fix: string }>;
    validation_summary: string;
  };
}

export interface CandidateEvaluationItem {
  id: string;
  job_title: string;
  candidate_name: string;
  match_score: number;
  review_status: string;
  reviewed_by?: string;
  report: {
    candidate_name: string;
    job_title: string;
    years_experience_mentioned: number;
    extracted_skills: string[];
    matched_required_skills: string[];
    missing_required_skills: string[];
    match_score: number;
    human_review_required: boolean;
    recommended_next_step: string;
    interview_questions: string[];
    governance_disclaimer: string;
  };
}

export interface QualityEvaluationItem {
  id: string;
  workflow_id: string;
  accuracy_score: number;
  relevance_score: number;
  completeness_score: number;
  task_success_score: number;
  validity_score: number;
  overall_score: number;
  evaluation_method: string;
  disclaimer: string;
  created_at?: string;
}

// ---- Capabilities #7 & #8 Interfaces ---------------------------------------
export interface CollaborationNode {
  id: string;
  label: string;
  role: string;
  emoji: string;
  status: string;
  step_order: number;
  task: string;
  tokens: number;
  latency_ms: number;
}

export interface CollaborationEdge {
  source: string;
  target: string;
  label: string;
  active: boolean;
}

export interface CollaborationGraph {
  workflow_id: string;
  workflow_status: string;
  nodes: CollaborationNode[];
  edges: CollaborationEdge[];
  communication_events: Array<{
    id: string;
    agent_role?: string;
    event_type: string;
    model_used?: string;
    latency_ms?: number;
    details?: Record<string, unknown>;
    timestamp: string;
  }>;
}

export interface ProjectMemoryItem {
  id: string;
  workspace_id: string;
  project_id?: string;
  workflow_id?: string;
  agent_role?: string;
  memory_key: string;
  memory_value: string;
  created_at: string;
}

// ---- Multi-Provider LLM & Failover System Interfaces -----------------------
export type LLMProviderType = 'openai' | 'gemini' | 'anthropic' | 'openai_compatible';

export interface LLMProviderConfig {
  id: string;
  workspace_id: string;
  config_name: string;
  provider: LLMProviderType;
  model_name: string;
  base_url?: string | null;
  masked_key: string;
  source?: 'environment' | 'workspace' | string;
  priority: number;
  is_enabled: boolean;
  supports_tools: boolean;
  supports_structured_output: boolean;
  max_context_tokens: number;
  health_status: 'healthy' | 'degraded' | 'cooldown' | 'unhealthy' | 'unknown';
  consecutive_failures: number;
  cooldown_until?: string | null;
  success_count: number;
  failure_count: number;
  failover_count: number;
  last_success_at?: string | null;
  last_failure_at?: string | null;
  last_error_category?: string | null;
  created_at?: string;
}

export interface LLMProviderCreatePayload {
  config_name: string;
  provider: LLMProviderType;
  model_name: string;
  api_key: string;
  priority: number;
  base_url?: string;
  is_enabled?: boolean;
  supports_tools?: boolean;
  supports_structured_output?: boolean;
  max_context_tokens?: number;
}

export interface LLMProviderHealthSummary {
  workspace_id: string;
  total_configured: number;
  enabled_count: number;
  available_count: number;
  cooldown_count: number;
  active_primary: LLMProviderConfig | null;
  providers: LLMProviderConfig[];
}

export interface LLMFailoverEvent {
  id: string;
  task_id?: string | null;
  workflow_id?: string | null;
  execution_id?: string | null;
  agent_role?: string | null;
  original_provider: string;
  original_model: string;
  original_config_name?: string | null;
  fallback_provider?: string | null;
  fallback_model?: string | null;
  fallback_config_name?: string | null;
  failure_category: string;
  http_status?: number | null;
  retry_attempt: number;
  recovery_outcome: string;
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  estimated_cost_usd: number;
  error_summary?: string | null;
  created_at: string;
}

export interface LLMUsageSummary {
  workspace_id: string;
  total_requests: number;
  total_success: number;
  total_failure: number;
  total_failovers: number;
  recovered_events: number;
  recovery_rate_pct: number;
  by_provider: Array<{
    id: string;
    config_name: string;
    provider: string;
    model_name: string;
    priority: number;
    health_status: string;
    success_count: number;
    failure_count: number;
    failover_count: number;
    last_success_at?: string | null;
    last_failure_at?: string | null;
  }>;
}
