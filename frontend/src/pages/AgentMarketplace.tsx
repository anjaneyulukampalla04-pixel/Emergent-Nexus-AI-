import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Store, ShieldCheck, Wrench, Database, ArrowRight, Sparkles } from 'lucide-react';
import { getMarketplaceTemplates } from '../services/api';
import type { MarketplaceTemplate } from '../types/enterprise';

export function AgentMarketplace() {
  const [templates, setTemplates] = useState<MarketplaceTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [trackFilter, setTrackFilter] = useState<string>('all');
  const navigate = useNavigate();

  useEffect(() => {
    getMarketplaceTemplates()
      .then((res) => setTemplates(res.templates))
      .catch(() => setTemplates([]))
      .finally(() => setLoading(false));
  }, []);

  const tracks = ['all', 'dev', 'business', 'agentops', 'security', 'hr', 'general'];
  const filtered = templates.filter((tpl) => trackFilter === 'all' || tpl.track === trackFilter);

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <div className="mb-8 flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <div className="flex items-center gap-2 text-violet-400">
            <Store className="h-5 w-5" />
            <span className="text-xs font-semibold uppercase tracking-wider">Extensible Ecosystem</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold text-white sm:text-3xl">Agent Marketplace</h1>
          <p className="mt-1 text-sm text-gray-400">
            Browse verified specialist agent templates across software engineering, business intelligence, security auditing, and HR workflows.
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-violet-500/30 bg-violet-500/10 px-3 py-1 text-xs font-medium text-violet-300">
          <Sparkles className="h-3.5 w-3.5" /> {templates.length} Verified Templates
        </span>
      </div>

      {/* Track Filters */}
      <div className="mb-6 flex flex-wrap gap-2 border-b border-gray-800 pb-4">
        {tracks.map((tr) => (
          <button
            key={tr}
            onClick={() => setTrackFilter(tr)}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold uppercase tracking-wide transition-all ${
              trackFilter === tr
                ? 'bg-violet-600 text-white shadow-sm'
                : 'bg-gray-900/60 text-gray-400 hover:bg-gray-800 hover:text-white'
            }`}
          >
            {tr}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <div key={i} className="h-44 animate-pulse rounded-2xl border border-gray-800 bg-gray-900/40" />
          ))}
        </div>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {filtered.map((tpl) => (
            <div
              key={tpl.id}
              className="flex flex-col justify-between rounded-2xl border border-gray-800 bg-gray-900/60 p-5 transition-all hover:border-violet-500/40"
            >
              <div>
                <div className="flex items-start justify-between">
                  <div className="flex items-center gap-2.5">
                    <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-gray-800 text-xl">
                      {tpl.emoji}
                    </span>
                    <div>
                      <h3 className="text-sm font-bold text-white">{tpl.name}</h3>
                      <span className="font-mono text-[11px] text-gray-500">{tpl.role}</span>
                    </div>
                  </div>
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-300 border border-emerald-500/20">
                    <ShieldCheck className="h-3 w-3" /> Verified
                  </span>
                </div>

                <p className="mt-3 text-xs leading-relaxed text-gray-400">{tpl.description}</p>

                <div className="mt-4 flex flex-wrap gap-1.5">
                  <span className="rounded bg-violet-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase text-violet-300">
                    {tpl.track}
                  </span>
                  {tpl.rag_enabled && (
                    <span className="inline-flex items-center gap-1 rounded bg-blue-500/15 px-2 py-0.5 text-[10px] font-semibold text-blue-300">
                      <Database className="h-2.5 w-2.5" /> RAG Enabled
                    </span>
                  )}
                  {tpl.tools.map((tool) => (
                    <span
                      key={tool}
                      className="inline-flex items-center gap-1 rounded bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-300"
                    >
                      <Wrench className="h-2.5 w-2.5" /> {tool}
                    </span>
                  ))}
                </div>
              </div>

              <div className="mt-5 flex items-center justify-between border-t border-gray-800/80 pt-3">
                <span className="font-mono text-[11px] text-gray-500">{tpl.default_model}</span>
                <button
                  onClick={() => navigate('/orchestration')}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-violet-400 hover:text-violet-300"
                >
                  Use Template <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </main>
  );
}
