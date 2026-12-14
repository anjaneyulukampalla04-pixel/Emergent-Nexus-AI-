import { CheckCircle2, XCircle, Loader2, Clock, ChevronRight } from 'lucide-react';
import type { Task, TaskStatusType } from '../types/task';

interface TaskHistoryItemProps {
  task: Task;
  onClick: (task: Task) => void;
}

const statusIcon: Record<TaskStatusType, React.ReactNode> = {
  pending:    <Clock      className="h-3.5 w-3.5 text-amber-400"  />,
  processing: <Loader2    className="h-3.5 w-3.5 text-blue-400 animate-spin"  />,
  completed:  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />,
  failed:     <XCircle    className="h-3.5 w-3.5 text-red-400"    />,
};

const statusLabel: Record<TaskStatusType, string> = {
  pending:    'Pending',
  processing: 'Processing',
  completed:  'Completed',
  failed:     'Failed',
};

const statusColor: Record<TaskStatusType, string> = {
  pending:    'text-amber-400',
  processing: 'text-blue-400',
  completed:  'text-emerald-400',
  failed:     'text-red-400',
};

function formatRelativeTime(dateStr: string): string {
  const diff = Date.now() - new Date(dateStr).getTime();
  const mins  = Math.floor(diff / 60_000);
  const hours = Math.floor(diff / 3_600_000);
  const days  = Math.floor(diff / 86_400_000);
  if (mins < 1)   return 'just now';
  if (mins < 60)  return `${mins}m ago`;
  if (hours < 24) return `${hours}h ago`;
  return `${days}d ago`;
}

export function TaskHistoryItem({ task, onClick }: TaskHistoryItemProps) {
  const truncated =
    task.description.length > 100
      ? task.description.slice(0, 97) + '…'
      : task.description;

  return (
    <button
      onClick={() => onClick(task)}
      className="group flex w-full items-center gap-3 rounded-lg border border-gray-800/60 bg-gray-900/40 px-4 py-3 text-left transition-all hover:border-gray-700/80 hover:bg-gray-800/50"
    >
      {/* Status icon */}
      <span className="mt-0.5 flex-shrink-0">{statusIcon[task.status]}</span>

      {/* Description + meta */}
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-gray-300">{truncated}</p>
        <div className="mt-0.5 flex items-center gap-2 text-xs">
          <span className={`font-medium ${statusColor[task.status]}`}>
            {statusLabel[task.status]}
          </span>
          <span className="text-gray-600">·</span>
          <span className="text-gray-500">{formatRelativeTime(task.created_at)}</span>
        </div>
      </div>

      {/* Chevron */}
      <ChevronRight className="h-4 w-4 flex-shrink-0 text-gray-600 transition-transform group-hover:translate-x-0.5 group-hover:text-gray-400" />
    </button>
  );
}
