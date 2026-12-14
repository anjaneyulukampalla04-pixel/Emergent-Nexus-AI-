import { useEffect, useState, useCallback } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, Loader2, Clock, XCircle, ShieldCheck, GitBranch, AlertTriangle, RotateCcw, Sparkles, Ban } from 'lucide-react';
import { approveWorkflow, rejectWorkflow, getWorkflow, resumeWorkflow, getWorkflowCollaboration, listQualityEvaluations } from '../services/api';
import { AgentPanel } from './AgentPanel';
import { WorkflowTree } from './WorkflowTree';
import type { Workflow, WorkflowStatusType, OrchestratorPlanStep, WorkflowCustomAgent } from '../types/workflow';
import type { CollaborationGraph, QualityEvaluationItem } from '../types/enterprise';
import { parsePlan, WORKFLOW_STATUS_LABELS, AGENT_ROLE_EMOJI } from '../types/workflow';

interface WorkflowViewProps {
  workflowId: string;
}

const TERMINAL_STATUSES: WorkflowStatusType[] = ['completed', 'failed', 'rejected', 'approval_expired'];
const POLL_INTERVAL_MS = 2500;

function StatusBanner({ status }: { status: WorkflowStatusType }) {
  const cfg: Record<WorkflowStatusType, { icon: React.ReactNode; color: string }> = {
    pending:           { icon: <Clock className="h-4 w-4" />,                  color: 'text-gray-400 bg-gray-800/60 border-gray-700' },
    orchestrating:     { icon: <Loader2 className="h-4 w-4 animate-spin" />,   color: 'text-violet-400 bg-violet-500/10 border-violet-500/30' },
    awaiting_approval: { icon: <ShieldCheck className="h-4 w-4" />,            color: 'text-amber-400 bg-amber-500/10 border-amber-500/30' },
    approved:          { icon: <CheckCircle2 className="h-4 w-4" />,           color: 'text-blue-400 bg-blue-500/10 border-blue-500/30' },
    running:           { icon: <Loader2 className="h-4 w-4 animate-spin" />,   color: 'text-blue-400 bg-blue-500/10 border-blue-500/30' },
    completed:         { icon: <CheckCircle2 className="h-4 w-4" />,           color: 'text-emerald-400 bg-emerald-500/10 border-emerald-500/30' },
    failed:            { icon: <XCircle className="h-4 w-4" />,                color: 'text-red-400 bg-red-500/10 border-red-500/30' },
    rejected:          { icon: <Ban className="h-4 w-4" />,                    color: 'text-rose-400 bg-rose-500/10 border-rose-500/30' },
    approval_expired:  { icon: <Clock className="h-4 w-4" />,                  color: 'text-amber-400 bg-amber-500/10 border-amber-500/30' },
  };
  const c = cfg[status];
  return (
    <span className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold uppercase tracking-wide ${c.color}`}>
      {c.icon}
      {WORKFLOW_STATUS_LABELS[status]}
    </span>
  );
}

function PlanPreview({ plan, customAgents }: { plan: OrchestratorPlanStep[]; customAgents: WorkflowCustomAgent[] }) {
  const customByRole = new Map(customAgents.map(c => [c.role_key, c]));
  return (
    <div className="rounded-xl border border-violet-500/20 bg-violet-500/5 p-4">
      <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-violet-300">
        <GitBranch className="h-4 w-4" />
        Orchestrator Plan ({plan.length} steps)
      </div>
      <div className="space-y-2.5">
        {plan.map((step) => {
          const isCustom = step.agent_type === 'custom' || customByRole.has(step.agent_role);
          const customMeta = customByRole.get(step.agent_role);
          return (
            <div key={step.step} className="flex items-start gap-3">
              <span className="mt-0.5 flex h-5 w-5 flex-shrink-0 items-center justify-center rounded-full bg-violet-500/20 text-xs font-bold text-violet-300">
                {step.step}
              </span>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-white">
                    {isCustom ? '✨' : (AGENT_ROLE_EMOJI[step.agent_role] ?? '🤖')}{' '}
                    {customMeta ? customMeta.display_name : `${step.agent_role.charAt(0).toUpperCase() + step.agent_role.slice(1)} Agent`}
                  </span>
                  {isCustom ? (
                    <span className="rounded bg-fuchsia-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-fuchsia-300">
                      Proposed Custom Agent
                    </span>
                  ) : (
                    <span className="rounded bg-gray-800 px-1.5 py-0.5 text-[10px] text-gray-400">
                      Existing Role
                    </span>
                  )}
                </div>
                <p className="text-xs text-gray-400">{step.task}</p>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function CustomAgentProposalsPanel({ customAgents }: { customAgents: WorkflowCustomAgent[] }) {
  if (customAgents.length === 0) return null;
  return (
    <div className="rounded-xl border border-fuchsia-500/30 bg-fuchsia-500/5 p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-fuchsia-300">
          <Sparkles className="h-4 w-4" />
          Task-Specific Custom Agent Proposals ({customAgents.length})
        </div>
        <span className="text-[11px] text-gray-400">Scoped to this workflow only</span>
      </div>
      <div className="space-y-2.5">
        {customAgents.map((ca) => (
          <div key={ca.id} className="rounded-lg border border-gray-800 bg-gray-950/80 p-3 text-xs space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-white">✨ {ca.display_name}</span>
                <code className="rounded bg-gray-900 px-1.5 py-0.5 text-[10px] text-fuchsia-300">{ca.role_key}</code>
                <span className="rounded bg-gray-800 px-1.5 py-0.5 text-[10px] text-gray-300">Step {ca.step_order}</span>
              </div>
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                  ca.approval_status === 'approved'
                    ? 'bg-emerald-500/20 text-emerald-300'
                    : ca.approval_status === 'rejected'
                    ? 'bg-rose-500/20 text-rose-300'
                    : 'bg-amber-500/20 text-amber-300'
                }`}
              >
                {ca.approval_status.replace('_', ' ')}
              </span>
            </div>
            <p className="text-gray-300"><strong className="text-gray-400">Purpose:</strong> {ca.purpose}</p>
            <div className="flex flex-wrap items-center gap-3 text-[11px] text-gray-400">
              <span>
                Allowlisted Tools:{' '}
                <strong className="text-cyan-300">
                  {ca.allowed_tools.length > 0 ? ca.allowed_tools.join(', ') : 'None'}
                </strong>
              </span>
              <span>RAG Access: <strong className="text-gray-200">{ca.rag_enabled ? 'Enabled' : 'Disabled'}</strong></span>
            </div>
            <p className="rounded border border-gray-800/80 bg-gray-900/60 p-2 text-[11px] text-gray-400">
              <strong className="text-gray-300">Role Instructions:</strong> {ca.system_instructions}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}

