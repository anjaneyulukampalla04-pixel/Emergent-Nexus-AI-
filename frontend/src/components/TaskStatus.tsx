import { CheckCircle2, XCircle, Loader2, Clock } from 'lucide-react';
import type { TaskStatusType } from '../types/task';

interface TaskStatusProps {
  status: TaskStatusType;
}

const statusConfig: Record<
  TaskStatusType,
  { label: string; icon: React.ReactNode; className: string; dotClass: string }
> = {
  pending: {
    label: 'Pending',
    icon: <Clock className="h-4 w-4" />,
    className: 'text-amber-400 bg-amber-400/10 border-amber-400/30',
    dotClass: 'bg-amber-400',
  },
  processing: {
    label: 'Processing…',
    icon: <Loader2 className="h-4 w-4 animate-spin" />,
    className: 'text-blue-400 bg-blue-400/10 border-blue-400/30',
    dotClass: 'bg-blue-400 animate-pulse',
  },
  completed: {
    label: 'Completed',
    icon: <CheckCircle2 className="h-4 w-4" />,
    className: 'text-emerald-400 bg-emerald-400/10 border-emerald-400/30',
    dotClass: 'bg-emerald-400',
  },
  failed: {
    label: 'Failed',
    icon: <XCircle className="h-4 w-4" />,
    className: 'text-red-400 bg-red-400/10 border-red-400/30',
    dotClass: 'bg-red-400',
  },
};

export function TaskStatus({ status }: TaskStatusProps) {
  const cfg = statusConfig[status];
  return (
    <span
      className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold uppercase tracking-wide ${cfg.className}`}
    >
      {cfg.icon}
      {cfg.label}
    </span>
  );
}
