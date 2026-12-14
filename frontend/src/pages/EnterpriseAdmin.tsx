import { useEffect, useState } from 'react';
import {
  Building2,
  Shield,
  DollarSign,
  KeyRound,
  UserCheck,
  Users,
  CheckCircle2,
  AlertTriangle,
  Cpu,
  Lock,
  FileCheck2,
  Server,
} from 'lucide-react';
import { useEnterprise } from '../context/EnterpriseContext';
import { LLMProviderManager } from '../components/LLMProviderManager';
import {
  createOrg,
  createWorkspace,
  getAgentConfigs,
  getAgentModels,
  getAuditLogs,
  getCostAnalytics,
  getGovernancePolicy,
  getOrgs,
  getQueueTelemetry,
  getSecrets,
  getSsoProviders,
  getWorkspaceMembers,
  inviteWorkspaceMember,
  loginUser,
  registerUser,
  setAgentModel,
  startSsoIdentityLink,
  storeSecret,
  updateGovernancePolicy,
  verifyAuditChain,
} from '../services/api';
import type {
  AgentModelConfig,
  AuditLog,
  AuditVerifyResult,
  CostAnalytics,
  GovernancePolicy,
  Organization,
  QueueTelemetry,
  SecretMetadata,
  WorkspaceMember,
} from '../types/enterprise';

type TabId = 'teams' | 'governance' | 'providers' | 'costs' | 'security' | 'account';

