import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Sparkles,
  CheckCircle2,
  XCircle,
  ListTodo,
  Percent,
  ArrowRight,
  Zap,
  Network,
  FolderArchive,
  Brain,
  Activity,
} from 'lucide-react';
import { getTasks, getWorkflows, getProjects } from '../services/api';
import { TaskHistoryItem } from '../components/TaskHistoryItem';
import { WorkflowHistoryItem } from '../components/WorkflowHistoryItem';
import type { Task } from '../types/task';
import type { Workflow } from '../types/workflow';
import { useNavigate } from 'react-router-dom';

export function Dashboard() {
  const [tasks,     setTasks]     = useState<Task[]>([]);
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [projectCount, setProjectCount] = useState<number>(0);
  const [loading,   setLoading]   = useState(true);
  const navigate = useNavigate();

  useEffect(() => {
    Promise.all([
      getTasks(0, 20).catch(() => ({ tasks: [], total: 0 })),
      getWorkflows(0, 20).catch(() => ({ workflows: [], total: 0 })),
      getProjects(0, 1).catch(() => ({ projects: [], total: 0 })),
    ]).then(([t, w, p]) => {
      setTasks(t.tasks);
      setWorkflows(w.workflows);
      setProjectCount(p.total);
    }).finally(() => setLoading(false));
  }, []);

  const totalTasks      = tasks.length;
  const completedTasks  = tasks.filter(t => t.status === 'completed').length;
  const failedTasks     = tasks.filter(t => t.status === 'failed').length;
  const successPct      = totalTasks > 0 ? Math.round((completedTasks / totalTasks) * 100) : 0;
  const totalWorkflows  = workflows.length;
  const doneWorkflows   = workflows.filter(w => w.status === 'completed').length;

  const statCards = [
    { label: 'Single Tasks',   value: totalTasks,       icon: <ListTodo     className="h-5 w-5 text-violet-400" /> },
    { label: 'Tasks Done',     value: completedTasks,   icon: <CheckCircle2 className="h-5 w-5 text-emerald-400" /> },
    { label: 'Workflows Done', value: doneWorkflows,    icon: <Network      className="h-5 w-5 text-indigo-400" /> },
    { label: 'Projects & Pkgs', value: projectCount,    icon: <FolderArchive className="h-5 w-5 text-amber-400" /> },
    { label: 'Success Rate',   value: `${successPct}%`, icon: <Percent      className="h-5 w-5 text-blue-400" /> },
    { label: 'Tasks Failed',   value: failedTasks,      icon: <XCircle      className="h-5 w-5 text-red-400" /> },
  ];
  void totalWorkflows; // used directly in JSX below

  return (
    <main className="mx-auto max-w-6xl px-4 py-10 sm:px-6">
      {/* Hero */}
      <section className="mb-10 text-center">
        <div className="mb-5 flex justify-center">
          <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-violet-500 to-indigo-600 shadow-2xl shadow-violet-500/30">
            <Sparkles className="h-8 w-8 text-white" />
          </div>
        </div>
        <h1 className="mb-3 text-4xl font-bold tracking-tight text-white sm:text-5xl">
          Welcome to{' '}
          <span className="bg-gradient-to-r from-violet-400 to-indigo-400 bg-clip-text text-transparent">
            Aether Intelligence
          </span>
        </h1>
        <p className="mx-auto max-w-2xl text-base text-gray-400">
          Autonomous multi-agent platform. Orchestrate specialized agents across Software Development, Business Intelligence, RAG Knowledge Hubs, and Deliverables Center.
        </p>
        <div className="mt-7 flex flex-wrap justify-center gap-3">
          <Link
            to="/orchestration"
            className="inline-flex items-center gap-2 rounded-xl bg-violet-600 px-5 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-500/25 transition-all hover:bg-violet-500 hover:shadow-violet-500/40"
          >
            <Network className="h-4 w-4" />
            New Workflow
          </Link>
          <Link
            to="/deliverables"
            className="inline-flex items-center gap-2 rounded-xl border border-gray-700 bg-gray-800/80 px-5 py-2.5 text-sm font-semibold text-gray-200 transition-all hover:border-gray-600 hover:text-white"
          >
            <FolderArchive className="h-4 w-4 text-amber-400" />
            Deliverables Center
          </Link>
          <Link
            to="/knowledge"
            className="inline-flex items-center gap-2 rounded-xl border border-gray-700 bg-gray-800/80 px-5 py-2.5 text-sm font-semibold text-gray-200 transition-all hover:border-gray-600 hover:text-white"
          >
            <Brain className="h-4 w-4 text-violet-400" />
            Knowledge Hub
          </Link>
          <Link
            to="/agentops"
            className="inline-flex items-center gap-2 rounded-xl border border-gray-700 bg-gray-800/80 px-5 py-2.5 text-sm font-semibold text-gray-200 transition-all hover:border-gray-600 hover:text-white"
          >
            <Activity className="h-4 w-4 text-rose-400" />
            AgentOps
          </Link>
          <Link
            to="/workspace"
            className="inline-flex items-center gap-2 rounded-xl border border-gray-800 bg-gray-900/60 px-5 py-2.5 text-sm font-medium text-gray-400 transition-all hover:border-gray-700 hover:text-gray-200"
          >
            <Zap className="h-4 w-4" />
            Single Task
          </Link>
        </div>
      </section>

      {/* Stats */}
      {totalTasks > 0 && (
        <section className="mb-10 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
          {statCards.map(s => (
            <div key={s.label} className="flex flex-col gap-2 rounded-xl border border-gray-800/60 bg-gray-900/60 p-4">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-medium uppercase tracking-wider text-gray-500">{s.label}</span>
                {s.icon}
              </div>
              <span className="text-2xl font-bold text-white">{s.value}</span>
            </div>
          ))}
        </section>
      )}

      {/* Workflows section */}
      <section className="mb-8" id="workflows">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-lg font-semibold text-white">
            <Network className="h-5 w-5 text-violet-400" />
            Recent Workflows
            {totalWorkflows > 0 && (
              <span className="rounded-full bg-violet-500/20 px-2 py-0.5 text-xs text-violet-300">{totalWorkflows}</span>
            )}
          </h2>
          <Link to="/orchestration" className="flex items-center gap-1.5 text-sm text-violet-400 hover:text-violet-300">
            New <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
        {loading ? (
          <div className="space-y-3">
            {[1, 2].map(i => <div key={i} className="h-16 animate-pulse rounded-lg bg-gray-800/50" />)}
          </div>
        ) : workflows.length === 0 ? (
          <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-gray-700/60 bg-gray-900/30 py-10 text-center">
            <Network className="h-8 w-8 text-gray-600" />
            <p className="text-sm text-gray-500">No workflows yet. Try the Orchestration Dashboard.</p>
            <Link to="/orchestration" className="inline-flex items-center gap-2 rounded-xl bg-violet-600 px-4 py-2 text-sm font-semibold text-white hover:bg-violet-500">
              <Network className="h-4 w-4" /> Create Workflow
            </Link>
          </div>
        ) : (
          <div className="space-y-2">
            {workflows.slice(0, 5).map(wf => (
              <WorkflowHistoryItem
                key={wf.id}
                workflow={wf}
                onClick={() => navigate('/orchestration')}
              />
            ))}
          </div>
        )}
      </section>

      {/* Recent single tasks */}
      {tasks.length > 0 && (
        <section id="tasks">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-lg font-semibold text-white">Recent Single Tasks</h2>
            <Link to="/workspace" className="flex items-center gap-1.5 text-sm text-violet-400 hover:text-violet-300">
              New <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
          <div className="space-y-2">
            {tasks.slice(0, 5).map(task => (
              <TaskHistoryItem key={task.id} task={task} onClick={() => {}} />
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
