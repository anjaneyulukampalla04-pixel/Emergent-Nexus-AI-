/**
 * Phase 3 TypeScript interfaces: Projects, Deliverables, Knowledge Hub, AgentOps Traces.
 */

export interface Deliverable {
  id: string;
  project_id: string;
  filename: string;
  version_group?: string;
  version_number?: number;
  file_type: 'pdf' | 'md' | 'zip' | 'json' | string;
  mime_type?: string;
  size_bytes?: number;
  label?: string;
  agent_role?: string;
  created_at: string;
}

export interface KnowledgeDoc {
  id: string;
  project_id?: string;
  source: string;
  doc_type: string;
  chunk_count?: number;
  created_at: string;
}

export interface Project {
  id: string;
  name: string;
  description?: string;
  workflow_id?: string;
  status: string;
  scenario?: 'dev' | 'business' | 'agentops' | 'general' | string;
  created_at: string;
  updated_at?: string;
  deliverables: Deliverable[];
  knowledge_docs: KnowledgeDoc[];
}

export interface AgentTrace {
  id: string;
  workflow_id?: string;
  agent_job_id?: string;
  agent_role?: string;
  event_type: 'start' | 'complete' | 'error' | 'tool_call' | string;
  event_data?: string;
  prompt_tokens?: number;
  completion_tokens?: number;
  latency_ms?: number;
  created_at: string;
}

export interface TraceMetrics {
  total_events: number;
  completed_runs: number;
  errors: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_tokens: number;
  avg_latency_ms: number;
}

export interface KnowledgeQueryResult {
  query: string;
  context: string;
  source_count: number;
}

export interface KnowledgeGraphNode {
  id: string;
  label: string;
  kind: 'source' | 'concept' | string;
  weight: number;
}

export interface KnowledgeGraphEdge {
  source: string;
  target: string;
  relation: string;
}

export interface KnowledgeGraphData {
  nodes: KnowledgeGraphNode[];
  edges: KnowledgeGraphEdge[];
}

export interface WebSearchSource {
  title: string;
  snippet: string;
  url: string;
}
