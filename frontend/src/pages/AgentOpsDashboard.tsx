import { useEffect, useState } from 'react';
import {
  Activity,
  Cpu,
  Clock,
  AlertTriangle,
  RefreshCw,
  Zap,
} from 'lucide-react';
import { getTraces, getTraceMetrics, listQualityEvaluations } from '../services/api';
import type { AgentTrace, TraceMetrics } from '../types/project';
import type { QualityEvaluationItem } from '../types/enterprise';

export function AgentOpsDashboard() {
  const [traces, setTraces] = useState<AgentTrace[]>([]);
  const [metrics, setMetrics] = useState<TraceMetrics | null>(null);
  const [evaluations, setEvaluations] = useState<QualityEvaluationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedRole, setSelectedRole] = useState<string>('all');
  const [selectedEvent, setSelectedEvent] = useState<string>('all');
  const [expandedTraceId, setExpandedTraceId] = useState<string | null>(null);

  const fetchData = async () => {
    setLoading(true);
    try {
      const roleParam = selectedRole === 'all' ? undefined : selectedRole;
      const eventParam = selectedEvent === 'all' ? undefined : selectedEvent;

      const [tracesRes, metricsRes, evalRes] = await Promise.all([
        getTraces(undefined, roleParam, eventParam, 0, 50),
        getTraceMetrics(),
        listQualityEvaluations().catch(() => []),
      ]);

      setTraces(tracesRes.traces);
      setMetrics(metricsRes);
      setEvaluations(evalRes);
    } catch {
      setTraces([]);
      setMetrics(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, [selectedRole, selectedEvent]);

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      {/* Header */}
      <div className="mb-8 flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <div className="flex items-center gap-2 text-violet-400">
            <Activity className="h-5 w-5" />
            <span className="text-xs font-semibold uppercase tracking-wider">Agent Observability</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold text-white sm:text-3xl">AgentOps Dashboard</h1>
          <p className="mt-1 text-sm text-gray-400">
            Real-time execution telemetry, token consumption, latency profiling, and quality evaluations.
          </p>
        </div>
        <button
          onClick={fetchData}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-xl border border-gray-700 bg-gray-800/80 px-4 py-2 text-sm font-medium text-gray-300 hover:border-gray-600 hover:text-white"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          Refresh Metrics
        </button>
      </div>

      {/* Metrics Row */}
      <div className="mb-8 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-5 backdrop-blur-sm">
          <div className="flex items-center justify-between text-gray-400">
            <span className="text-xs font-semibold uppercase tracking-wider">Total Agent Runs</span>
            <Zap className="h-5 w-5 text-violet-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-white">
            {metrics?.completed_runs ?? 0}
          </div>
          <p className="mt-1 text-[11px] text-gray-500">
            Across {metrics?.total_events ?? 0} recorded execution events
          </p>
        </div>

        <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-5 backdrop-blur-sm">
          <div className="flex items-center justify-between text-gray-400">
            <span className="text-xs font-semibold uppercase tracking-wider">Total Token Spend</span>
            <Cpu className="h-5 w-5 text-indigo-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-white">
            {(metrics?.total_tokens ?? 0).toLocaleString()}
          </div>
          <p className="mt-1 text-[11px] text-gray-500">
            {metrics?.total_prompt_tokens.toLocaleString()} prompt · {metrics?.total_completion_tokens.toLocaleString()} completion
          </p>
        </div>

        <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-5 backdrop-blur-sm">
          <div className="flex items-center justify-between text-gray-400">
            <span className="text-xs font-semibold uppercase tracking-wider">Average Latency</span>
            <Clock className="h-5 w-5 text-amber-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-white">
            {metrics?.avg_latency_ms ? `${(metrics.avg_latency_ms / 1000).toFixed(2)}s` : '0s'}
          </div>
          <p className="mt-1 text-[11px] text-gray-500">Per individual agent inference step</p>
        </div>

        <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-5 backdrop-blur-sm">
          <div className="flex items-center justify-between text-gray-400">
            <span className="text-xs font-semibold uppercase tracking-wider">Execution Errors</span>
            <AlertTriangle className="h-5 w-5 text-rose-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-white">
            {metrics?.errors ?? 0}
          </div>
          <p className="mt-1 text-[11px] text-gray-500">Handled gracefully with fallback gates</p>
        </div>
      </div>

      {/* Traces Section */}
      <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6 backdrop-blur-sm">
        <div className="mb-6 flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div>
            <h2 className="text-base font-semibold text-white">Execution Traces & Timeline</h2>
            <p className="text-xs text-gray-400">Step-by-step logs of agent dispatch, tool calls, and outputs.</p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {/* Filter by Event */}
            <select
              value={selectedEvent}
              onChange={(e) => setSelectedEvent(e.target.value)}
              className="rounded-xl border border-gray-700 bg-gray-950 px-3 py-1.5 text-xs text-white focus:outline-none"
            >
              <option value="all">All Events</option>
              <option value="complete">Completed</option>
              <option value="start">Started</option>
              <option value="error">Error</option>
            </select>

            {/* Filter by Role */}
            <select
              value={selectedRole}
              onChange={(e) => setSelectedRole(e.target.value)}
              className="rounded-xl border border-gray-700 bg-gray-950 px-3 py-1.5 text-xs text-white focus:outline-none"
            >
              <option value="all">All Agent Roles</option>
              <option value="researcher">Researcher</option>
              <option value="developer">Developer</option>
              <option value="frontend_dev">FrontendDev</option>
              <option value="backend_dev">BackendDev</option>
              <option value="market_researcher">MarketResearcher</option>
              <option value="finance_analyst">FinanceAnalyst</option>
              <option value="strategy_planner">StrategyPlanner</option>
              <option value="monitor">Monitor</option>
              <option value="evaluator">Evaluator</option>
            </select>
          </div>
        </div>

        {/* Traces Table */}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-gray-400">
            <thead className="border-b border-gray-800 text-[11px] uppercase tracking-wider text-gray-500">
              <tr>
                <th className="pb-3 pl-2">Time</th>
                <th className="pb-3">Agent</th>
                <th className="pb-3">Event</th>
                <th className="pb-3">Latency</th>
                <th className="pb-3">Tokens</th>
                <th className="pb-3 pr-2 text-right">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800/60 font-mono">
              {loading ? (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-gray-500 font-sans">
                    Loading trace logs...
                  </td>
                </tr>
              ) : traces.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-gray-500 font-sans">
                    No execution traces recorded matching filter criteria.
                  </td>
                </tr>
              ) : (
                traces.map((trace) => {
                  const isExpanded = expandedTraceId === trace.id;
                  return (
                    <tr key={trace.id} className="hover:bg-gray-800/30">
                      <td className="py-3 pl-2 text-gray-500">
                        {new Date(trace.created_at).toLocaleTimeString()}
                      </td>
                      <td className="py-3">
                        <span className="font-semibold text-gray-200">{trace.agent_role || 'system'}</span>
                      </td>
                      <td className="py-3">
                        <span
                          className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                            trace.event_type === 'complete'
                              ? 'bg-emerald-500/20 text-emerald-300'
                              : trace.event_type === 'error'
                              ? 'bg-rose-500/20 text-rose-300'
                              : 'bg-violet-500/20 text-violet-300'
                          }`}
                        >
                          {trace.event_type}
                        </span>
                      </td>
                      <td className="py-3 text-gray-300">
                        {trace.latency_ms ? `${trace.latency_ms} ms` : '—'}
                      </td>
                      <td className="py-3 text-gray-300">
                        {trace.prompt_tokens || trace.completion_tokens
                          ? `${trace.prompt_tokens || 0} + ${trace.completion_tokens || 0}`
                          : '—'}
                      </td>
                      <td className="py-3 pr-2 text-right font-sans">
                        {trace.event_data && (
                          <button
                            onClick={() => setExpandedTraceId(isExpanded ? null : trace.id)}
                            className="rounded bg-gray-800 px-2 py-1 text-[11px] text-gray-300 hover:bg-gray-700 hover:text-white"
                          >
                            {isExpanded ? 'Hide' : 'Inspect'}
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Selected Trace Details Drawer */}
        {expandedTraceId && (
          <div className="mt-4 rounded-xl border border-gray-700 bg-gray-950 p-4">
            <div className="flex items-center justify-between text-xs font-semibold text-white">
              <span>Trace Payload Details</span>
              <button
                onClick={() => setExpandedTraceId(null)}
                className="text-gray-400 hover:text-white"
              >
                ✕
              </button>
            </div>
            <pre className="mt-2 max-h-48 overflow-y-auto whitespace-pre-wrap font-mono text-[11px] text-gray-300">
              {traces.find((t) => t.id === expandedTraceId)?.event_data || 'No payload data.'}
            </pre>
          </div>
        )}
      </div>

      {/* Capability #6: 5-Dimension AI Quality Evaluations */}
      <div className="mt-8 rounded-2xl border border-gray-800 bg-gray-900/60 p-6 backdrop-blur-sm">
        <div className="mb-4 flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
          <div>
            <h2 className="text-base font-semibold text-white">AI Quality Evaluation Rubric (5 Dimensions)</h2>
            <p className="text-xs text-gray-400">
              Scores Accuracy, Relevance, Completeness, Task Success & Output Validity (advisory heuristic estimates, not guarantees).
            </p>
          </div>
          <span className="rounded-full bg-violet-500/20 px-3 py-1 text-xs font-semibold text-violet-300">
            {evaluations.length} Evaluations
          </span>
        </div>

        {evaluations.length === 0 ? (
          <p className="text-xs text-gray-500">Complete a workflow to inspect its 5-dimension quality evaluation here.</p>
        ) : (
          <div className="space-y-3">
            {evaluations.slice(0, 10).map((ev) => (
              <div key={ev.id} className="rounded-xl border border-gray-800 bg-gray-950 p-4 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-gray-400">Workflow: {ev.workflow_id}</span>
                  <span className="rounded-full bg-emerald-500/20 px-2.5 py-0.5 font-semibold text-emerald-300">
                    Composite: {ev.overall_score} / 10
                  </span>
                </div>
                <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
                  {[
                    ['Accuracy', ev.accuracy_score],
                    ['Relevance', ev.relevance_score],
                    ['Completeness', ev.completeness_score],
                    ['Task Success', ev.task_success_score],
                    ['Validity', ev.validity_score],
                  ].map(([lbl, sc]) => (
                    <div key={lbl as string} className="rounded-lg bg-gray-900 p-2 text-center">
                      <div className="text-[10px] text-gray-500">{lbl}</div>
                      <div className="font-mono text-sm font-bold text-white">{sc}/10</div>
                    </div>
                  ))}
                </div>
                <p className="mt-2 text-[11px] text-amber-300/80">{ev.disclaimer}</p>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
