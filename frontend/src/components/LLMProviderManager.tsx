import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, KeyRound, Loader2, Plus, RefreshCw, ShieldCheck, Trash2, Zap } from 'lucide-react';
import { useEnterprise } from '../context/EnterpriseContext';
import {
  createLLMProvider,
  deleteLLMProvider,
  listLLMProviders,
  testLLMProvider,
  updateLLMProvider,
} from '../services/api';
import type { LLMProviderConfig, LLMProviderCreatePayload, LLMProviderType } from '../types/enterprise';

const providerNames: Record<LLMProviderType, string> = {
  openai: 'OpenAI',
  gemini: 'Google Gemini',
  anthropic: 'Anthropic',
  openai_compatible: 'OpenAI compatible',
};

function errorMessage(error: unknown): string {
  if (error && typeof error === 'object' && 'detail' in error) return String((error as { detail: unknown }).detail);
  return error instanceof Error ? error.message : 'Provider request failed.';
}

function healthClass(status: string): string {
  if (status === 'healthy') return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300';
  if (status === 'degraded' || status === 'cooldown') return 'border-amber-500/30 bg-amber-500/10 text-amber-300';
  if (status === 'unhealthy') return 'border-rose-500/30 bg-rose-500/10 text-rose-300';
  return 'border-gray-700 bg-gray-800 text-gray-300';
}

function failureGuidance(category?: string | null): string | null {
  if (!category) return null;
  switch (category) {
    case 'invalid_api_key':
    case 'auth_failure':
      return 'Check that the key belongs to this provider and account, then rotate it here. Do not paste it into support messages.';
    case 'quota_exceeded':
    case 'insufficient_credits':
    case 'billing_restriction':
      return 'Check the provider account’s billing, remaining credits, and usage limits. Enable a backup provider if available.';
    case 'unsupported_model':
      return 'Check the model ID and confirm this account can use that model with the selected provider.';
    case 'rate_limit':
      return 'The provider rate limit was reached. Wait for the limit to reset, reduce parallel requests, or use a backup provider.';
    case 'network_error':
    case 'timeout':
      return 'Check outbound network access, DNS, TLS, and any custom base URL from the backend host.';
    case 'service_unavailable':
    case 'server_error':
      return 'The provider service did not respond successfully. Check its status page and retry or use a backup provider.';
    case 'context_window_exceeded':
      return 'The request is too large for this model. Choose a model with a larger context window or shorten the input.';
    case 'invalid_request':
    case 'invalid_tool_schema':
    case 'validation_error':
      return 'Check that the selected model and endpoint support the configured request capabilities.';
    default:
      return 'Review this provider’s model, endpoint, and account status, then retry the connection test.';
  }
}

