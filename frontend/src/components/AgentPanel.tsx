import { CheckCircle2, XCircle, Loader2, Clock, SkipForward, ChevronDown, ChevronUp, Wrench } from 'lucide-react';
import { useState } from 'react';
import type { AgentJob, AgentJobStatusType } from '../types/workflow';
import { parseToolCalls, AGENT_ROLE_EMOJI } from '../types/workflow';

interface AgentPanelProps {
  job: AgentJob;
  stepNumber: number;
}

const statusConfig: Record<AgentJobStatusType, { label: string; icon: React.ReactNode; border: string; badge: string }> = {
  pending:   { label: 'Waiting',    icon: <Clock      className="h-4 w-4" />,                       border: 'border-gray-700/60',   badge: 'text-gray-400 bg-gray-800/60 border-gray-700' },
  running:   { label: 'Running…',   icon: <Loader2    className="h-4 w-4 animate-spin" />,           border: 'border-blue-500/40',   badge: 'text-blue-400 bg-blue-500/10 border-blue-500/30' },
  completed: { label: 'Done',       icon: <CheckCircle2 className="h-4 w-4" />,                     border: 'border-emerald-500/30', badge: 'text-emerald-400 bg-emerald-500/10 border-emerald-500/30' },
  failed:    { label: 'Failed',     icon: <XCircle    className="h-4 w-4" />,                       border: 'border-red-500/30',    badge: 'text-red-400 bg-red-500/10 border-red-500/30' },
  skipped:   { label: 'Skipped',   icon: <SkipForward className="h-4 w-4" />,                      border: 'border-gray-700/40',   badge: 'text-gray-500 bg-gray-800/40 border-gray-700/40' },
};

export function AgentPanel({ job, stepNumber }: AgentPanelProps) {
  const [expanded, setExpanded] = useState(job.status === 'completed' || job.status === 'running');
  const cfg    = statusConfig[job.status];
  const emoji  = job.is_custom_agent ? '✨' : (AGENT_ROLE_EMOJI[job.agent_role] ?? '🤖');
  const tools  = parseToolCalls(job.tool_calls_log);

  return (
    <div className={`rounded-xl border bg-gray-900/60 overflow-hidden transition-all ${cfg.border}`}>
      {/* Header */}
      <button
        onClick={() => setExpanded(v => !v)}
        className="flex w-full items-center gap-3 px-4 py-3.5 text-left hover:bg-gray-800/30 transition-colors"
      >
        {/* Step bubble */}
        <span className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-full bg-gray-800 text-xs font-bold text-gray-300">
          {stepNumber}
        </span>
        {/* Emoji + name */}
        <span className="text-lg leading-none">{emoji}</span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-semibold text-white">{job.display_name}</p>
            {job.is_custom_agent && (
              <span className="rounded bg-fuchsia-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-fuchsia-300">
                Custom Agent
              </span>
            )}
          </div>
          {job.input_text && (
            <p className="mt-0.5 truncate text-xs text-gray-500">{job.input_text}</p>
          )}
        </div>
        {/* Status badge */}
        <span className={`flex flex-shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${cfg.badge}`}>
          {cfg.icon}
          {cfg.label}
        </span>
        {/* Expand toggle */}
        {(job.status === 'completed' || job.status === 'failed') && (
          expanded ? <ChevronUp className="h-4 w-4 flex-shrink-0 text-gray-500" />
                   : <ChevronDown className="h-4 w-4 flex-shrink-0 text-gray-500" />
        )}
      </button>

      {/* Body — only when expanded and has content */}
      {expanded && (
        <div className="border-t border-gray-800/60 px-4 pb-4 pt-3 space-y-3">
          {/* Running skeleton */}
          {job.status === 'running' && (
            <div className="space-y-2.5">
              {[90, 70, 80, 55].map((w, i) => (
                <div key={i} className="h-2.5 animate-pulse rounded-full bg-gray-800" style={{ width: `${w}%` }} />
              ))}
            </div>
          )}

          {/* Tool calls */}
          {tools.length > 0 && (
            <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 px-3 py-2.5">
              <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-amber-400">
                <Wrench className="h-3.5 w-3.5" /> Tool Calls
              </p>
              <div className="space-y-1.5">
                {tools.map((tc, i) => (
                  <div key={i} className="text-xs">
                    <span className="text-amber-300/70">calculator(</span>
                    <span className="font-mono text-gray-300">{tc.input}</span>
                    <span className="text-amber-300/70">) → </span>
                    <span className="font-mono font-semibold text-emerald-400">{tc.output}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Output */}
          {job.output_text && (
            <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap font-sans text-sm leading-relaxed text-gray-200">
              {job.output_text}
            </pre>
          )}

          {/* Error */}
          {job.error && (
            <div className="rounded-lg border border-red-500/30 bg-red-500/5 px-3 py-2 text-xs text-red-300">
              <span className="font-semibold">Error: </span>{job.error}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
