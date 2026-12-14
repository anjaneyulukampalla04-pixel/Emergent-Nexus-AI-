import { GitBranch, ArrowRight, MessageSquare } from 'lucide-react';
import type { CollaborationGraph } from '../types/enterprise';

interface WorkflowTreeProps {
  graph: CollaborationGraph;
}

const NODE_STYLE: Record<string, { ring: string; bg: string; badge: string }> = {
  completed: {
    ring: 'border-emerald-500/60',
    bg: 'bg-emerald-500/10',
    badge: 'text-emerald-300',
  },
  running: {
    ring: 'border-blue-500/70 animate-pulse',
    bg: 'bg-blue-500/15',
    badge: 'text-blue-300',
  },
  failed: {
    ring: 'border-rose-500/70',
    bg: 'bg-rose-500/15',
    badge: 'text-rose-300',
  },
  skipped: {
    ring: 'border-gray-700/50 opacity-60',
    bg: 'bg-gray-900/40',
    badge: 'text-gray-500',
  },
  pending: {
    ring: 'border-gray-700',
    bg: 'bg-gray-900/70',
    badge: 'text-gray-400',
  },
};

export function WorkflowTree({ graph }: WorkflowTreeProps) {
  return (
    <div className="rounded-xl border border-violet-500/25 bg-gray-950/70 p-4 space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-violet-300">
          <GitBranch className="h-4 w-4" />
          Live Agent Collaboration Graph ({graph.nodes.length} nodes)
        </div>
        <span className="text-[11px] font-mono text-gray-500">
          {graph.communication_events.length} comm events
        </span>
      </div>

      {/* Horizontal / Wrapped DAG Nodes & Dependency Arrows */}
      <div className="flex flex-wrap items-center gap-2 overflow-x-auto pb-2">
        {graph.nodes.map((node, idx) => {
          const st = NODE_STYLE[node.status] || NODE_STYLE.pending;
          const outEdge = graph.edges.find((e) => e.source === node.id);

          return (
            <div key={node.id} className="flex items-center gap-2">
              <div className={`min-w-[148px] max-w-[180px] rounded-xl border p-3 ${st.ring} ${st.bg}`}>
                <div className="flex items-center justify-between gap-1">
                  <span className="text-base">{node.emoji}</span>
                  <span className={`text-[10px] font-bold uppercase ${st.badge}`}>{node.status}</span>
                </div>
                <p className="mt-1 truncate text-xs font-semibold text-white">{node.label}</p>
                <p className="mt-0.5 line-clamp-2 text-[10px] text-gray-400">{node.task}</p>
                {(node.tokens > 0 || node.latency_ms > 0) && (
                  <p className="mt-1.5 font-mono text-[10px] text-violet-300">
                    {node.tokens} tok · {node.latency_ms}ms
                  </p>
                )}
              </div>

              {idx < graph.nodes.length - 1 && (
                <div className="flex flex-col items-center px-1">
                  <span className="text-[9px] font-mono text-gray-500">
                    {outEdge?.label || 'next'}
                  </span>
                  <ArrowRight
                    className={`h-4 w-4 ${outEdge?.active ? 'text-emerald-400' : 'text-gray-600'}`}
                  />
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Communication & Handoff Events Stream */}
      {graph.communication_events.length > 0 && (
        <div className="border-t border-gray-800/80 pt-3">
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold text-gray-400">
            <MessageSquare className="h-3.5 w-3.5 text-cyan-400" />
            Communication & Trace Stream
          </div>
          <div className="max-h-28 space-y-1 overflow-y-auto font-mono text-[10px] text-gray-400">
            {graph.communication_events.map((ev) => (
              <div key={ev.id} className="flex items-center justify-between rounded bg-gray-900/70 px-2.5 py-1">
                <span>
                  <strong className="text-violet-300">{ev.agent_role}</strong> →{' '}
                  <span className="text-emerald-300">{ev.event_type}</span>
                  {ev.model_used ? ` (${ev.model_used})` : ''}
                </span>
                <span>{ev.latency_ms ? `${ev.latency_ms}ms` : ''}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
