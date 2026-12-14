import { useEffect, useState, type ChangeEvent } from 'react';
import {
  Brain,
  UploadCloud,
  FileText,
  Search,
  Trash2,
  Database,
  CheckCircle2,
  AlertCircle,
  FileUp,
  GitBranch,
  Globe,
  ExternalLink,
} from 'lucide-react';
import {
  getKnowledgeDocuments,
  ingestTextDocument,
  uploadDocumentFile,
  queryKnowledge,
  deleteKnowledgeDocument,
  getKnowledgeGraph,
  runWebSearch,
  listProjectMemories,
  addProjectMemory,
  deleteProjectMemory,
} from '../services/api';
import type {
  KnowledgeDoc,
  KnowledgeGraphData,
  KnowledgeQueryResult,
  WebSearchSource,
} from '../types/project';
import type { ProjectMemoryItem } from '../types/enterprise';

export function KnowledgeHub() {
  const [documents, setDocuments] = useState<KnowledgeDoc[]>([]);
  const [loading, setLoading] = useState(true);

  // Ingest form state
  const [sourceName, setSourceName] = useState('');
  const [content, setContent] = useState('');
  const [docType, setDocType] = useState('text');
  const [ingesting, setIngesting] = useState(false);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);

  // Search state
  const [searchQuery, setSearchQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [queryResult, setQueryResult] = useState<KnowledgeQueryResult | null>(null);

  // Knowledge Graph & Live Web Search state (Capability #1)
  const [graph, setGraph] = useState<KnowledgeGraphData>({ nodes: [], edges: [] });
  const [webQuery, setWebQuery] = useState('');
  const [webResults, setWebResults] = useState<WebSearchSource[]>([]);
  const [webSearching, setWebSearching] = useState(false);

  // Persistent Project Memory state (Capability #8)
  const [memories, setMemories] = useState<ProjectMemoryItem[]>([]);
  const [memKey, setMemKey] = useState('');
  const [memVal, setMemVal] = useState('');
  const [savingMem, setSavingMem] = useState(false);

  const fetchDocs = async () => {
    setLoading(true);
    try {
      const [docs, kg, mems] = await Promise.all([
        getKnowledgeDocuments(),
        getKnowledgeGraph().catch(() => ({ nodes: [], edges: [] })),
        listProjectMemories().catch(() => []),
      ]);
      setDocuments(docs);
      setGraph(kg);
      setMemories(mems);
    } catch {
      setDocuments([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDocs();
  }, []);

  const handleIngestText = async () => {
    if (!sourceName.trim() || !content.trim()) return;
    setIngesting(true);
    setUploadStatus(null);
    try {
      const res = await ingestTextDocument(content, sourceName, docType);
      setUploadStatus(`Successfully ingested ${res.chunk_count} chunk(s) from "${res.source}".`);
      setSourceName('');
      setContent('');
      await fetchDocs();
    } catch (err: any) {
      setUploadStatus(`Error: ${err?.detail || err?.message || 'Failed to ingest document.'}`);
    } finally {
      setIngesting(false);
    }
  };

  const handleFileUpload = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setIngesting(true);
    setUploadStatus(null);
    try {
      const res = await uploadDocumentFile(file);
      setUploadStatus(`File "${res.source}" uploaded & indexed (${res.chunk_count} chunks).`);
      await fetchDocs();
    } catch (err: any) {
      setUploadStatus(`Error: ${err?.detail || err?.message || 'Failed to upload file.'}`);
    } finally {
      setIngesting(false);
      e.target.value = '';
    }
  };

  const handleDelete = async (source: string) => {
    if (!window.confirm(`Delete document "${source}" from the vector store?`)) return;
    try {
      await deleteKnowledgeDocument(source);
      await fetchDocs();
    } catch (err) {
      alert('Failed to delete document.');
    }
  };

  const handleSearch = async () => {
    if (!searchQuery.trim()) return;
    setSearching(true);
    try {
      const res = await queryKnowledge(searchQuery, 4);
      setQueryResult(res);
    } catch {
      setQueryResult(null);
    } finally {
      setSearching(false);
    }
  };

  const handleAddMemory = async () => {
    if (!memKey.trim() || !memVal.trim()) return;
    setSavingMem(true);
    try {
      const created = await addProjectMemory({
        memory_key: memKey.trim(),
        memory_value: memVal.trim(),
      });
      setMemories((prev) => [created, ...prev]);
      setMemKey('');
      setMemVal('');
    } finally {
      setSavingMem(false);
    }
  };

  const handleDeleteMemory = async (memoryId: string) => {
    try {
      await deleteProjectMemory(memoryId);
      setMemories((prev) => prev.filter((m) => m.id !== memoryId));
    } catch {
      alert('Failed to delete memory item.');
    }
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      {/* Header */}
      <div className="mb-8">
        <div className="flex items-center gap-2 text-violet-400">
          <Brain className="h-5 w-5" />
          <span className="text-xs font-semibold uppercase tracking-wider">Shared Memory & RAG</span>
        </div>
        <h1 className="mt-1 text-2xl font-bold text-white sm:text-3xl">Knowledge Hub</h1>
        <p className="mt-1 text-sm text-gray-400">
          Upload domain documents, company research, and specifications. Agents use this vector knowledge base for RAG-grounded outputs.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
        {/* Left Column: Document Ingestion (5 cols) */}
        <div className="space-y-6 lg:col-span-5">
          <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6 backdrop-blur-sm">
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <UploadCloud className="h-5 w-5 text-violet-400" />
              Ingest Document or Notes
            </h2>
            <p className="mt-1 text-xs text-gray-400">
              Provide context to ground business plans, market research, and technical designs.
            </p>

            <div className="mt-4 space-y-3">
              <div>
                <label className="block text-xs font-medium text-gray-400">Source Name / Reference</label>
                <input
                  type="text"
                  placeholder="e.g. coffee_market_2026.pdf or specs.txt"
                  value={sourceName}
                  onChange={(e) => setSourceName(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3.5 py-2 text-xs text-white placeholder-gray-500 focus:border-violet-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-gray-400">Document Type</label>
                <select
                  value={docType}
                  onChange={(e) => setDocType(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3.5 py-2 text-xs text-white focus:border-violet-500 focus:outline-none"
                >
                  <option value="text">Plain Text / Notes</option>
                  <option value="markdown">Markdown Specification</option>
                  <option value="market_data">Market / Financial Data</option>
                  <option value="api_spec">API / Technical Spec</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-medium text-gray-400">Document Content</label>
                <textarea
                  rows={5}
                  placeholder="Paste market data, user requirements, or domain guidelines here..."
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-gray-700 bg-gray-950 px-3.5 py-2 text-xs text-white placeholder-gray-500 focus:border-violet-500 focus:outline-none"
                />
              </div>

              {uploadStatus && (
                <div
                  className={`flex items-start gap-2 rounded-xl p-3 text-xs ${
                    uploadStatus.startsWith('Error')
                      ? 'bg-rose-500/10 text-rose-300 border border-rose-500/20'
                      : 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/20'
                  }`}
                >
                  {uploadStatus.startsWith('Error') ? (
                    <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                  ) : (
                    <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
                  )}
                  <span>{uploadStatus}</span>
                </div>
              )}

              <div className="flex items-center gap-3 pt-2">
                <button
                  onClick={handleIngestText}
                  disabled={ingesting || !sourceName.trim() || !content.trim()}
                  className="flex-1 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white shadow-md shadow-violet-500/25 transition-all hover:bg-violet-500 disabled:opacity-50"
                >
                  {ingesting ? 'Chunking & Indexing...' : 'Ingest to Vector Store'}
                </button>

                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-gray-700 bg-gray-800 px-3.5 py-2 text-xs font-semibold text-gray-300 transition-all hover:border-gray-600 hover:text-white">
                  <FileUp className="h-4 w-4" />
                  Upload File (max 25 MB)
                  <input
                    type="file"
                    accept=".pdf,.txt,.md,.markdown,.json,.csv"
                    className="hidden"
                    onChange={handleFileUpload}
                  />
                </label>
              </div>
            </div>
          </div>

          {/* Semantic Search Sandbox */}
          <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6 backdrop-blur-sm">
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <Search className="h-5 w-5 text-blue-400" />
              Semantic RAG Query Test
            </h2>
            <p className="mt-1 text-xs text-gray-400">
              Test semantic vector retrieval as agents query this knowledge base.
            </p>

            <div className="mt-4 flex gap-2">
              <input
                type="text"
                placeholder="Ask a question or enter keywords..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
                className="flex-1 rounded-xl border border-gray-700 bg-gray-950 px-3.5 py-2 text-xs text-white placeholder-gray-500 focus:border-blue-500 focus:outline-none"
              />
              <button
                onClick={handleSearch}
                disabled={searching || !searchQuery.trim()}
                className="rounded-xl bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
              >
                {searching ? 'Querying...' : 'Search'}
              </button>
            </div>

            {queryResult && (
              <div className="mt-4 rounded-xl border border-gray-800 bg-gray-950 p-4">
                <div className="flex items-center justify-between text-xs text-gray-400">
                  <span>Matched Chunks: {queryResult.source_count}</span>
                  <span className="text-blue-400">Vector Cosine Similarity</span>
                </div>
                <div className="mt-2 max-h-48 overflow-y-auto whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-gray-300">
                  {queryResult.context || 'No relevant chunks found.'}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Right Column: Indexed Documents Registry (7 cols) */}
        <div className="lg:col-span-7">
          <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6 backdrop-blur-sm">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                  <Database className="h-5 w-5 text-indigo-400" />
                  Indexed Knowledge Documents
                </h2>
                <p className="mt-1 text-xs text-gray-400">
                  Active collections stored in ChromaDB vector repository.
                </p>
              </div>
              <span className="rounded-full bg-violet-500/20 px-2.5 py-1 text-xs font-semibold text-violet-300 border border-violet-500/30">
                {documents.length} Source{documents.length === 1 ? '' : 's'}
              </span>
            </div>

            <div className="mt-6 divide-y divide-gray-800/80 rounded-xl border border-gray-800 bg-gray-950/60">
              {loading ? (
                <div className="p-8 text-center text-xs text-gray-500">Loading documents...</div>
              ) : documents.length === 0 ? (
                <div className="py-12 text-center text-xs text-gray-500">
                  No documents in the knowledge store. Add domain notes above.
                </div>
              ) : (
                documents.map((doc) => (
                  <div
                    key={doc.id}
                    className="flex items-center justify-between p-4 hover:bg-gray-900/40"
                  >
                    <div className="flex items-center gap-3">
                      <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-gray-900 border border-gray-800 text-indigo-400">
                        <FileText className="h-4 w-4" />
                      </div>
                      <div>
                        <span className="font-mono text-sm font-semibold text-gray-200">{doc.source}</span>
                        <div className="mt-0.5 flex items-center gap-2 text-xs text-gray-500">
                          <span className="rounded bg-gray-800 px-1.5 py-0.5 text-[10px] text-gray-400 uppercase">
                            {doc.doc_type}
                          </span>
                          <span>·</span>
                          <span>{doc.chunk_count || 1} embedded chunks</span>
                          <span>·</span>
                          <span>{new Date(doc.created_at).toLocaleDateString()}</span>
                        </div>
                      </div>
                    </div>

                    <button
                      onClick={() => handleDelete(doc.source)}
                      className="rounded-lg p-2 text-gray-500 transition-colors hover:bg-rose-500/10 hover:text-rose-400"
                      title="Delete from knowledge base"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Knowledge Graph Visualization */}
          <div className="mt-6 rounded-2xl border border-gray-800 bg-gray-900/60 p-6 backdrop-blur-sm">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                  <GitBranch className="h-5 w-5 text-emerald-400" />
                  Knowledge Graph (Concepts & Sources)
                </h2>
                <p className="mt-1 text-xs text-gray-400">
                  Extracted entities, technical terms, and cross-document relationships.
                </p>
              </div>
              <span className="text-xs text-gray-400">
                {graph.nodes.length} nodes · {graph.edges.length} edges
              </span>
            </div>

            {graph.nodes.length === 0 ? (
              <div className="mt-4 rounded-xl border border-dashed border-gray-800 py-10 text-center text-xs text-gray-500">
                Ingest documents to automatically generate your workspace knowledge graph.
              </div>
            ) : (
              <div className="mt-4 overflow-hidden rounded-xl border border-gray-800 bg-gray-950 p-3">
                <svg viewBox="0 0 600 280" className="w-full h-64">
                  {(() => {
                    const placed: Record<string, { x: number; y: number }> = {};
                    const nCount = graph.nodes.length;
                    graph.nodes.forEach((node, idx) => {
                      const angle = (2 * Math.PI * idx) / Math.max(1, nCount);
                      const r = node.kind === 'source' ? 65 : 112;
                      placed[node.id] = {
                        x: 300 + r * 1.9 * Math.cos(angle),
                        y: 140 + r * 0.9 * Math.sin(angle),
                      };
                    });
                    return (
                      <>
                        {graph.edges.slice(0, 40).map((e, i) => {
                          const p1 = placed[e.source];
                          const p2 = placed[e.target];
                          if (!p1 || !p2) return null;
                          return (
                            <line
                              key={i}
                              x1={p1.x}
                              y1={p1.y}
                              x2={p2.x}
                              y2={p2.y}
                              stroke="#334155"
                              strokeWidth="1.2"
                              strokeOpacity="0.7"
                            />
                          );
                        })}
                        {graph.nodes.map((node) => {
                          const p = placed[node.id];
                          const isSrc = node.kind === 'source';
                          return (
                            <g key={node.id} transform={`translate(${p.x}, ${p.y})`}>
                              <circle
                                r={isSrc ? 11 : 7}
                                fill={isSrc ? '#7c3aed' : '#10b981'}
                                stroke="#0f172a"
                                strokeWidth="2"
                              />
                              <text
                                y={isSrc ? -15 : 17}
                                textAnchor="middle"
                                fill={isSrc ? '#ddd6fe' : '#cbd5e1'}
                                fontSize="9.5"
                              >
                                {node.label.slice(0, 22)}
                              </text>
                            </g>
                          );
                        })}
                      </>
                    );
                  })()}
                </svg>
              </div>
            )}
          </div>

          {/* Source-Grounded Web Search */}
          <div className="mt-6 rounded-2xl border border-gray-800 bg-gray-900/60 p-6 backdrop-blur-sm">
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <Globe className="h-5 w-5 text-cyan-400" />
              Source-Grounded Web Research
            </h2>
            <p className="mt-1 text-xs text-gray-400">
              Query live external sources (SerpAPI / DuckDuckGo / Wikipedia) with preserved citation URLs.
            </p>
            <div className="mt-3 flex gap-2">
              <input
                type="text"
                placeholder="Search external research topic..."
                value={webQuery}
                onChange={(e) => setWebQuery(e.target.value)}
                onKeyDown={async (e) => {
                  if (e.key === 'Enter' && webQuery.trim()) {
                    setWebSearching(true);
                    try {
                      const res = await runWebSearch(webQuery.trim());
                      setWebResults(res.sources);
                    } finally {
                      setWebSearching(false);
                    }
                  }
                }}
                className="flex-1 rounded-xl border border-gray-700 bg-gray-950 px-3.5 py-2 text-xs text-white placeholder-gray-500"
              />
              <button
                disabled={webSearching || !webQuery.trim()}
                onClick={async () => {
                  setWebSearching(true);
                  try {
                    const res = await runWebSearch(webQuery.trim());
                    setWebResults(res.sources);
                  } finally {
                    setWebSearching(false);
                  }
                }}
                className="rounded-xl bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                {webSearching ? 'Searching...' : 'Find Sources'}
              </button>
            </div>
            {webResults.length > 0 && (
              <div className="mt-4 space-y-2">
                {webResults.map((hit, idx) => (
                  <div key={idx} className="rounded-xl border border-gray-800 bg-gray-950 p-3 text-xs">
                    <a
                      href={hit.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-semibold text-cyan-300 hover:underline"
                    >
                      {hit.title} <ExternalLink className="h-3 w-3" />
                    </a>
                    <p className="mt-1 text-[11px] text-gray-400">{hit.snippet}</p>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Persistent Project & Session Memory Panel (Capability #8) */}
          <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6 backdrop-blur-sm">
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <Brain className="h-5 w-5 text-violet-400" />
              Persistent Project &amp; Session Memory
            </h2>
            <p className="mt-1 text-xs text-gray-400">
              Facts saved here are automatically injected into every agent&apos;s working memory across workflows.
            </p>
            <div className="mt-3 flex flex-col gap-2">
              <input
                type="text"
                placeholder="Memory key (e.g. target_architecture, compliance_standard)"
                value={memKey}
                onChange={(e) => setMemKey(e.target.value)}
                className="rounded-xl border border-gray-700 bg-gray-950 px-3.5 py-2 text-xs text-white placeholder-gray-500"
              />
              <div className="flex gap-2">
                <input
                  type="text"
                  placeholder="Fact or constraint value..."
                  value={memVal}
                  onChange={(e) => setMemVal(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && handleAddMemory()}
                  className="flex-1 rounded-xl border border-gray-700 bg-gray-950 px-3.5 py-2 text-xs text-white placeholder-gray-500"
                />
                <button
                  disabled={savingMem || !memKey.trim() || !memVal.trim()}
                  onClick={handleAddMemory}
                  className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
                >
                  {savingMem ? 'Saving...' : 'Save Memory'}
                </button>
              </div>
            </div>
            <div className="mt-4 space-y-2 max-h-56 overflow-y-auto">
              {memories.length === 0 ? (
                <p className="text-xs text-gray-500">No project memories saved yet.</p>
              ) : (
                memories.map((mem) => (
                  <div
                    key={mem.id}
                    className="flex items-start justify-between gap-2 rounded-xl border border-gray-800 bg-gray-950 p-3 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-violet-300">{mem.memory_key}</span>
                        {mem.agent_role && (
                          <span className="rounded bg-gray-800 px-1.5 py-0.5 text-[10px] text-gray-400">
                            {mem.agent_role}
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-[11px] text-gray-300 whitespace-pre-wrap">{mem.memory_value}</p>
                    </div>
                    <button
                      onClick={() => handleDeleteMemory(mem.id)}
                      className="text-gray-500 hover:text-rose-400 p-1 shrink-0"
                      title="Delete memory"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
