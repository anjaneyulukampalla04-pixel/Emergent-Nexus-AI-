// Workflow and AgentJob TypeScript types for Phase 2

export type WorkflowStatusType =
  | 'pending'
  | 'orchestrating'
  | 'awaiting_approval'
  | 'approved'
  | 'running'
  | 'completed'
  | 'failed'
  | 'rejected'
  | 'approval_expired';

export type AgentJobStatusType = 'pending' | 'running' | 'completed' | 'failed' | 'skipped';

export interface OrchestratorPlanStep {
  step: number;
  agent_role: string;
  task: string;
  uses_previous_output: boolean;
  agent_type?: 'existing' | 'custom';
}

export interface WorkflowCustomAgent {
  id: string;
  workflow_id: string;
  role_key: string;
  display_name: string;
  purpose: string;
  system_instructions: string;
  allowed_tools: string[];
  rag_enabled: boolean;
  step_order: number;
  approval_status: 'pending_approval' | 'approved' | 'rejected' | string;
  approved_by?: string | null;
  approved_at?: string | null;
  created_at?: string | null;
}

export interface ToolCall {
  tool: string;
  input: string;
  output: string;
}

export interface AgentJob {
  id: string;
  workflow_id: string;
  agent_role: string;
  display_name: string;
  step_order: number;
  status: AgentJobStatusType;
  input_text: string | null;
  output_text: string | null;
  error: string | null;
  tool_calls_log: string | null;   // raw JSON string
  uses_previous_output: boolean;
  is_custom_agent?: boolean;
  created_at: string;
  updated_at: string | null;
}

export interface Workflow {
  id: string;
  description: string;
  status: WorkflowStatusType;
  orchestrator_plan: string | null;   // raw JSON string
  active_provider?: string | null;
  active_model?: string | null;
  failover_status?: string | null;
  failover_message?: string | null;
  jobs: AgentJob[];
  custom_agents?: WorkflowCustomAgent[];
  created_at: string;
  updated_at: string | null;
}

export interface WorkflowCreate {
  description: string;
}

export interface WorkflowListResponse {
  workflows: Workflow[];
  total: number;
}

export interface ApproveWorkflowResponse {
  id: string;
  status: string;
  message: string;
}

export interface AgentConfig {
  role: string;
  display_name: string;
  emoji: string;
  description: string;
  tools: string[];
}

export interface AgentConfigsResponse {
  agents: AgentConfig[];
}

// Helpers
export function parsePlan(raw: string | null): OrchestratorPlanStep[] {
  if (!raw) return [];
  try {
    return JSON.parse(raw) as OrchestratorPlanStep[];
  } catch {
    return [];
  }
}

export function parseToolCalls(raw: string | null): ToolCall[] {
  if (!raw) return [];
  try {
    return JSON.parse(raw) as ToolCall[];
  } catch {
    return [];
  }
}

export const WORKFLOW_STATUS_LABELS: Record<WorkflowStatusType, string> = {
  pending:            'Pending',
  orchestrating:      'Planning…',
  awaiting_approval:  'Awaiting Approval',
  approved:           'Approved',
  running:            'Running',
  completed:          'Completed',
  failed:             'Failed',
  rejected:           'Rejected',
  approval_expired:   'Approval Expired',
};

export const AGENT_ROLE_EMOJI: Record<string, string> = {
  researcher: '🔍',
  designer:   '🎨',
  developer:  '💻',
  analyst:    '📊',
  reviewer:   '✅',
};