export function LLMProviderManager({ canManage }: { canManage: boolean }) {
  const { workspaceId } = useEnterprise();
  const [providers, setProviders] = useState<LLMProviderConfig[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const [tests, setTests] = useState<Record<string, { ok: boolean; message: string; failureCategory?: string }>>({});
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [models, setModels] = useState<Record<string, string>>({});
  const [priorities, setPriorities] = useState<Record<string, string>>({});
  const [baseUrls, setBaseUrls] = useState<Record<string, string>>({});
  const [draft, setDraft] = useState({
    config_name: '',
    provider: 'openai' as LLMProviderType,
    model_name: 'gpt-4o-mini',
    api_key: '',
    base_url: '',
    priority: '1',
  });

  const refresh = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const result = await listLLMProviders();
      setProviders(result);
      setModels(Object.fromEntries(result.map((provider) => [provider.id, provider.model_name])));
      setPriorities(Object.fromEntries(result.map((provider) => [provider.id, String(provider.priority)])));
      setBaseUrls(Object.fromEntries(result.map((provider) => [provider.id, provider.base_url || ''])));
    } catch (error) {
      setLoadError(errorMessage(error));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh, workspaceId]);

  const createProvider = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const payload: LLMProviderCreatePayload = {
      config_name: draft.config_name.trim(),
      provider: draft.provider,
      model_name: draft.model_name.trim(),
      api_key: draft.api_key.trim(),
      base_url: draft.base_url.trim() || undefined,
      priority: Number(draft.priority),
      is_enabled: true,
      supports_tools: true,
      supports_structured_output: true,
      max_context_tokens: 128000,
    };
    if (!payload.config_name || !payload.model_name || !payload.api_key) {
      setNotice({ ok: false, text: 'Enter a provider name, model, and API key.' });
      return;
    }
    setBusyId('new');
    setNotice(null);
    try {
      await createLLMProvider(payload);
      setDraft((value) => ({ ...value, config_name: '', api_key: '', base_url: '' }));
      setNotice({ ok: true, text: 'Provider saved. Its API key is encrypted at rest and cannot be viewed again.' });
      await refresh();
    } catch (error) {
      setNotice({ ok: false, text: errorMessage(error) });
    } finally {
      setBusyId(null);
    }
  };

  const saveProvider = async (provider: LLMProviderConfig) => {
    const priority = Number(priorities[provider.id]);
    const model = models[provider.id]?.trim();
    if (!model || !Number.isInteger(priority) || priority < 1 || priority > 100) {
      setNotice({ ok: false, text: 'Model is required and priority must be from 1 to 100.' });
      return;
    }
    setBusyId(provider.id);
    setNotice(null);
    try {
      const nextKey = keys[provider.id]?.trim();
      await updateLLMProvider(provider.id, {
        model_name: model,
        priority,
        base_url: baseUrls[provider.id] || '',
        ...(nextKey ? { api_key: nextKey } : {}),
      });
      setKeys((value) => ({ ...value, [provider.id]: '' }));
      setNotice({ ok: true, text: nextKey ? 'Provider settings saved and key rotated.' : 'Provider settings saved.' });
      await refresh();
    } catch (error) {
      setNotice({ ok: false, text: errorMessage(error) });
    } finally {
      setBusyId(null);
    }
  };

  const testProvider = async (provider: LLMProviderConfig) => {
    setBusyId(provider.id);
    setNotice(null);
    setTests((value) => ({ ...value, [provider.id]: { ok: false, message: 'Checking connection…' } }));
    try {
      const result = await testLLMProvider(provider.id);
      setTests((value) => ({
        ...value,
        [provider.id]: { ok: result.ok, message: result.message, failureCategory: result.failure_category },
      }));
      await refresh();
    } catch (error) {
      setTests((value) => ({ ...value, [provider.id]: { ok: false, message: errorMessage(error) } }));
    } finally {
      setBusyId(null);
    }
  };

  const toggleProvider = async (provider: LLMProviderConfig) => {
    setBusyId(provider.id);
    setNotice(null);
    try {
      await updateLLMProvider(provider.id, { is_enabled: !provider.is_enabled });
      setNotice({ ok: true, text: `${provider.config_name} ${provider.is_enabled ? 'disabled' : 'enabled'}.` });
      await refresh();
    } catch (error) {
      setNotice({ ok: false, text: errorMessage(error) });
    } finally {
      setBusyId(null);
    }
  };

  const removeProvider = async (provider: LLMProviderConfig) => {
    if (!window.confirm(`Delete “${provider.config_name}”? This cannot be undone.`)) return;
    setBusyId(provider.id);
    setNotice(null);
    try {
      await deleteLLMProvider(provider.id);
      setNotice({ ok: true, text: `${provider.config_name} deleted.` });
      await refresh();
    } catch (error) {
      setNotice({ ok: false, text: errorMessage(error) });
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-white"><KeyRound className="h-4 w-4 text-violet-400" /> AI Provider Management</h2>
            <p className="mt-1 max-w-3xl text-xs leading-5 text-gray-400">
              Configure the model services that power workflows. Keys are sent to the backend over the app connection, encrypted at rest, and shown only as a mask after saving. A connection test sends one small request to that provider and may use its API quota.
            </p>
          </div>
          <button onClick={() => void refresh()} disabled={loading} className="inline-flex items-center gap-1.5 rounded-lg border border-gray-700 px-3 py-2 text-xs text-gray-300 hover:bg-gray-800 disabled:opacity-50">
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} /> Refresh
          </button>
        </div>

        {!canManage && <p className="mt-4 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">You can view masked provider status. A workspace administrator must add, test, or change provider settings.</p>}
        {notice && <div className={`mt-4 flex items-start gap-2 rounded-xl border p-3 text-xs ${notice.ok ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200' : 'border-rose-500/30 bg-rose-500/10 text-rose-200'}`}><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />{notice.text}</div>}
        {loadError && <div className="mt-4 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">Unable to load provider settings: {loadError}</div>}

        {canManage && (
          <form onSubmit={createProvider} className="mt-5 rounded-xl border border-violet-500/20 bg-gray-950/70 p-4">
            <h3 className="mb-3 text-sm font-semibold text-white">Add a provider</h3>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <label className="text-[11px] text-gray-400">Display name<input required maxLength={150} value={draft.config_name} onChange={(e) => setDraft({ ...draft, config_name: e.target.value })} placeholder="Primary OpenAI" className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-900 px-3 py-2 text-xs text-white" /></label>
              <label className="text-[11px] text-gray-400">Provider<select value={draft.provider} onChange={(e) => setDraft({ ...draft, provider: e.target.value as LLMProviderType })} className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-900 px-3 py-2 text-xs text-white"><option value="openai">OpenAI</option><option value="gemini">Google Gemini</option><option value="anthropic">Anthropic</option><option value="openai_compatible">OpenAI compatible</option></select></label>
              <label className="text-[11px] text-gray-400">Model ID<input required value={draft.model_name} onChange={(e) => setDraft({ ...draft, model_name: e.target.value })} placeholder="gpt-4o-mini" className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-900 px-3 py-2 text-xs text-white" /></label>
              <label className="text-[11px] text-gray-400">API key<input required type="password" autoComplete="new-password" value={draft.api_key} onChange={(e) => setDraft({ ...draft, api_key: e.target.value })} placeholder="Entered securely; never displayed again" className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-900 px-3 py-2 text-xs text-white" /></label>
              <label className="text-[11px] text-gray-400">Custom base URL <span className="text-gray-600">(optional)</span><input value={draft.base_url} onChange={(e) => setDraft({ ...draft, base_url: e.target.value })} placeholder="For compatible endpoints only" className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-900 px-3 py-2 text-xs text-white" /></label>
              <label className="text-[11px] text-gray-400">Priority <span className="text-gray-600">(1 is primary)</span><input type="number" min={1} max={100} value={draft.priority} onChange={(e) => setDraft({ ...draft, priority: e.target.value })} className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-900 px-3 py-2 text-xs text-white" /></label>
            </div>
            <button type="submit" disabled={busyId === 'new'} className="mt-4 inline-flex items-center gap-2 rounded-lg bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-50">
              {busyId === 'new' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} Save provider
            </button>
          </form>
        )}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        {loading && providers.length === 0 && <div className="rounded-xl border border-gray-800 bg-gray-900 p-6 text-xs text-gray-400">Loading providers…</div>}
        {!loading && !loadError && providers.length === 0 && <div className="rounded-xl border border-dashed border-gray-700 bg-gray-900/50 p-8 text-center text-xs text-gray-400 lg:col-span-2">No AI provider is configured for this workspace. Add one here or configure a provider in the backend environment.</div>}
        {providers.map((provider) => {
          const envManaged = provider.source === 'environment';
          const busy = busyId === provider.id;
          return (
            <section key={provider.id} className="rounded-2xl border border-gray-800 bg-gray-900/60 p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="font-semibold text-white">{provider.config_name}</h3>
                  <p className="mt-1 text-xs text-gray-400">{providerNames[provider.provider]} · <span className="font-mono">{provider.model_name}</span></p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`rounded-full border px-2.5 py-1 text-[10px] font-semibold ${healthClass(provider.health_status)}`}>{provider.health_status}</span>
                  <span className={`rounded-full px-2.5 py-1 text-[10px] ${provider.is_enabled ? 'bg-emerald-500/10 text-emerald-300' : 'bg-gray-800 text-gray-400'}`}>{provider.is_enabled ? 'Enabled' : 'Disabled'}</span>
                  {envManaged && <span className="rounded-full bg-sky-500/10 px-2.5 py-1 text-[10px] text-sky-300">Backend environment</span>}
                </div>
              </div>
              <div className="mt-4 grid grid-cols-2 gap-2 text-[11px] text-gray-400">
                <span>Key: <span className="font-mono text-gray-200">{provider.masked_key || 'configured'}</span></span>
                <span>Priority: <span className="text-white">{provider.priority}</span></span>
                <span>Successes: <span className="text-emerald-300">{provider.success_count}</span></span>
                <span>Failures: <span className="text-rose-300">{provider.failure_count}</span></span>
              {provider.last_error_category && <span className="col-span-2">Last failure: <span className="text-amber-300">{provider.last_error_category}</span></span>}
              </div>
              {provider.last_error_category && failureGuidance(provider.last_error_category) && <p className="mt-2 rounded-lg bg-amber-500/5 p-2.5 text-[11px] leading-4 text-amber-200/80">Suggested check: {failureGuidance(provider.last_error_category)}</p>}
              {tests[provider.id] && <div className={`mt-3 flex items-start gap-2 rounded-lg p-2.5 text-xs ${tests[provider.id].ok ? 'bg-emerald-500/10 text-emerald-200' : 'bg-rose-500/10 text-rose-200'}`}>
                {tests[provider.id].ok ? <CheckCircle2 className="h-4 w-4 shrink-0" /> : <AlertTriangle className="h-4 w-4 shrink-0" />}
                <div><p>{tests[provider.id].message}</p>{!tests[provider.id].ok && failureGuidance(tests[provider.id].failureCategory) && <p className="mt-1 text-[11px] leading-4 text-current/80">Suggested check: {failureGuidance(tests[provider.id].failureCategory)}</p>}</div>
              </div>}
              {canManage && !envManaged && <div className="mt-4 grid gap-2 sm:grid-cols-2">
                <label className="text-[10px] text-gray-500">Model<input value={models[provider.id] ?? provider.model_name} onChange={(e) => setModels((value) => ({ ...value, [provider.id]: e.target.value }))} className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-950 px-2.5 py-2 text-xs text-white" /></label>
                <label className="text-[10px] text-gray-500">Priority<input type="number" min={1} max={100} value={priorities[provider.id] ?? String(provider.priority)} onChange={(e) => setPriorities((value) => ({ ...value, [provider.id]: e.target.value }))} className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-950 px-2.5 py-2 text-xs text-white" /></label>
                <label className="text-[10px] text-gray-500 sm:col-span-2">Rotate API key <span className="text-gray-600">(leave empty to keep current)</span><input type="password" autoComplete="new-password" value={keys[provider.id] || ''} onChange={(e) => setKeys((value) => ({ ...value, [provider.id]: e.target.value }))} className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-950 px-2.5 py-2 text-xs text-white" /></label>
                {provider.provider === 'openai_compatible' && <label className="text-[10px] text-gray-500 sm:col-span-2">Base URL<input value={baseUrls[provider.id] ?? provider.base_url ?? ''} onChange={(e) => setBaseUrls((value) => ({ ...value, [provider.id]: e.target.value }))} className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-950 px-2.5 py-2 text-xs text-white" /></label>}
                <div className="flex flex-wrap gap-2 sm:col-span-2">
                  <button onClick={() => void saveProvider(provider)} disabled={busy} className="rounded-lg bg-violet-600 px-3 py-2 text-[11px] font-semibold text-white hover:bg-violet-500 disabled:opacity-50">Save settings</button>
                  <button onClick={() => void toggleProvider(provider)} disabled={busy} className="rounded-lg border border-gray-700 px-3 py-2 text-[11px] text-gray-300 hover:bg-gray-800 disabled:opacity-50">{provider.is_enabled ? 'Disable' : 'Enable'}</button>
                  <button onClick={() => void removeProvider(provider)} disabled={busy} className="inline-flex items-center gap-1 rounded-lg border border-rose-900/70 px-3 py-2 text-[11px] text-rose-300 hover:bg-rose-950/50 disabled:opacity-50"><Trash2 className="h-3 w-3" /> Delete</button>
                </div>
              </div>}
              {envManaged && <p className="mt-3 text-[10px] leading-4 text-gray-500">This entry is managed by backend environment variables. Change its key in the backend configuration; add a workspace provider above to override it.</p>}
              <div className="mt-4 border-t border-gray-800 pt-3">
                <button onClick={() => void testProvider(provider)} disabled={busy || !canManage} title={!canManage ? 'Workspace admin role required' : 'Sends one small provider request'} className="inline-flex items-center gap-1.5 rounded-lg border border-gray-700 px-3 py-2 text-[11px] font-medium text-gray-300 hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50">
                  {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Zap className="h-3.5 w-3.5 text-amber-300" />} Test connection
                </button>
                {provider.cooldown_until && <span className="ml-2 text-[10px] text-amber-300">Cooldown until {new Date(provider.cooldown_until).toLocaleString()}</span>}
              </div>
            </section>
          );
        })}
      </div>
      <p className="flex items-start gap-2 text-[10px] leading-4 text-gray-500"><ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />Provider API keys are never returned to this screen. Only workspace administrators can create, rotate, enable, or remove provider configurations; backend authorization remains authoritative.</p>
    </div>
  );
}
