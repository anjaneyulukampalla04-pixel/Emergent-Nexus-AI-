import { useCallback, useEffect, useState } from 'react';
import { History, Terminal } from 'lucide-react';
import { createTask, getTasks } from '../services/api';
import { TaskInput } from '../components/TaskInput';
import { TaskStatus } from '../components/TaskStatus';
import { TaskOutput } from '../components/TaskOutput';
import { TaskHistoryItem } from '../components/TaskHistoryItem';
import type { Task } from '../types/task';

export function TaskWorkspace() {
  const [currentTask, setCurrentTask] = useState<Task | null>(null);
  const [tasks, setTasks]             = useState<Task[]>([]);
  const [isLoading, setIsLoading]     = useState(false);
  const [errorMsg, setErrorMsg]       = useState<string | null>(null);

  /* Load task history on mount */
  useEffect(() => {
    getTasks(0, 50)
      .then((res) => setTasks(res.tasks))
      .catch(() => setTasks([]));
  }, []);

  const handleSubmit = useCallback(async (description: string) => {
    setIsLoading(true);
    setErrorMsg(null);

    /* Optimistic pending task */
    const optimistic: Task = {
      id: crypto.randomUUID(),
      description,
      status: 'processing',
      result: null,
      error: null,
      created_at: new Date().toISOString(),
      updated_at: null,
    };
    setCurrentTask(optimistic);

    try {
      const task = await createTask({ description });
      setCurrentTask(task);
      /* Add to history (prepend) */
      setTasks((prev) => [task, ...prev.filter((t) => t.id !== task.id)]);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to create task.';
      setErrorMsg(msg);
      setCurrentTask(null);
    } finally {
      setIsLoading(false);
    }
  }, []);

  const handleHistoryClick = (task: Task) => {
    setCurrentTask(task);
    setErrorMsg(null);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">

      {/* Page header */}
      <div className="mb-7 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-500/15 ring-1 ring-violet-500/30">
          <Terminal className="h-5 w-5 text-violet-400" />
        </div>
        <div>
          <h1 className="text-xl font-bold text-white">Task Workspace</h1>
          <p className="text-sm text-gray-500">Submit a task and get an AI-generated result</p>
        </div>
      </div>

      {/* Top-level error */}
      {errorMsg && (
        <div className="mb-5 rounded-lg border border-red-500/30 bg-red-500/5 px-4 py-3 text-sm text-red-300">
          {errorMsg}
        </div>
      )}

      {/* Two-column layout on wide screens */}
      <div className="grid gap-6 lg:grid-cols-[1fr_1.4fr]">

        {/* Left — input + status */}
        <div className="flex flex-col gap-5">
          <div className="rounded-xl border border-gray-800/60 bg-gray-900/60 p-5">
            <h2 className="mb-4 text-sm font-semibold uppercase tracking-wider text-gray-500">
              New Task
            </h2>
            <TaskInput onSubmit={handleSubmit} isLoading={isLoading} />
          </div>

          {/* Current task status */}
          {currentTask && (
            <div className="flex flex-col gap-3 rounded-xl border border-gray-800/60 bg-gray-900/60 p-5">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-gray-300">Status</span>
                <TaskStatus status={currentTask.status} />
              </div>
              <p className="line-clamp-3 text-sm text-gray-400">
                {currentTask.description}
              </p>
              <p className="text-xs text-gray-600">
                ID: <span className="font-mono">{currentTask.id}</span>
              </p>
            </div>
          )}
        </div>

        {/* Right — output */}
        <div className="flex flex-col gap-5">
          {currentTask ? (
            <TaskOutput task={currentTask} />
          ) : (
            <div className="flex h-full min-h-[200px] flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-gray-700/50 bg-gray-900/30 text-center">
              <Terminal className="h-8 w-8 text-gray-600" />
              <p className="text-sm text-gray-500">
                Your task result will appear here…
              </p>
            </div>
          )}
        </div>
      </div>

      {/* Task History */}
      {tasks.length > 0 && (
        <section className="mt-10">
          <div className="mb-4 flex items-center gap-2 text-sm font-semibold text-gray-400">
            <History className="h-4 w-4" />
            <span>History ({tasks.length})</span>
          </div>
          <div className="space-y-2">
            {tasks.map((task) => (
              <TaskHistoryItem
                key={task.id}
                task={task}
                onClick={handleHistoryClick}
              />
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
