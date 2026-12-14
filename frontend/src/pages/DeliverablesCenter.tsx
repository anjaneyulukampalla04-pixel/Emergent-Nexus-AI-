import { useEffect, useState } from 'react';
import {
  FolderArchive,
  FileText,
  FileCode,
  Download,
  Filter,
  RefreshCw,
  Eye,
  CheckCircle2,
  AlertTriangle,
  Calendar,
  Upload,
  Play,
} from 'lucide-react';
import { getProjects, uploadDeliverableVersion, downloadDeliverable, exportProjectDeliverables, startPythonValidation, startViteValidation, startNodeValidation, getProjectValidation, getProjectValidations, createValidationRepairProposal, getValidationRepairProposals, approveValidationRepairProposal, rejectValidationRepairProposal } from '../services/api';
import type { ProjectValidationResult, ValidationRepairProposal } from '../services/api';
import type { Project, Deliverable } from '../types/project';

export function DeliverablesCenter() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [filterScenario, setFilterScenario] = useState<string>('all');
  const [previewContent, setPreviewContent] = useState<{ filename: string; text: string } | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [busyArtifact, setBusyArtifact] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState('');
  const [validationResults, setValidationResults] = useState<Record<string, ProjectValidationResult>>({});
  const [repairProposals, setRepairProposals] = useState<Record<string, ValidationRepairProposal[]>>({});

  const saveBlob = (blob: Blob, filename: string) => {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const fetchProjects = async (showLoading = true) => {
    if (showLoading) setLoading(true);
    try {
      const scenarioParam = filterScenario === 'all' ? undefined : filterScenario;
      const res = await getProjects(0, 50, scenarioParam);
      setProjects(res.projects);
      const projectResults = await Promise.all(res.projects.filter((project) => project.scenario === 'dev').map(async (project) => {
        try {
          const [validationData, proposalData] = await Promise.all([
            getProjectValidations(project.id),
            getValidationRepairProposals(project.id),
          ]);
          return { projectId: project.id, validations: validationData.validations, proposals: proposalData.proposals };
        } catch {
          return { projectId: project.id, validations: [], proposals: [] };
        }
      }));
      setRepairProposals(Object.fromEntries(projectResults.map((item) => [item.projectId, item.proposals])));
      setValidationResults((current) => {
        const next = { ...current };
        for (const { projectId, validations } of projectResults) {
          for (const result of validations) {
            const key = `${projectId}:${result.project_type || 'python'}`;
            const existing = next[key];
            const resultTime = result.completed_at || result.created_at || '';
            const existingTime = existing?.completed_at || existing?.created_at || '';
            if (!existing || resultTime >= existingTime) next[key] = result;
          }
        }
        return next;
      });
    } catch {
      setProjects([]);
      setRepairProposals({});
    } finally {
      if (showLoading) setLoading(false);
    }
  };

  useEffect(() => {
    fetchProjects();
  }, [filterScenario]);

  useEffect(() => {
    const activeValidations = Object.values(validationResults).some((result) => result.status === 'queued' || result.status === 'running');
    if (!activeValidations) return;
    const timer = window.setInterval(() => { void fetchProjects(false); }, 2500);
    return () => window.clearInterval(timer);
  }, [validationResults]);

  const handlePreview = async (projectId: string, filename: string) => {
    setPreviewLoading(true);
    try {
      const blob = await downloadDeliverable(projectId, filename);
      const text = await blob.text();
      setPreviewContent({ filename, text });
    } catch {
      setPreviewContent({ filename, text: 'Failed to load preview.' });
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleVersionUpload = async (projectId: string, filename: string, file?: File) => {
    if (!file) return;
    setBusyArtifact(`${projectId}:${filename}`);
    setActionMessage('');
    try {
      const result = await uploadDeliverableVersion(projectId, filename, file);
      setActionMessage(`Uploaded ${result.filename} (version ${result.version_number}).`);
      await fetchProjects();
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : 'Version upload failed.');
    } finally {
      setBusyArtifact(null);
    }
  };

  const handleProjectExport = async (projectId: string, projectName: string) => {
    setBusyArtifact(`export:${projectId}`);
    setActionMessage('');
    try {
      saveBlob(await exportProjectDeliverables(projectId), `${projectName.replace(/[^A-Za-z0-9._-]+/g, '_')}-deliverables.zip`);
      setActionMessage(`Exported deliverables for ${projectName}.`);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : 'Project export failed.');
    } finally {
      setBusyArtifact(null);
    }
  };

  const handleValidation = async (projectId: string, projectName: string, type: 'python' | 'vite' | 'node') => {
    const resultKey = `${projectId}:${type}`;
    setBusyArtifact(`validate:${resultKey}`);
    const label = type === 'python' ? 'Python tests' : type === 'vite' ? 'Vite build' : 'Node tests';
    setActionMessage(`Queued ${label} in the isolated runner…`);
    try {
      const { validation_id } = type === 'python'
        ? await startPythonValidation(projectId)
        : type === 'vite' ? await startViteValidation(projectId) : await startNodeValidation(projectId);
      setValidationResults((current) => ({ ...current, [resultKey]: { validation_id, project_id: projectId, project_type: type, status: 'queued' } }));
      for (let attempt = 0; attempt < 220; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
        const result = await getProjectValidation(projectId, validation_id);
        if (result.status === 'queued' || result.status === 'running') continue;
        setValidationResults((current) => ({ ...current, [resultKey]: result }));
        setActionMessage(`${label} validation ${result.status} for ${projectName}.`);
        await fetchProjects();
        return;
      }
      setActionMessage('Validation is still running. The report will be saved when the check finishes.');
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : 'Validation could not run.');
    } finally {
      setBusyArtifact(null);
    }
  };

  const handleRepairProposal = async (projectId: string, validationId: string) => {
    setBusyArtifact(`repair:${projectId}:${validationId}`);
    setActionMessage('Preparing a repair proposal with the configured AI provider…');
    try {
      const proposal = await createValidationRepairProposal(projectId, validationId);
      setRepairProposals((current) => ({
        ...current,
        [projectId]: [...(current[projectId] || []).filter((item) => item.proposal_id !== proposal.proposal_id), proposal],
      }));
      setActionMessage(`Repair proposal ready for review. No changed code has been run.`);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : 'Could not prepare an AI repair proposal.');
    } finally {
      setBusyArtifact(null);
    }
  };

  const handleApproveRepair = async (projectId: string, projectName: string, proposal: ValidationRepairProposal) => {
    const resultKey = `${projectId}:${proposal.project_type}`;
    setBusyArtifact(`approve-repair:${proposal.proposal_id}`);
    setActionMessage('Approved. Queuing the changed archive in the isolated validation runner…');
    try {
      const queued = await approveValidationRepairProposal(projectId, proposal.proposal_id);
      setRepairProposals((current) => ({
        ...current,
        [projectId]: (current[projectId] || []).filter((item) => item.proposal_id !== proposal.proposal_id),
      }));
      for (let attempt = 0; attempt < 220; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
        const result = await getProjectValidation(projectId, queued.validation_id);
        if (result.status === 'queued' || result.status === 'running') continue;
        setValidationResults((current) => ({ ...current, [resultKey]: result }));
        setRepairProposals((current) => ({
          ...current,
          [projectId]: (current[projectId] || []).filter((item) => item.proposal_id !== proposal.proposal_id),
        }));
        setActionMessage(`Approved repair validation ${result.status} for ${projectName}. Candidate: ${queued.candidate_filename}.`);
        await fetchProjects();
        return;
      }
      setActionMessage(`Repair validation is still running. Candidate ${queued.candidate_filename} is saved in Deliverables.`);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : 'Could not approve and validate the repair.');
    } finally {
      setBusyArtifact(null);
    }
  };

  const handleRejectRepair = async (projectId: string, proposalId: string) => {
    setBusyArtifact(`reject-repair:${proposalId}`);
    try {
      await rejectValidationRepairProposal(projectId, proposalId);
      setRepairProposals((current) => ({
        ...current,
        [projectId]: (current[projectId] || []).filter((item) => item.proposal_id !== proposalId),
      }));
      setActionMessage('Repair proposal rejected. No changed code was created or run.');
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : 'Could not reject the repair proposal.');
    } finally {
      setBusyArtifact(null);
    }
  };

  const getFileIcon = (fileType: string) => {
    switch (fileType.toLowerCase()) {
      case 'zip':
        return <FolderArchive className="h-5 w-5 text-amber-400" />;
      case 'pdf':
        return <FileText className="h-5 w-5 text-rose-400" />;
      case 'pptx':
        return <FileText className="h-5 w-5 text-orange-400" />;
      case 'xlsx':
      case 'csv':
        return <FileText className="h-5 w-5 text-emerald-400" />;
      case 'md':
        return <FileCode className="h-5 w-5 text-indigo-400" />;
      default:
        return <FileText className="h-5 w-5 text-emerald-400" />;
    }
  };

  const formatBytes = (bytes?: number) => {
    if (!bytes) return '—';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      {/* Header */}
      <div className="mb-8 flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <div className="flex items-center gap-2 text-violet-400">
            <FolderArchive className="h-5 w-5" />
            <span className="text-xs font-semibold uppercase tracking-wider">Artifact Repository</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold text-white sm:text-3xl">Deliverables Center</h1>
          <p className="mt-1 text-sm text-gray-400">
            Preview, version, and download all generated software packages, business plans, reports, and models.
          </p>
        </div>
        <button
          onClick={() => { void fetchProjects(); }}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-xl border border-gray-700 bg-gray-800/80 px-4 py-2 text-sm font-medium text-gray-300 hover:border-gray-600 hover:text-white"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>
      {actionMessage && <div role="status" className="mb-4 rounded-lg border border-gray-700 bg-gray-900 px-4 py-2 text-sm text-gray-300">{actionMessage}</div>}

      {/* Filter Tabs */}
      <div className="mb-6 flex flex-wrap items-center gap-2 border-b border-gray-800 pb-4">
        <Filter className="h-4 w-4 text-gray-500" />
        {[
          { id: 'all', label: 'All Artifacts' },
          { id: 'dev', label: '🖥️ Software Development' },
          { id: 'business', label: '📊 Business Intelligence' },
          { id: 'agentops', label: '📡 AgentOps & General' },
        ].map((tab) => (
          <button
            key={tab.id}
            onClick={() => setFilterScenario(tab.id)}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-all ${
              filterScenario === tab.id
                ? 'bg-violet-600 text-white shadow-sm shadow-violet-500/30'
                : 'text-gray-400 hover:bg-gray-800 hover:text-gray-200'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Projects and Deliverables List */}
      {loading ? (
        <div className="space-y-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-32 animate-pulse rounded-2xl bg-gray-900/40 border border-gray-800" />
          ))}
        </div>
      ) : projects.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-gray-800 bg-gray-900/20 py-16 text-center">
          <FolderArchive className="h-10 w-10 text-gray-600" />
          <h3 className="mt-3 text-base font-medium text-gray-300">No deliverables generated yet</h3>
          <p className="mt-1 max-w-sm text-xs text-gray-500">
            Run an autonomous development or business workflow in the Orchestration Dashboard to automatically generate deliverables.
          </p>
        </div>
      ) : (
        <div className="space-y-6">
          {projects.map((proj) => (
            <div
              key={proj.id}
              className="rounded-2xl border border-gray-800/80 bg-gray-900/60 p-6 shadow-xl backdrop-blur-sm transition-all hover:border-gray-700/80"
            >
              <div className="mb-4 flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
                <div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                        proj.scenario === 'dev'
                          ? 'bg-blue-500/20 text-blue-300 border border-blue-500/30'
                          : proj.scenario === 'business'
                          ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                          : 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                      }`}
                    >
                      {proj.scenario === 'dev'
                        ? 'Autonomous Dev'
                        : proj.scenario === 'business'
                        ? 'Business Intelligence'
                        : 'General Project'}
                    </span>
                    <span className="flex items-center gap-1 text-xs text-gray-500">
                      <Calendar className="h-3 w-3" />
                      {new Date(proj.created_at).toLocaleDateString()}
                    </span>
                  </div>
                  <h3 className="mt-2 text-lg font-bold text-white">{proj.name}</h3>
                  {proj.description && (
                    <p className="mt-1 text-xs text-gray-400 line-clamp-2">{proj.description}</p>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {proj.scenario === 'dev' && proj.deliverables.some((item) => item.filename === 'source_code.zip') && (
                    <>
                      <button
                        onClick={() => handleValidation(proj.id, proj.name, 'python')}
                        disabled={busyArtifact === `validate:${proj.id}:python`}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-violet-500/40 bg-violet-500/10 px-3 py-1.5 text-xs text-violet-200 disabled:opacity-50"
                      ><Play className="h-3.5 w-3.5" />{busyArtifact === `validate:${proj.id}:python` ? 'Checking…' : 'Validate Python'}</button>
                      <button
                        onClick={() => handleValidation(proj.id, proj.name, 'vite')}
                        disabled={busyArtifact === `validate:${proj.id}:vite`}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs text-cyan-200 disabled:opacity-50"
                      ><Play className="h-3.5 w-3.5" />{busyArtifact === `validate:${proj.id}:vite` ? 'Building…' : 'Validate Vite'}</button>
                      <button
                        onClick={() => handleValidation(proj.id, proj.name, 'node')}
                        disabled={busyArtifact === `validate:${proj.id}:node`}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs text-emerald-200 disabled:opacity-50"
                      ><Play className="h-3.5 w-3.5" />{busyArtifact === `validate:${proj.id}:node` ? 'Testing…' : 'Validate Node'}</button>
                    </>
                  )}
                  <button
                    onClick={() => handleProjectExport(proj.id, proj.name)}
                    disabled={busyArtifact === `export:${proj.id}` || proj.deliverables.length === 0}
                    className="rounded-lg border border-gray-700 bg-gray-800 px-3 py-1.5 text-xs text-gray-200 disabled:opacity-50"
                  >{busyArtifact === `export:${proj.id}` ? 'Preparing…' : 'Export ZIP'}</button>
                  {proj.status === 'review_required' ? (
                    <span className="inline-flex items-center gap-1 text-xs text-amber-300">
                      <AlertTriangle className="h-3.5 w-3.5" /> Review required · build not verified
                    </span>
                  ) : proj.status === 'completed' ? (
                    <span className="inline-flex items-center gap-1 text-xs text-emerald-400">
                      <CheckCircle2 className="h-3.5 w-3.5" /> Complete
                    </span>
                  ) : (
                      <span className="text-xs text-gray-400">{proj.status.replace(/_/g, ' ')}</span>
                  )}
                </div>
              </div>

              {(['python', 'vite', 'node'] as const).map((type) => {
                const result = validationResults[`${proj.id}:${type}`];
                if (!result) return null;
                const proposal = (repairProposals[proj.id] || []).find((item) => item.validation_id === result.validation_id);
                return (
                  <div key={type} className="mt-4 rounded-xl border border-gray-800 bg-gray-950/60 p-4 text-sm" aria-live="polite">
                    <div className="font-semibold text-gray-100">{type === 'python' ? 'Python validation' : type === 'vite' ? 'Vite validation' : 'Node validation'}: {result.status}</div>
                    {result.repair_proposal_id && <div className="mt-1 text-xs text-emerald-300">Approved repair candidate checked: {result.source_filename || 'repair archive'}</div>}
                    {result.scope && <div className="mt-1 text-xs text-gray-500">Scope: {result.scope}</div>}
                    {type === 'python' ? (
                      <div className="mt-1 text-xs text-gray-400">Syntax: {result.syntax?.status || 'not checked'} · Files: {result.syntax?.files_checked ?? '—'} · Tests: {result.tests?.status || 'not run'}</div>
                    ) : type === 'vite' ? (
                      <div className="mt-1 text-xs text-gray-400">TypeScript: {result.typecheck?.status || 'not checked'} · Vite build: {result.build?.status || 'not run'} · Source files: {result.source_files_checked ?? '—'}</div>
                    ) : (
                      <div className="mt-1 text-xs text-gray-400">Node tests: {result.tests?.status || 'not run'} · JavaScript files: {result.source_files_checked ?? '—'}</div>
                    )}
                    {result.message && <p className="mt-2 text-xs text-amber-300">{result.message}</p>}
                    {(result.tests?.output || result.typecheck?.output || result.build?.output) && <pre className="mt-3 max-h-56 overflow-auto whitespace-pre-wrap rounded-lg bg-black/30 p-3 text-xs text-gray-300">{[result.tests?.output, result.typecheck?.output, result.build?.output].filter(Boolean).join('\n\n')}</pre>}
                    {result.status === 'failed' && !proposal && (
                      <div className="mt-3 rounded-lg border border-violet-500/30 bg-violet-950/20 p-3">
                        <p className="text-xs text-gray-300">Ask the configured AI provider to suggest a small code repair. This may use provider quota. The suggestion is reviewed by you; it will not run until you approve it.</p>
                        <button
                          onClick={() => void handleRepairProposal(proj.id, result.validation_id)}
                          disabled={busyArtifact === `repair:${proj.id}:${result.validation_id}`}
                          className="mt-2 rounded-lg border border-violet-500/50 bg-violet-600/20 px-3 py-1.5 text-xs font-medium text-violet-100 disabled:opacity-50"
                        >{busyArtifact === `repair:${proj.id}:${result.validation_id}` ? 'Preparing proposal…' : 'Prepare AI repair'}</button>
                      </div>
                    )}
                    {proposal && (
                      <div className="mt-3 rounded-lg border border-amber-500/40 bg-amber-950/20 p-3">
                        <div className="font-semibold text-amber-200">Repair proposal · awaiting your approval</div>
                        <p className="mt-1 text-xs text-gray-300">{proposal.summary}</p>
                        {proposal.changes.map((change) => (
                          <div key={change.path} className="mt-2">
                            <div className="font-mono text-xs text-violet-200">{change.path}</div>
                            <pre className="mt-1 max-h-56 overflow-auto whitespace-pre-wrap rounded bg-black/40 p-2 text-xs text-gray-300">{change.diff || 'No textual differences.'}</pre>
                          </div>
                        ))}
                        <button
                          onClick={() => void handleApproveRepair(proj.id, proj.name, proposal)}
                          disabled={busyArtifact === `approve-repair:${proposal.proposal_id}`}
                          className="mt-3 rounded-lg border border-emerald-500/50 bg-emerald-600/20 px-3 py-1.5 text-xs font-medium text-emerald-100 disabled:opacity-50"
                        >{busyArtifact === `approve-repair:${proposal.proposal_id}` ? 'Validating approved repair…' : 'Approve & validate repair'}</button>
                        <button
                          onClick={() => void handleRejectRepair(proj.id, proposal.proposal_id)}
                          disabled={busyArtifact === `reject-repair:${proposal.proposal_id}` || busyArtifact === `approve-repair:${proposal.proposal_id}`}
                          className="ml-2 mt-3 rounded-lg border border-gray-600 bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-200 disabled:opacity-50"
                        >{busyArtifact === `reject-repair:${proposal.proposal_id}` ? 'Rejecting…' : 'Reject proposal'}</button>
                      </div>
                    )}
                  </div>
                );
              })}

              {(repairProposals[proj.id] || [])
                .filter((proposal) => validationResults[`${proj.id}:${proposal.project_type}`]?.validation_id !== proposal.validation_id)
                .map((proposal) => (
                  <div key={proposal.proposal_id} className="mt-4 rounded-xl border border-amber-500/40 bg-amber-950/20 p-4 text-sm">
                    <div className="font-semibold text-amber-200">Repair proposal · awaiting your approval</div>
                    <p className="mt-1 text-xs text-gray-300">{proposal.summary}</p>
                    {proposal.changes.map((change) => (
                      <div key={change.path} className="mt-2">
                        <div className="font-mono text-xs text-violet-200">{change.path}</div>
                        <pre className="mt-1 max-h-56 overflow-auto whitespace-pre-wrap rounded bg-black/40 p-2 text-xs text-gray-300">{change.diff || 'No textual differences.'}</pre>
                      </div>
                    ))}
                    <button
                      onClick={() => void handleApproveRepair(proj.id, proj.name, proposal)}
                      disabled={busyArtifact === `approve-repair:${proposal.proposal_id}`}
                      className="mt-3 rounded-lg border border-emerald-500/50 bg-emerald-600/20 px-3 py-1.5 text-xs font-medium text-emerald-100 disabled:opacity-50"
                    >{busyArtifact === `approve-repair:${proposal.proposal_id}` ? 'Validating approved repair…' : 'Approve & validate repair'}</button>
                    <button
                      onClick={() => void handleRejectRepair(proj.id, proposal.proposal_id)}
                      disabled={busyArtifact === `reject-repair:${proposal.proposal_id}` || busyArtifact === `approve-repair:${proposal.proposal_id}`}
                      className="ml-2 mt-3 rounded-lg border border-gray-600 bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-200 disabled:opacity-50"
                    >{busyArtifact === `reject-repair:${proposal.proposal_id}` ? 'Rejecting…' : 'Reject proposal'}</button>
                  </div>
                ))}

              {/* Deliverables List */}
              <div className="divide-y divide-gray-800/60 rounded-xl border border-gray-800/60 bg-gray-950/40">
                {proj.deliverables.length === 0 ? (
                  <div className="p-4 text-center text-xs text-gray-500">
                    Packaging in progress or no artifacts registered.
                  </div>
                ) : (
                  proj.deliverables.map((deliv: Deliverable) => (
                    <div
                      key={deliv.id}
                      className="flex flex-col justify-between gap-3 p-3.5 sm:flex-row sm:items-center hover:bg-gray-900/40"
                    >
                      <div className="flex items-center gap-3">
                        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-gray-900 border border-gray-800">
                          {getFileIcon(deliv.file_type)}
                        </div>
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-sm font-semibold text-gray-200">{deliv.filename}</span>
                            <span className="rounded bg-gray-800 px-1.5 py-0.5 text-[10px] font-medium text-gray-400 uppercase">
                              {deliv.file_type}
                            </span>
                          </div>
                          <div className="mt-0.5 flex items-center gap-2 text-xs text-gray-500">
                            {deliv.label && <span>{deliv.label}</span>}
                            <span>· v{deliv.version_number || 1}</span>
                            <span>·</span>
                            <span>{formatBytes(deliv.size_bytes)}</span>
                            {deliv.agent_role && (
                              <>
                                <span>·</span>
                                <span className="text-violet-400">by {deliv.agent_role}</span>
                              </>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        <label htmlFor={`version-${deliv.id}`} className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-gray-700 bg-gray-800/60 px-3 py-1.5 text-xs font-medium text-gray-300 hover:bg-gray-800 ${busyArtifact === `${proj.id}:${deliv.filename}` ? 'pointer-events-none opacity-50' : ''}`}>
                          <Upload className="h-3.5 w-3.5" /> {busyArtifact === `${proj.id}:${deliv.filename}` ? 'Uploading…' : 'New version'}
                        </label>
                        <input id={`version-${deliv.id}`} className="hidden" type="file" accept={`.${deliv.file_type}`} onChange={(event) => { void handleVersionUpload(proj.id, deliv.filename, event.target.files?.[0]); event.currentTarget.value = ''; }} />
                        {['md', 'json', 'txt'].includes(deliv.file_type.toLowerCase()) && (
                          <button
                            onClick={() => handlePreview(proj.id, deliv.filename)}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-700 bg-gray-800/60 px-3 py-1.5 text-xs font-medium text-gray-300 hover:bg-gray-800 hover:text-white"
                          >
                            <Eye className="h-3.5 w-3.5" /> Preview
                          </button>
                        )}
                        <button
                          onClick={async () => { try { saveBlob(await downloadDeliverable(proj.id, deliv.filename), deliv.filename); } catch (error) { setActionMessage(error instanceof Error ? error.message : 'Download failed.'); } }}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-medium text-white shadow-sm hover:bg-violet-500"
                        >
                          <Download className="h-3.5 w-3.5" /> Download
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Preview Modal */}
      {previewContent && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="flex max-h-[85vh] w-full max-w-3xl flex-col rounded-2xl border border-gray-700 bg-gray-900 shadow-2xl">
            <div className="flex items-center justify-between border-b border-gray-800 px-6 py-4">
              <div className="flex items-center gap-2">
                <FileCode className="h-5 w-5 text-indigo-400" />
                <h3 className="font-mono text-sm font-semibold text-white">{previewContent.filename}</h3>
              </div>
              <button
                onClick={() => setPreviewContent(null)}
                className="rounded-lg p-1 text-gray-400 hover:bg-gray-800 hover:text-white"
              >
                ✕
              </button>
            </div>
            <div className="overflow-y-auto p-6 font-mono text-xs leading-relaxed text-gray-300">
              {previewLoading ? (
                <div className="py-12 text-center text-gray-500">Loading preview...</div>
              ) : (
                <pre className="whitespace-pre-wrap">{previewContent.text}</pre>
              )}
            </div>
            <div className="border-t border-gray-800 px-6 py-3 text-right">
              <button
                onClick={() => setPreviewContent(null)}
                className="rounded-lg bg-gray-800 px-4 py-1.5 text-xs font-medium text-gray-200 hover:bg-gray-700"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
