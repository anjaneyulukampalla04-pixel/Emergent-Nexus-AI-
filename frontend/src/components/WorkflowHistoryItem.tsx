import { CheckCircle2, XCircle, Loader2, Clock, ShieldCheck, ChevronRight, Ban } from 'lucide-react';
import type { Workflow, WorkflowStatusType } from '../types/workflow';
import { WORKFLOW_STATUS_LABELS } from '../types/workflow';

interface WorkflowHistoryItemProps {
  workflow: Workflow;
  onClick: (workflow: Workflow) => void;
}

const statusIcon: Record<WorkflowStatusType, React.ReactNode> = {
  pending:           <Clock       className="h-3.5 w-3.5 text-gray-400" />,
  orchestrating:     <Loader2     className="h-3.5 w-3.5 text-violet-400 animate-spin" />,
  awaiting_approval: <ShieldCheck className="h-3.5 w-3.5 text-amber-400" />,
  approved:          <Loader2     className="h-3.5 w-3.5 text-blue-400 animate-spin" />,
  running:           <Loader2     className="h-3.5 w-3.5 text-blue-400 animate-spin" />,
  completed:         <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />,
  failed:            <XCircle     className="h-3.5 w-3.5 text-red-400" />,
  rejected:          <Ban         className="h-3.5 w-3.5 text-rose-400" />,
  approval_expired:  <Clock       className="h-3.5 w-3.5 text-amber-400" />,
};

const statusColor: Record<WorkflowStatusType, string> = {
  pending:           'text-gray-400',
  orchestrating:     'text-violet-400',
  awaiting_approval: 'text-amber-400',
  approved:          'text-blue-400',
  running:           'text-blue-400',
  completed:         'text-emerald-400',
  failed:            'text-red-400',
  rejected:          'text-rose-400',
  approval_expired:  'text-amber-400',
};

function formatRelativeTime(dateStr: string): string {
  const diff  = Date.now() - new Date(dateStr).getTime();
  const mins  = Math.floor(diff / 60_000);
  const hours = Math.floor(diff / 3_600_000);
  const days  = Math.floor(diff / 86_400_000);
  if (mins < 1)   return 'just now';
  if (mins < 60)  return `${mins}m ago`;
  if (hours < 24) return `${hours}h ago`;
  return `${days}d ago`;
}

export function WorkflowHistoryItem({ workflow, onClick }: WorkflowHistoryItemProps) {
  const truncated =
    workflow.description.length > 100
      ? workflow.description.slice(0, 97) + '…'
      : workflow.description;
  const completedJobs = workflow.jobs.filter(j => j.status === 'completed').length;
  const totalJobs     = workflow.jobs.length;

  return (
    <button
      onClick={() => onClick(workflow)}
      className="group flex w-full items-center gap-3 rounded-lg border border-gray-800/60 bg-gray-900/40 px-4 py-3 text-left transition-all hover:border-gray-700/80 hover:bg-gray-800/50"
    >
      <span className="mt-0.5 flex-shrink-0">{statusIcon[workflow.status]}</span>

      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-gray-300">{truncated}</p>
        <div className="mt-0.5 flex items-center gap-2 text-xs">
          <span className={`font-medium ${statusColor[workflow.status]}`}>
            {WORKFLOW_STATUS_LABELS[workflow.status]}
          </span>
          {totalJobs > 0 && (
            <>
              <span className="text-gray-600">·</span>
              <span className="text-gray-500">{completedJobs}/{totalJobs} agents</span>
            </>
          )}
          <span className="text-gray-600">·</span>
          <span className="text-gray-500">{formatRelativeTime(workflow.created_at)}</span>
        </div>
      </div>

      <ChevronRight className="h-4 w-4 flex-shrink-0 text-gray-600 transition-transform group-hover:translate-x-0.5 group-hover:text-gray-400" />
    </button>
  );
}
