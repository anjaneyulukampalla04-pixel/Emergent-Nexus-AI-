import { useCallback, useEffect, useState } from 'react';
import { Network, History, Sparkles } from 'lucide-react';
import { createWorkflow, getWorkflows } from '../services/api';
import { TaskInput } from '../components/TaskInput';
import { WorkflowView } from '../components/WorkflowView';
import { WorkflowHistoryItem } from '../components/WorkflowHistoryItem';
import type { Workflow } from '../types/workflow';

export function OrchestrationDashboard() {
  const [activeWorkflowId, setActiveWorkflowId] = useState<string | null>(null);
  const [workflows, setWorkflows]               = useState<Workflow[]>([]);
  const [isLoading, setIsLoading]               = useState(false);
  const [errorMsg, setErrorMsg]                 = useState<string | null>(null);
  const [activeTrack, setActiveTrack]           = useState<'all' | 'dev' | 'business' | 'ops'>('all');

  useEffect(() => {
    getWorkflows(0, 50)
      .then(res => setWorkflows(res.workflows))
      .catch(() => setWorkflows([]));
  }, []);

  const handleSubmit = useCallback(async (description: string) => {
    setIsLoading(true);
    setErrorMsg(null);
    try {
      const wf = await createWorkflow({ description });
      setWorkflows(prev => [wf, ...prev]);
      setActiveWorkflowId(wf.id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to create workflow.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const handleHistoryClick = (wf: Workflow) => {
    setActiveWorkflowId(wf.id);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const sampleScenarios = [
    {
      title: '🖥️ Autonomous Dev Team',
      prompt: 'Build a todo list web application with frontend, backend REST API, database schema, and test suite.',
    },
    {
      title: '📊 Business Intelligence',
      prompt: 'Plan a specialty coffee shop startup in Mumbai with market sizing, financial projections, launch strategy, and pitch deck outline.',
    },
    {
      title: '🔬 Research & Analysis',
      prompt: 'Research quantum computing algorithms and compare NISQ era vs fault-tolerant approaches with key milestones.',
    },
  ];

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      {/* Page header */}
      <div className="mb-7 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-500/15 ring-1 ring-violet-500/30">
          <Network className="h-5 w-5 text-violet-400" />
        </div>
        <div>
          <h1 className="text-xl font-bold text-white">Orchestration Dashboard</h1>
          <p className="text-sm text-gray-500">
            Submit a goal — the Orchestrator decomposes it across specialized domain agents
          </p>
        </div>
      </div>

      {errorMsg && (
        <div className="mb-5 rounded-lg border border-red-500/30 bg-red-500/5 px-4 py-3 text-sm text-red-300">
          {errorMsg}
        </div>
      )}

      {/* Flagship Scenarios Quick Select */}
      <div className="mb-6 rounded-2xl border border-violet-500/20 bg-gradient-to-r from-violet-950/20 to-indigo-950/20 p-4">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-violet-400">
          <Sparkles className="h-3.5 w-3.5" /> Flagship Domain Demonstrations
        </div>
        <div className="mt-2.5 grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          {sampleScenarios.map(s => (
            <button
              key={s.title}
              onClick={() => handleSubmit(s.prompt)}
              disabled={isLoading}
              className="flex flex-col text-left rounded-xl border border-gray-800 bg-gray-900/60 p-3 hover:border-violet-500/40 hover:bg-violet-950/20 transition-all text-xs"
            >
              <span className="font-semibold text-white">{s.title}</span>
              <span className="mt-1 text-[11px] text-gray-400 line-clamp-2">{s.prompt}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[1fr_1.6fr]">
        {/* Left — input + agent config */}
        <div className="flex flex-col gap-5">
          <div className="rounded-xl border border-gray-800/60 bg-gray-900/60 p-5">
            <h2 className="mb-1 text-sm font-semibold uppercase tracking-wider text-gray-500">New Workflow</h2>
            <p className="mb-4 text-xs text-gray-600">
              Describe a compound goal and the Orchestrator will plan the agent workflow.
            </p>
            <TaskInput onSubmit={handleSubmit} isLoading={isLoading} />
          </div>

          {/* Agent Roster with domain tracks */}
          <div className="rounded-xl border border-gray-800/60 bg-gray-900/60 p-5">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-gray-500">Agent Roster</h2>
              <div className="flex gap-1">
                {(['all', 'dev', 'business', 'ops'] as const).map(tab => (
                  <button
                    key={tab}
                    onClick={() => setActiveTrack(tab)}
                    className={`rounded px-1.5 py-0.5 text-[10px] uppercase font-semibold transition-all ${
                      activeTrack === tab
                        ? 'bg-violet-600 text-white'
                        : 'text-gray-500 hover:text-gray-300'
                    }`}
                  >
                    {tab}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
              {[
                { track: 'dev', emoji: '🖥️', name: 'Frontend Developer', desc: 'React/TS components' },
                { track: 'dev', emoji: '⚙️', name: 'Backend Developer', desc: 'FastAPI services & endpoints' },
                { track: 'dev', emoji: '🗄️', name: 'Database Architect', desc: 'Schemas & migrations' },
                { track: 'dev', emoji: '🧪', name: 'QA Engineer', desc: 'Pytest test suites' },
                { track: 'business', emoji: '📊', name: 'Market Researcher', desc: 'TAM/SAM/SOM & competitors' },
                { track: 'business', emoji: '💰', name: 'Financial Analyst', desc: '3-year P&L & unit economics' },
                { track: 'business', emoji: '🗺️', name: 'Strategy Planner', desc: 'GTM & launch roadmap' },
                { track: 'business', emoji: '🎤', name: 'Pitch Designer', desc: '12-slide pitch deck' },
                { track: 'ops', emoji: '📡', name: 'Workflow Monitor', desc: 'Execution quality & error flags' },
                { track: 'ops', emoji: '🔍', name: 'Output Evaluator', desc: '5-dimension quality rubric' },
                { track: 'general', emoji: '🔍', name: 'Research Agent', desc: 'Facts & comparative analysis' },
                { track: 'general', emoji: '🎨', name: 'Designer Agent', desc: 'Creative concepts & briefs' },
                { track: 'general', emoji: '💻', name: 'Developer Agent', desc: 'Code & implementations' },
              ]
                .filter(a => activeTrack === 'all' || a.track === activeTrack || (activeTrack === 'ops' && a.track === 'ops'))
                .map(a => (
                  <div key={a.name} className="flex items-center gap-3 rounded-lg border border-gray-800/40 bg-gray-900/40 px-3 py-2">
                    <span className="text-base">{a.emoji}</span>
                    <div>
                      <p className="text-xs font-semibold text-gray-300">{a.name}</p>
                      <p className="text-[11px] text-gray-500">{a.desc}</p>
                    </div>
                  </div>
                ))}
            </div>
          </div>
        </div>

        {/* Right — active workflow view */}
        <div className="flex flex-col gap-5">
          {activeWorkflowId ? (
            <div className="rounded-xl border border-gray-800/60 bg-gray-900/60 p-5">
              <h2 className="mb-4 text-sm font-semibold uppercase tracking-wider text-gray-500">Live Execution</h2>
              <WorkflowView workflowId={activeWorkflowId} />
            </div>
          ) : (
            <div className="flex h-full min-h-[300px] flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-gray-700/50 bg-gray-900/30 text-center">
              <Network className="h-8 w-8 text-gray-600" />
              <p className="text-sm text-gray-500">Submit a workflow to see agent execution here…</p>
            </div>
          )}
        </div>
      </div>

      {/* Workflow history */}
      {workflows.length > 0 && (
        <section className="mt-10">
          <div className="mb-4 flex items-center gap-2 text-sm font-semibold text-gray-400">
            <History className="h-4 w-4" />
            <span>Workflow History ({workflows.length})</span>
          </div>
          <div className="space-y-2">
            {workflows.map(wf => (
              <WorkflowHistoryItem key={wf.id} workflow={wf} onClick={handleHistoryClick} />
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
