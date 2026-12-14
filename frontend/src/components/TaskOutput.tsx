import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Copy, Check, AlertTriangle, Sparkles } from 'lucide-react';
import type { Task } from '../types/task';

interface TaskOutputProps {
  task: Task | null;
}

export function TaskOutput({ task }: TaskOutputProps) {
  const [copied, setCopied] = useState(false);

  if (!task) return null;

  if (task.status === 'pending' || task.status === 'processing') {
    return (
      <div className="flex flex-col gap-3 rounded-xl border border-gray-700/60 bg-gray-900/60 p-5">
        <div className="flex items-center gap-2 text-sm text-gray-400">
          <Sparkles className="h-4 w-4 text-violet-400 animate-pulse" />
          <span>Agent is working on your task…</span>
        </div>
        {/* Skeleton lines */}
        <div className="flex flex-col gap-2.5 pt-1">
          {[90, 75, 85, 60].map((w, i) => (
            <div
              key={i}
              className="h-3 animate-pulse rounded-full bg-gray-800"
              style={{ width: `${w}%` }}
            />
          ))}
        </div>
      </div>
    );
  }

  if (task.status === 'failed') {
    return (
      <div className="rounded-xl border border-red-500/30 bg-red-500/5 p-5">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-red-400">
          <AlertTriangle className="h-4 w-4" />
          <span>Task Failed</span>
        </div>
        <p className="text-sm text-red-300/80">
          {task.error ?? 'An unexpected error occurred. Please try again.'}
        </p>
        {task.failover_message && <p className="mt-2 text-xs text-red-200/80">{task.failover_message}</p>}
        {(task.failover_status === 'all_unavailable' || task.failover_message?.toLowerCase().includes('provider')) && (
          <Link to="/enterprise?tab=providers" className="mt-3 inline-flex rounded-lg border border-violet-500/30 px-3 py-2 text-xs font-semibold text-violet-200 hover:bg-violet-500/10">
            Open AI Provider Settings
          </Link>
        )}
      </div>
    );
  }

  if (task.status === 'completed' && task.result) {
    const handleCopy = async () => {
      await navigator.clipboard.writeText(task.result!);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    };

    return (
      <div className="rounded-xl border border-emerald-500/20 bg-gray-900/80">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-gray-700/50 px-5 py-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-emerald-400">
            <Sparkles className="h-4 w-4" />
            <span>Result</span>
          </div>
          <button
            onClick={handleCopy}
            className="flex items-center gap-1.5 rounded-lg border border-gray-700/50 bg-gray-800/50 px-3 py-1.5 text-xs text-gray-400 transition-all hover:border-gray-600 hover:text-gray-200"
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
                <span>Copied!</span>
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" />
                <span>Copy</span>
              </>
            )}
          </button>
        </div>
        {/* Content */}
        <div className="max-h-[500px] overflow-y-auto px-5 py-4">
          <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-gray-200">
            {task.result}
          </pre>
        </div>
      </div>
    );
  }

  return null;
}