export function WorkflowView({ workflowId }: WorkflowViewProps) {
  const [workflow, setWorkflow]     = useState<Workflow | null>(null);
  const [approving, setApproving]   = useState(false);
  const [rejecting, setRejecting]   = useState(false);
  const [resuming, setResuming]     = useState(false);
  const [approveMsg, setApproveMsg] = useState<string | null>(null);
  const [error, setError]           = useState<string | null>(null);
  const [collabGraph, setCollabGraph] = useState<CollaborationGraph | null>(null);
  const [qualityEval, setQualityEval] = useState<QualityEvaluationItem | null>(null);

  const fetchWorkflow = useCallback(async () => {
    try {
      const [wf, graph] = await Promise.all([
        getWorkflow(workflowId),
        getWorkflowCollaboration(workflowId).catch(() => null),
      ]);
      setWorkflow(wf);
      if (graph) setCollabGraph(graph);
      if (wf.status === 'completed') {
        const evals = await listQualityEvaluations(workflowId).catch(() => []);
        if (evals.length > 0) setQualityEval(evals[0]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load workflow');
    }
  }, [workflowId]);

  // Start polling immediately, stop when terminal
  useEffect(() => {
    fetchWorkflow();
    const interval = setInterval(async () => {
      try {
        const [wf, graph] = await Promise.all([
          getWorkflow(workflowId),
          getWorkflowCollaboration(workflowId).catch(() => null),
        ]);
        setWorkflow(wf);
        if (graph) setCollabGraph(graph);
        if (TERMINAL_STATUSES.includes(wf.status)) {
          clearInterval(interval);
          if (wf.status === 'completed') {
            const evals = await listQualityEvaluations(workflowId).catch(() => []);
            if (evals.length > 0) setQualityEval(evals[0]);
          }
        }
      } catch { /* ignore transient errors */ }
    }, POLL_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [workflowId, fetchWorkflow]);

  const handleApprove = async () => {
    setApproving(true);
    setApproveMsg(null);
    try {
      const res = await approveWorkflow(workflowId);
      setApproveMsg(res.message);
      // Refresh immediately
      await fetchWorkflow();
    } catch (err) {
      setApproveMsg(err instanceof Error ? err.message : 'Approval failed');
    } finally {
      setApproving(false);
    }
  };

  const handleReject = async () => {
    setRejecting(true);
    setApproveMsg(null);
    try {
      const res = await rejectWorkflow(workflowId, 'Rejected by user during plan review');
      setApproveMsg(res.message);
      await fetchWorkflow();
    } catch (err) {
      setApproveMsg(err instanceof Error ? err.message : 'Rejection failed');
    } finally {
      setRejecting(false);
    }
  };

  const handleResume = async () => {
    setResuming(true);
    try {
      await resumeWorkflow(workflowId);
      await fetchWorkflow();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Resume failed');
    } finally {
      setResuming(false);
    }
  };

  if (error) {
    return (
      <div className="rounded-xl border border-red-500/30 bg-red-500/5 p-5 text-sm text-red-300">
        <AlertTriangle className="mb-2 h-5 w-5" />
        {error}
      </div>
    );
  }

  if (!workflow) {
    return (
      <div className="flex items-center gap-3 text-sm text-gray-400">
        <Loader2 className="h-5 w-5 animate-spin text-violet-400" />
        Loading workflow…
      </div>
    );
  }

  const plan = parsePlan(workflow.orchestrator_plan);
  const sortedJobs = [...workflow.jobs].sort((a, b) => a.step_order - b.step_order);
  const isTerminal = TERMINAL_STATUSES.includes(workflow.status);

  return (
    <div className="flex flex-col gap-5">
      {/* Workflow header */}
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-xs font-mono text-gray-600 mb-1">Workflow ID: {workflow.id}</p>
          <h3 className="text-base font-semibold text-white leading-snug">{workflow.description}</h3>
        </div>
        <StatusBanner status={workflow.status} />
      </div>

      {/* Orchestrator plan preview & custom-agent proposals */}
      {plan.length > 0 && workflow.status !== 'completed' && (
        <PlanPreview plan={plan} customAgents={workflow.custom_agents ?? []} />
      )}
      <CustomAgentProposalsPanel customAgents={workflow.custom_agents ?? []} />

      {/* Human approval gate */}
      {workflow.status === 'awaiting_approval' && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-5">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-amber-400">
            <ShieldCheck className="h-5 w-5" />
            Human Approval Required
          </div>
          <p className="mb-4 text-sm text-gray-300">
            The Orchestrator has created the plan above
            {(workflow.custom_agents?.length ?? 0) > 0
              ? ` including ${workflow.custom_agents?.length} workflow-scoped custom agent(s). Custom agents cannot run without explicit approval.`
              : '.'}{' '}
            Review and click <strong>Approve &amp; Run Agents</strong> or <strong>Reject Plan</strong>.
          </p>
          {approveMsg && (
            <p className="mb-3 text-xs text-amber-300">{approveMsg}</p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <button
              onClick={handleApprove}
              disabled={approving || rejecting}
              className="flex items-center gap-2 rounded-xl bg-amber-500 px-5 py-2.5 text-sm font-semibold text-gray-900 transition-all hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
              {approving ? 'Approving…' : 'Approve & Run Agents'}
            </button>
            <button
              onClick={handleReject}
              disabled={approving || rejecting}
              className="flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-sm font-semibold text-rose-300 transition-all hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {rejecting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Ban className="h-4 w-4" />}
              {rejecting ? 'Rejecting…' : 'Reject Plan'}
            </button>
          </div>
        </div>
      )}

      {/* Rejected / expired banners */}
      {workflow.status === 'rejected' && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-5 py-4 text-sm text-rose-300">
          🚫 Plan Rejected — execution was halted before any agent ran.
        </div>
      )}
      {workflow.status === 'approval_expired' && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-5 py-4 text-sm text-amber-300">
          ⏱️ Approval window expired — proposed custom-agent plan was halted without execution.
        </div>
      )}

      {/* Collaboration graph */}
      {collabGraph && collabGraph.nodes.length > 0 && (
        <WorkflowTree graph={collabGraph} />
      )}

      {/* Agent panels */}
      {sortedJobs.length > 0 && (
        <div className="flex flex-col gap-3">
          <p className="text-xs font-semibold uppercase tracking-wider text-gray-500">
            Agent Execution ({sortedJobs.length} steps)
          </p>
          {sortedJobs.map((job, idx) => (
            <AgentPanel key={job.id} job={job} stepNumber={idx + 1} />
          ))}
        </div>
      )}

      {/* Loading states when no jobs yet */}
      {sortedJobs.length === 0 && !isTerminal && (
        <div className="space-y-2">
          {[1, 2].map(i => (
            <div key={i} className="h-14 animate-pulse rounded-xl bg-gray-800/50" />
          ))}
        </div>
      )}

      {/* Success banner */}
      {workflow.status === 'completed' && (
        <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/5 px-5 py-4 text-sm text-emerald-300 flex flex-col gap-2">
          <div>✅ Workflow completed successfully — all agents have finished.</div>
          {qualityEval && (
            <div className="flex flex-wrap items-center gap-3 text-xs text-gray-300 border-t border-emerald-500/15 pt-2">
              <span className="font-semibold text-emerald-300">
                Quality Score: {qualityEval.overall_score.toFixed(1)}/10
              </span>
              <span>Accuracy: {qualityEval.accuracy_score.toFixed(1)}</span>
              <span>Completeness: {qualityEval.completeness_score.toFixed(1)}</span>
              <span>Task Success: {qualityEval.task_success_score.toFixed(1)}</span>
              <span>Validity: {qualityEval.validity_score.toFixed(1)}</span>
              {qualityEval.disclaimer && (
                <span className="text-gray-400">— {qualityEval.disclaimer}</span>
              )}
            </div>
          )}
        </div>
      )}

      {/* Failure banner with Phase 4 durable checkpoint resume */}
      {workflow.status === 'failed' && (
        <div className="flex flex-col gap-3 rounded-xl border border-red-500/20 bg-red-500/5 px-5 py-4 text-sm text-red-300 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1">
            <p>❌ Workflow failed — check individual agent panels for details.</p>
            {workflow.failover_message && <p className="text-xs text-red-200/80">{workflow.failover_message}</p>}
          </div>
          <div className="flex shrink-0 flex-wrap gap-2">
            {(workflow.failover_status === 'all_unavailable' || workflow.failover_message?.toLowerCase().includes('provider')) && (
              <Link to="/enterprise?tab=providers" className="inline-flex items-center rounded-lg border border-violet-500/30 px-3.5 py-1.5 text-xs font-semibold text-violet-200 hover:bg-violet-500/10">
                AI Provider Settings
              </Link>
            )}
            <button
              onClick={handleResume}
              disabled={resuming}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-60"
            >
              {resuming ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCcw className="h-3.5 w-3.5" />}
              {resuming ? 'Resuming…' : 'Resume from Checkpoint'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