export function EnterpriseAdmin() {
  const { user, workspaceId, workspaces, setWorkspaceId, setAuthSession, logout, refreshWorkspaces } =
    useEnterprise();

  const [tab, setTab] = useState<TabId>(() =>
    new URLSearchParams(window.location.search).get('tab') === 'providers' ? 'providers' : 'teams'
  );
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Teams & Workspaces state
  const [orgs, setOrgs] = useState<Organization[]>([]);
  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [orgName, setOrgName] = useState('');
  const [wsName, setWsName] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<'admin' | 'editor' | 'reader'>('editor');
  const [inviteLink, setInviteLink] = useState<string | null>(null);

  // Governance & Models state
  const [policy, setPolicy] = useState<GovernancePolicy | null>(null);
  const [agentModels, setAgentModels] = useState<AgentModelConfig[]>([]);
  const [availableRoles, setAvailableRoles] = useState<string[]>([]);
  const [selectedRole, setSelectedRole] = useState('developer');
  const [modelName, setModelName] = useState('gpt-4o-mini');
  const [modelProvider, setModelProvider] = useState('openai');
  const [modelVersion, setModelVersion] = useState('v1');

  // Cost & Queue state
  const [costData, setCostData] = useState<CostAnalytics | null>(null);
  const [queueStats, setQueueStats] = useState<QueueTelemetry | null>(null);

  // Security & Audit state
  const [secrets, setSecrets] = useState<SecretMetadata[]>([]);
  const [secretKey, setSecretKey] = useState('');
  const [secretVal, setSecretVal] = useState('');
  const [auditLogs, setAuditLogs] = useState<AuditLog[]>([]);
  const [verifyRes, setVerifyRes] = useState<AuditVerifyResult | null>(null);
  const [ssoInfo, setSsoInfo] = useState<{ require_auth: boolean; providers: Array<{ type: string; name: string; configured: boolean; login_url?: string | null; issuer_url?: string | null }> } | null>(null);

  // Auth form state
  const [authMode, setAuthMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');

  const notify = (msg: string, isError = false) => {
    if (isError) {
      setErrorMsg(msg);
      setStatusMsg(null);
    } else {
      setStatusMsg(msg);
      setErrorMsg(null);
    }
  };

  const loadAll = async () => {
    try {
      const [o, m, pol, mods, rolesRes, costs, q, logs, sso] = await Promise.all([
        getOrgs().catch(() => []),
        getWorkspaceMembers(workspaceId).catch(() => []),
        getGovernancePolicy().catch(() => null),
        getAgentModels().catch(() => []),
        getAgentConfigs().catch(() => ({ agents: [] })),
        getCostAnalytics().catch(() => null),
        getQueueTelemetry().catch(() => null),
        getAuditLogs(30).catch(() => []),
        getSsoProviders().catch(() => null),
      ]);
      setOrgs(o);
      setMembers(m);
      setPolicy(pol);
      setAgentModels(mods);
      setAvailableRoles(rolesRes.agents.map((a) => a.role));
      setCostData(costs);
      setQueueStats(q);
      setAuditLogs(logs);
      setSsoInfo(sso);
      getSecrets().then(setSecrets).catch(() => setSecrets([]));
    } catch { /* ignore */ }
  };

  useEffect(() => {
    loadAll();
  }, [workspaceId, user]);

  const handleCreateOrg = async () => {
    if (!orgName.trim()) return;
    try {
      const slug = orgName.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-');
      await createOrg({ name: orgName.trim(), slug, sso_provider: 'oidc' });
      setOrgName('');
      notify(`Organization "${orgName}" created.`);
      await loadAll();
    } catch (e: any) {
      notify(e?.detail || e?.message || 'Failed to create organization', true);
    }
  };

  const handleCreateWorkspace = async () => {
    if (!wsName.trim()) return;
    try {
      const slug = wsName.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-');
      const ws = await createWorkspace({
        name: wsName.trim(),
        slug,
        organization_id: orgs[0]?.id,
      });
      setWsName('');
      await refreshWorkspaces();
      setWorkspaceId(ws.id);
      notify(`Workspace "${ws.name}" created and activated.`);
    } catch (e: any) {
      notify(e?.detail || e?.message || 'Failed to create workspace', true);
    }
  };

  const handleInvite = async () => {
    if (!inviteEmail.trim()) return;
    try {
      const result = await inviteWorkspaceMember(workspaceId, { email: inviteEmail.trim(), role: inviteRole });
      setInviteEmail('');
      setInviteLink(result.invitation_url ?? null);
      notify(result.message);
      await loadAll();
    } catch (e: any) {
      notify(e?.detail || e?.message || 'Invite failed (Admin role required)', true);
    }
  };

  const handlePolicySave = async () => {
    if (!policy) return;
    try {
      const updated = await updateGovernancePolicy(policy);
      setPolicy(updated);
      notify('Governance policy updated.');
    } catch (e: any) {
      notify(e?.detail || e?.message || 'Failed to update policy', true);
    }
  };

  const handleSaveModelVersion = async () => {
    try {
      await setAgentModel(selectedRole, {
        provider: modelProvider,
        model_name: modelName,
        model_version: modelVersion,
        temperature: 0.7,
      });
      notify(`Updated ${selectedRole} to ${modelProvider}/${modelName} (${modelVersion}).`);
      await loadAll();
    } catch (e: any) {
      notify(e?.detail || e?.message || 'Model update rejected by governance policy', true);
    }
  };

  const handleStoreSecret = async () => {
    if (!secretKey.trim() || !secretVal.trim()) return;
    try {
      await storeSecret(secretKey.trim(), secretVal.trim());
      setSecretKey('');
      setSecretVal('');
      notify('Secret encrypted and stored safely at rest.');
      await loadAll();
    } catch (e: any) {
      notify(e?.detail || e?.message || 'Failed to store secret', true);
    }
  };

  const handleVerifyAudit = async () => {
    try {
      const res = await verifyAuditChain();
      setVerifyRes(res);
      notify(
        res.valid
          ? `Audit chain verified intact (${res.checked_records} records).`
          : `Tampering detected at record ${res.broken_at_id}!`,
        !res.valid
      );
    } catch (e: any) {
      notify(e?.detail || 'Verification failed', true);
    }
  };

  const handleAuthSubmit = async () => {
    try {
      const res =
        authMode === 'register'
          ? await registerUser({ email, full_name: fullName || email, password })
          : await loginUser({ email, password });
      setAuthSession(res.access_token, res.user);
      notify(`Signed in as ${res.user.email} (${res.user.role}).`);
    } catch (e: any) {
      notify(e?.detail || e?.message || 'Authentication failed', true);
    }
  };

  const handleSsoIdentityLink = async (provider: string) => {
    try {
      const result = await startSsoIdentityLink(provider);
      window.location.assign(result.authorization_url);
    } catch (e: any) {
      notify(e?.detail || e?.message || 'Could not start identity linking', true);
    }
  };

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      {/* Header */}
      <div className="mb-6 flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <div className="flex items-center gap-2 text-violet-400">
            <Building2 className="h-5 w-5" />
            <span className="text-xs font-semibold uppercase tracking-wider">Phase 4 · Enterprise Hardening</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold text-white sm:text-3xl">Enterprise Admin Console</h1>
          <p className="mt-1 text-sm text-gray-400">
            Multi-tenant workspaces, RBAC team permissions, AI governance policies, model versioning, cost analytics & audit logs.
          </p>
        </div>
        <div className="rounded-xl border border-gray-800 bg-gray-900/80 px-4 py-2 text-xs text-gray-300">
          Active Workspace: <span className="font-mono font-semibold text-violet-300">{workspaceId}</span>
        </div>
      </div>

      {/* Feedback banners */}
      {statusMsg && (
        <div className="mb-5 flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-300">
          <CheckCircle2 className="h-4 w-4 shrink-0" /> {statusMsg}
        </div>
      )}
      {errorMsg && (
        <div className="mb-5 flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-300">
          <AlertTriangle className="h-4 w-4 shrink-0" /> {errorMsg}
        </div>
      )}

      {/* Tabs */}
      <div className="mb-6 flex flex-wrap gap-2 border-b border-gray-800 pb-3">
        {[
          { id: 'teams', label: 'Teams & Workspaces', icon: <Users className="h-3.5 w-3.5" /> },
          { id: 'governance', label: 'Governance & Models', icon: <Shield className="h-3.5 w-3.5" /> },
          { id: 'providers', label: 'AI Providers', icon: <KeyRound className="h-3.5 w-3.5" /> },
          { id: 'costs', label: 'Cost & Worker Ops', icon: <DollarSign className="h-3.5 w-3.5" /> },
          { id: 'security', label: 'Secrets & Audit Trail', icon: <Lock className="h-3.5 w-3.5" /> },
          { id: 'account', label: 'Identity & SSO', icon: <UserCheck className="h-3.5 w-3.5" /> },
        ].map((item) => (
          <button
            key={item.id}
            onClick={() => setTab(item.id as TabId)}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition-all ${
              tab === item.id
                ? 'bg-violet-600 text-white shadow-sm'
                : 'text-gray-400 hover:bg-gray-800 hover:text-white'
            }`}
          >
            {item.icon} {item.label}
          </button>
        ))}
      </div>

      {/* TAB 1: Teams & Workspaces */}
      {tab === 'teams' && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-5 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="text-base font-semibold text-white">Organizations & Tenant Workspaces</h2>
            <div className="flex gap-2">
              <input
                type="text"
                placeholder="New Organization Name..."
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                className="flex-1 rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-xs text-white"
              />
              <button
                onClick={handleCreateOrg}
                className="rounded-xl bg-gray-800 px-4 py-2 text-xs font-semibold text-white hover:bg-gray-700"
              >
                Create Org
              </button>
            </div>
            <div className="flex gap-2">
              <input
                type="text"
                placeholder="New Isolated Workspace Name..."
                value={wsName}
                onChange={(e) => setWsName(e.target.value)}
                className="flex-1 rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-xs text-white"
              />
              <button
                onClick={handleCreateWorkspace}
                className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-500"
              >
                Create Workspace
              </button>
            </div>
            <div className="divide-y divide-gray-800 rounded-xl border border-gray-800 bg-gray-950/60">
              {workspaces.map((ws) => (
                <div key={ws.id} className="flex items-center justify-between p-3 text-xs">
                  <div>
                    <span className="font-semibold text-white">{ws.name}</span>
                    <span className="ml-2 font-mono text-[11px] text-gray-500">({ws.slug})</span>
                  </div>
                  <button
                    onClick={() => setWorkspaceId(ws.id)}
                    className={`rounded px-2.5 py-1 text-[11px] font-semibold ${
                      workspaceId === ws.id
                        ? 'bg-emerald-500/20 text-emerald-300'
                        : 'bg-gray-800 text-gray-300 hover:bg-gray-700'
                    }`}
                  >
                    {workspaceId === ws.id ? 'Active' : 'Switch'}
                  </button>
                </div>
              ))}
            </div>
          </div>

          <div className="space-y-5 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="text-base font-semibold text-white">Team Members & RBAC Roles</h2>
            <div className="flex flex-wrap gap-2">
              <input
                type="email"
                placeholder="teammate@company.com"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                className="flex-1 rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-xs text-white"
              />
              <select
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value as 'admin' | 'editor' | 'reader')}
                className="rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-xs text-white"
              >
                <option value="admin">Admin</option>
                <option value="editor">Editor</option>
                <option value="reader">Reader</option>
              </select>
              <button
                onClick={handleInvite}
                className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-500"
              >
                Invite
              </button>
            </div>

            {inviteLink && (
              <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
                <p className="text-xs font-semibold text-amber-300">One-time invitation link</p>
                <p className="mt-1 break-all font-mono text-[11px] text-gray-300">{inviteLink}</p>
                <div className="mt-2 flex items-center gap-3">
                  <button
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(inviteLink);
                        notify('Invitation link copied. Share it with the invited person securely.');
                      } catch {
                        notify('Copy failed. Select and copy the invitation link manually.', true);
                      }
                    }}
                    className="rounded-md bg-gray-800 px-3 py-1.5 text-xs text-white hover:bg-gray-700"
                  >
                    Copy link
                  </button>
                  <span className="text-[11px] text-gray-500">Expires in 3 days; shown only once.</span>
                </div>
              </div>
            )}

            <div className="divide-y divide-gray-800 rounded-xl border border-gray-800 bg-gray-950/60">
              {members.length === 0 ? (
                <p className="p-4 text-center text-xs text-gray-500">
                  No explicit members yet in workspace "{workspaceId}". Invite teammates above.
                </p>
              ) : (
                members.map((m) => (
                  <div key={m.id} className="flex items-center justify-between p-3 text-xs">
                    <div>
                      <p className="font-semibold text-white">{m.user_name || m.user_email}</p>
                      <p className="text-[11px] text-gray-500">{m.user_email}</p>
                    </div>
                    <span className="rounded-full bg-violet-500/20 px-2.5 py-0.5 text-[10px] font-semibold uppercase text-violet-300">
                      {m.role}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: Governance & Model Versioning */}
      {tab === 'governance' && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-4 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="text-base font-semibold text-white">Workspace Governance Policies</h2>
            {policy && (
              <div className="space-y-3 text-xs">
                <div>
                  <label className="block text-gray-400">Approved Models (comma-separated)</label>
                  <input
                    type="text"
                    value={policy.approved_models.join(', ')}
                    onChange={(e) =>
                      setPolicy({
                        ...policy,
                        approved_models: e.target.value.split(',').map((s) => s.trim()).filter(Boolean),
                      })
                    }
                    className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-gray-400">Rate Limit (req / min)</label>
                    <input
                      type="number"
                      value={policy.rate_limit_per_minute}
                      onChange={(e) => setPolicy({ ...policy, rate_limit_per_minute: Number(e.target.value) })}
                      className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-gray-400">Max Tokens / Workflow</label>
                    <input
                      type="number"
                      value={policy.max_tokens_per_workflow}
                      onChange={(e) => setPolicy({ ...policy, max_tokens_per_workflow: Number(e.target.value) })}
                      className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                    />
                  </div>
                </div>

                {[
                  { key: 'require_human_approval', label: 'Mandatory Human Approval Gate' },
                  { key: 'enable_output_guardrails', label: 'AI Output Safety & Secret Guardrails' },
                  { key: 'redact_pii_in_traces', label: 'Redact PII & API Keys in Agent Traces' },
                ].map((opt) => (
                  <label key={opt.key} className="flex items-center gap-2 text-gray-300">
                    <input
                      type="checkbox"
                      checked={Boolean(policy[opt.key as keyof GovernancePolicy])}
                      onChange={(e) => setPolicy({ ...policy, [opt.key]: e.target.checked })}
                    />
                    {opt.label}
                  </label>
                ))}

                <button
                  onClick={handlePolicySave}
                  className="mt-2 rounded-xl bg-violet-600 px-4 py-2 font-semibold text-white hover:bg-violet-500"
                >
                  Save Governance Policy
                </button>
              </div>
            )}
          </div>

          <div className="space-y-4 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <Cpu className="h-4 w-4 text-violet-400" /> Model Management & Versioning
            </h2>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block text-gray-400">Agent Role</label>
                <select
                  value={selectedRole}
                  onChange={(e) => setSelectedRole(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                >
                  {(availableRoles.length ? availableRoles : ['developer', 'researcher', 'analyst']).map((r) => (
                    <option key={r} value={r}>{r}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-gray-400">Provider</label>
                <select
                  value={modelProvider}
                  onChange={(e) => setModelProvider(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                >
                  <option value="openai">OpenAI</option>
                  <option value="anthropic-compat">Anthropic-Compatible</option>
                  <option value="local">Local / vLLM</option>
                </select>
              </div>
              <div>
                <label className="block text-gray-400">Model ID</label>
                <input
                  type="text"
                  value={modelName}
                  onChange={(e) => setModelName(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                />
              </div>
              <div>
                <label className="block text-gray-400">Version Tag</label>
                <input
                  type="text"
                  value={modelVersion}
                  onChange={(e) => setModelVersion(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                />
              </div>
            </div>
            <button
              onClick={handleSaveModelVersion}
              className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
            >
              Assign Model Version
            </button>

            <div className="divide-y divide-gray-800 rounded-xl border border-gray-800 bg-gray-950/60">
              {agentModels.length === 0 ? (
                <p className="p-3 text-xs text-gray-500">All agents currently use platform default model.</p>
              ) : (
                agentModels.map((cfg) => (
                  <div key={cfg.id} className="flex items-center justify-between p-3 text-xs">
                    <span className="font-mono font-semibold text-white">{cfg.agent_role}</span>
                    <span className="font-mono text-violet-300">
                      {cfg.provider}/{cfg.model_name} ({cfg.model_version})
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {tab === 'providers' && (
        <LLMProviderManager
          canManage={!user || user.role === 'admin' || members.some(
            (member) => member.user_id === user.id && member.role === 'admin'
          )}
        />
      )}

      {/* TAB 3: Cost & Worker Ops */}
      {tab === 'costs' && (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-4">
            <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-5">
              <span className="text-[11px] uppercase text-gray-500">Estimated API Spend</span>
              <p className="mt-1 text-2xl font-bold text-emerald-400">
                ${(costData?.total_estimated_cost_usd ?? 0).toFixed(4)}
              </p>
            </div>
            <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-5">
              <span className="text-[11px] uppercase text-gray-500">Workspace Tokens</span>
              <p className="mt-1 text-2xl font-bold text-white">
                {(costData?.total_tokens ?? 0).toLocaleString()}
              </p>
            </div>
            <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-5">
              <span className="text-[11px] uppercase text-gray-500">Worker Broker</span>
              <p className="mt-1 flex items-center gap-2 text-lg font-bold text-violet-300">
                <Server className="h-4 w-4" /> {queueStats?.backend ?? 'memory'}
              </p>
            </div>
            <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-5">
              <span className="text-[11px] uppercase text-gray-500">Queue Depth / Concurrency</span>
              <p className="mt-1 text-2xl font-bold text-white">
                {queueStats?.queue_depth ?? 0} / {queueStats?.worker_concurrency ?? 4}
              </p>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
              <h3 className="mb-4 text-sm font-semibold text-white">Spend Breakdown by Model</h3>
              {(costData?.by_model.length ?? 0) === 0 ? (
                <p className="text-xs text-gray-500">No model usage recorded in this workspace yet.</p>
              ) : (
                <div className="space-y-2 text-xs">
                  {costData?.by_model.map((m) => (
                    <div key={m.model} className="flex items-center justify-between rounded-lg bg-gray-950 p-3">
                      <span className="font-mono text-white">{m.model}</span>
                      <span className="text-gray-400">
                        {(m.prompt_tokens + m.completion_tokens).toLocaleString()} tok ·{' '}
                        <strong className="text-emerald-400">${m.estimated_cost_usd.toFixed(5)}</strong>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
              <h3 className="mb-4 text-sm font-semibold text-white">Latency & Cost by Agent Role</h3>
              {(costData?.by_agent_role.length ?? 0) === 0 ? (
                <p className="text-xs text-gray-500">No agent completion traces yet.</p>
              ) : (
                <div className="space-y-2 text-xs">
                  {costData?.by_agent_role.map((r) => (
                    <div key={r.agent_role} className="flex items-center justify-between rounded-lg bg-gray-950 p-3">
                      <span className="font-mono text-white">{r.agent_role}</span>
                      <span className="text-gray-400">
                        {r.completed_runs} runs · {r.avg_latency_ms}ms avg ·{' '}
                        <strong className="text-emerald-400">${r.estimated_cost_usd.toFixed(5)}</strong>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 4: Secrets & Audit Trail */}
      {tab === 'security' && (
        <div className="space-y-6">
          <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <KeyRound className="h-4 w-4 text-amber-400" /> Encrypted Workspace Secrets (Fernet AES)
            </h2>
            <div className="mt-3 flex flex-wrap gap-2">
              <input
                type="text"
                placeholder="SECRET_NAME (e.g. GITHUB_TOKEN)"
                value={secretKey}
                onChange={(e) => setSecretKey(e.target.value)}
                className="rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-xs text-white"
              />
              <input
                type="password"
                placeholder="Secret value..."
                value={secretVal}
                onChange={(e) => setSecretVal(e.target.value)}
                className="flex-1 rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-xs text-white"
              />
              <button
                onClick={handleStoreSecret}
                className="rounded-xl bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-500"
              >
                Encrypt & Store
              </button>
            </div>
            <div className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800 bg-gray-950/60">
              {secrets.length === 0 ? (
                <p className="p-3 text-xs text-gray-500">No workspace secrets stored (or admin access required).</p>
              ) : (
                secrets.map((s) => (
                  <div key={s.id} className="flex items-center justify-between p-3 text-xs font-mono">
                    <span className="text-white">{s.key_name}</span>
                    <span className="text-emerald-400">{s.masked_preview}</span>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                <FileCheck2 className="h-4 w-4 text-violet-400" /> Immutable Hash-Chained Audit Logs
              </h2>
              <button
                onClick={handleVerifyAudit}
                className="rounded-xl border border-violet-500/40 bg-violet-500/15 px-3.5 py-1.5 text-xs font-semibold text-violet-300 hover:bg-violet-500/25"
              >
                Verify SHA-256 Chain
              </button>
            </div>
            {verifyRes && (
              <p className={`mb-3 text-xs ${verifyRes.valid ? 'text-emerald-400' : 'text-rose-400'}`}>
                Chain status: {verifyRes.valid ? 'VALID' : 'BROKEN'} · Records checked: {verifyRes.checked_records}
              </p>
            )}
            <div className="max-h-72 overflow-y-auto divide-y divide-gray-800 rounded-xl border border-gray-800 bg-gray-950/60 font-mono text-[11px]">
              {auditLogs.map((log) => (
                <div key={log.id} className="flex flex-col gap-1 p-3 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <span className="font-semibold text-violet-300">{log.action}</span>{' '}
                    <span className="text-gray-400">({log.resource_type})</span>{' '}
                    <span className="text-gray-500">by {log.user_email || 'anonymous/system'}</span>
                  </div>
                  <span className="text-gray-600">hash: {log.record_hash.slice(0, 14)}…</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* TAB 5: Identity & SSO */}
      {tab === 'account' && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-4 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="text-base font-semibold text-white">
              {user ? 'Signed-In Identity' : authMode === 'login' ? 'Sign In (JWT)' : 'Create Account'}
            </h2>

            {user ? (
              <div className="space-y-3 text-xs">
                <div className="rounded-xl border border-gray-800 bg-gray-950 p-4 space-y-1">
                  <p className="text-sm font-bold text-white">{user.full_name}</p>
                  <p className="text-gray-400">{user.email}</p>
                  <span className="inline-block rounded-full bg-violet-500/20 px-2.5 py-0.5 text-[10px] font-semibold uppercase text-violet-300">
                    Role: {user.role}
                  </span>
                </div>
                <button
                  onClick={logout}
                  className="rounded-xl bg-rose-600 px-4 py-2 font-semibold text-white hover:bg-rose-500"
                >
                  Sign Out
                </button>
              </div>
            ) : (
              <div className="space-y-3 text-xs">
                <div className="flex gap-2">
                  <button
                    onClick={() => setAuthMode('login')}
                    className={`rounded-lg px-3 py-1 font-semibold ${
                      authMode === 'login' ? 'bg-violet-600 text-white' : 'bg-gray-800 text-gray-400'
                    }`}
                  >
                    Sign In
                  </button>
                  <button
                    onClick={() => setAuthMode('register')}
                    className={`rounded-lg px-3 py-1 font-semibold ${
                      authMode === 'register' ? 'bg-violet-600 text-white' : 'bg-gray-800 text-gray-400'
                    }`}
                  >
                    Register
                  </button>
                </div>

                {authMode === 'register' && (
                  <>
                    <input
                      type="text"
                      placeholder="Full Name"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      className="w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                    />
                    <p className="text-gray-500">New accounts start with reader access. A workspace administrator can grant more access by invitation.</p>
                  </>
                )}
                <input
                  type="email"
                  placeholder="Email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                />
                <input
                  type="password"
                  placeholder="Password (min 12 chars)"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
                />
                <button
                  onClick={handleAuthSubmit}
                  className="w-full rounded-xl bg-violet-600 py-2 font-semibold text-white hover:bg-violet-500"
                >
                  {authMode === 'login' ? 'Sign In' : 'Register & Sign In'}
                </button>
              </div>
            )}
          </div>

          <div className="space-y-4 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="text-base font-semibold text-white">Enterprise SSO (OIDC / SAML 2.0)</h2>
            <p className="text-xs text-gray-400">
              Google sign-in uses authorization code + PKCE when its backend credentials are configured. Google can sign in to a pre-provisioned account with a verified matching email. Only Google is enabled in this workspace; SAML is shown as status-only and is not implemented.
            </p>
            <div className="space-y-2 text-xs">
              {ssoInfo?.providers.map((p) => (
                <div key={p.type} className="flex items-center justify-between rounded-xl border border-gray-800 bg-gray-950 p-3">
                  <span className="font-semibold text-white">{p.name}</span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                      p.configured ? 'bg-emerald-500/20 text-emerald-300' : 'bg-gray-800 text-gray-400'
                    }`}
                  >
                    {p.type === 'saml' ? (p.configured ? 'Status only' : 'Not configured') : (p.configured ? 'Settings present' : 'Not configured')}
                  </span>
                  {p.type !== 'saml' && p.configured && p.login_url && (
                    <div className="flex gap-2">
                      {!user && (
                        <a href={`${p.login_url}?return_to=%2Fenterprise`} className="rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-500">
                          Sign in with Google
                        </a>
                      )}
                      {user && (
                        <button onClick={() => void handleSsoIdentityLink(p.type)} className="rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-500">
                          Link Google account
                        </button>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
