import { useEffect, useState, type ChangeEvent } from 'react';
import {
  BarChart3,
  Zap,
  ShieldAlert,
  Users,
  UploadCloud,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  FileCode2,
  TrendingUp,
} from 'lucide-react';
import {
  uploadDatasetBI,
  listBIAnalyses,
  getBIAnalysis,
  listAutomationRules,
  createAutomationRule,
  classifyAndTriggerAutomation,
  approveAutomationRun,
  rejectAutomationRun,
  listAutomationRuns,
  scanAuthorizedCode,
  listSecurityScans,
  evaluateCandidate,
  listCandidateEvaluations,
  submitHRDecision,
} from '../services/api';
import type {
  AutomationRule,
  AutomationRun,
  BIReportData,
  CandidateEvaluationItem,
  SecurityScanReport,
} from '../types/enterprise';

type DomainTab = 'bi' | 'automation' | 'security' | 'hr';

export function DomainSuite() {
  const [tab, setTab] = useState<DomainTab>('bi');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // #2 BI State
  const [biReport, setBiReport] = useState<BIReportData | null>(null);
  const [biProjectId, setBiProjectId] = useState<string | null>(null);
  const [biHistory, setBiHistory] = useState<Array<{ id: string; filename: string; row_count: number; column_count: number }>>([]);
  const [biUploading, setBiUploading] = useState(false);

  // #3 Automation State
  const [rules, setRules] = useState<AutomationRule[]>([]);
  const [runs, setRuns] = useState<AutomationRun[]>([]);
  const [ruleName, setRuleName] = useState('');
  const [ruleCat, setRuleCat] = useState('billing');
  const [ruleAction, setRuleAction] = useState<'notify' | 'webhook' | 'crm_update'>('notify');
  const [ruleTargetUrl, setRuleTargetUrl] = useState('');
  const [enquiryText, setEnquiryText] = useState('');
  const [autoTriggering, setAutoTriggering] = useState(false);

  // #4 Security Scan State
  const [targetName, setTargetName] = useState('app_service.py');
  const [scanCode, setScanCode] = useState('');
  const [scanDeps, setScanDeps] = useState('fastapi>=0.115.0\npyyaml==5.3');
  const [authConfirmed, setAuthConfirmed] = useState(true);
  const [scanResult, setScanResult] = useState<SecurityScanReport | null>(null);
  const [scanHistory, setScanHistory] = useState<Array<{ id: string; target_name: string; risk_score: number; overall_severity: string }>>([]);

  // #5 HR State
  const [jobTitle, setJobTitle] = useState('Fullstack AI Engineer');
  const [candidateName, setCandidateName] = useState('');
  const [reqSkills, setReqSkills] = useState('Python, FastAPI, React, TypeScript, Docker');
  const [resumeText, setResumeText] = useState('');
  const [resumeFile, setResumeFile] = useState<File | null>(null);
  const [evaluations, setEvaluations] = useState<CandidateEvaluationItem[]>([]);

  const refreshTab = async () => {
    setErrorMsg(null);
    try {
      const [biList, rList, runList, sList, hrList] = await Promise.all([
        listBIAnalyses().catch(() => []),
        listAutomationRules().catch(() => []),
        listAutomationRuns().catch(() => []),
        listSecurityScans().catch(() => []),
        listCandidateEvaluations().catch(() => []),
      ]);
      setBiHistory(biList);
      setRules(rList);
      setRuns(runList);
      setScanHistory(sList);
      setEvaluations(hrList);
    } catch { /* ignore */ }
  };

  useEffect(() => {
    refreshTab();
  }, []);

  const handleBiUpload = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBiUploading(true);
    setErrorMsg(null);
    try {
      const res = await uploadDatasetBI(file);
      setBiReport(res.report);
      setBiProjectId(res.project_id);
      await refreshTab();
    } catch (err: any) {
      setErrorMsg(err?.detail || err?.message || 'Dataset analysis failed');
    } finally {
      setBiUploading(false);
      e.target.value = '';
    }
  };

  const handleCreateRule = async () => {
    if (!ruleName.trim()) return;
    if (ruleAction === 'webhook' && !ruleTargetUrl.trim()) {
      setErrorMsg('Add an HTTPS webhook URL for this rule.');
      return;
    }
    try {
      await createAutomationRule({
        name: ruleName.trim(),
        trigger_category: ruleCat,
        action_type: ruleAction,
        target_url: ruleAction === 'webhook' ? ruleTargetUrl.trim() : undefined,
        requires_approval: true,
      });
      setRuleName('');
      setRuleTargetUrl('');
      await refreshTab();
    } catch (err: any) {
      setErrorMsg(err?.detail || 'Failed to create rule');
    }
  };

  const handleTriggerEnquiry = async () => {
    if (!enquiryText.trim()) return;
    setAutoTriggering(true);
    try {
      await classifyAndTriggerAutomation({ enquiry_text: enquiryText.trim(), require_human_approval: true });
      setEnquiryText('');
      await refreshTab();
    } catch (err: any) {
      setErrorMsg(err?.detail || 'Enquiry classification failed');
    } finally {
      setAutoTriggering(false);
    }
  };

  const handleRunSecurityScan = async () => {
    if (!scanCode.trim()) return;
    try {
      const res = await scanAuthorizedCode({
        target_name: targetName,
        code: scanCode,
        dependencies_text: scanDeps,
        authorized_confirmed: authConfirmed,
      });
      setScanResult(res);
      await refreshTab();
    } catch (err: any) {
      setErrorMsg(err?.detail || 'Security scan failed');
    }
  };

  const handleEvaluateCandidate = async () => {
    if (!candidateName.trim() || (!resumeText.trim() && !resumeFile)) return;
    const fd = new FormData();
    fd.append('job_title', jobTitle);
    fd.append('candidate_name', candidateName);
    fd.append('required_skills', reqSkills);
    fd.append('resume_text', resumeText);
    if (resumeFile) fd.append('file', resumeFile);
    try {
      await evaluateCandidate(fd);
      setCandidateName('');
      setResumeText('');
      setResumeFile(null);
      await refreshTab();
    } catch (err: any) {
      setErrorMsg(err?.detail || 'Candidate evaluation failed');
    }
  };

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <div className="mb-6">
        <span className="text-xs font-semibold uppercase tracking-wider text-violet-400">
          Specialized Domain Capabilities (#2 – #5)
        </span>
        <h1 className="mt-1 text-2xl font-bold text-white sm:text-3xl">Domain Intelligence Suite</h1>
        <p className="mt-1 text-sm text-gray-400">
          Data Analysis & BI Forecasting, Business Process Automation, Static Security Validation, and Human-Reviewed HR Intelligence.
        </p>
      </div>

      {errorMsg && (
        <div className="mb-5 flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-300">
          <AlertTriangle className="h-4 w-4 shrink-0" /> {errorMsg}
        </div>
      )}

      {/* Domain Tabs */}
      <div className="mb-6 flex flex-wrap gap-2 border-b border-gray-800 pb-3">
        {[
          { id: 'bi', label: 'Data & BI Analytics', icon: <BarChart3 className="h-4 w-4" /> },
          { id: 'automation', label: 'Process Automation', icon: <Zap className="h-4 w-4" /> },
          { id: 'security', label: 'Security & Risk Scan', icon: <ShieldAlert className="h-4 w-4" /> },
          { id: 'hr', label: 'Recruitment & HR', icon: <Users className="h-4 w-4" /> },
        ].map((item) => (
          <button
            key={item.id}
            onClick={() => setTab(item.id as DomainTab)}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold transition-all ${
              tab === item.id
                ? 'bg-violet-600 text-white shadow-sm'
                : 'text-gray-400 hover:bg-gray-800 hover:text-white'
            }`}
          >
            {item.icon} {item.label}
          </button>
        ))}
      </div>

      {/* TAB 1: Data Analysis & BI (#2) */}
      {tab === 'bi' && (
        <div className="space-y-6">
          <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
              <div>
                <h2 className="text-base font-semibold text-white">Upload Dataset (CSV, Excel .xlsx/.xls, JSON · max 25 MB)</h2>
                <p className="text-xs text-gray-400">
                  Runs automated deduplication, missing-value imputation, EDA stats, 3-period linear forecasting & anomaly detection.
                </p>
              </div>
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-violet-500">
                <UploadCloud className="h-4 w-4" />
                {biUploading ? 'Analyzing...' : 'Upload & Analyze Dataset'}
                <input type="file" accept=".csv,.xlsx,.xls,.json" className="hidden" onChange={handleBiUpload} />
              </label>
            </div>

            {biHistory.length > 0 && (
              <div className="mt-4 flex flex-wrap gap-2">
                {biHistory.slice(0, 6).map((item) => (
                  <button
                    key={item.id}
                    onClick={async () => {
                      const res = await getBIAnalysis(item.id);
                      setBiReport(res.report);
                      setBiProjectId(res.project_id);
                    }}
                    className="rounded-lg border border-gray-700 bg-gray-950 px-3 py-1.5 text-xs text-gray-300 hover:border-violet-500/40"
                  >
                    📊 {item.filename} ({item.row_count}×{item.column_count})
                  </button>
                ))}
              </div>
            )}
          </div>

          {biReport && (
            <div className="grid gap-6 lg:grid-cols-2">
              {/* Interactive Trend & Forecast SVG Chart */}
              <div className="rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                    <TrendingUp className="h-4 w-4 text-emerald-400" />
                    Trend & 3-Period Forecast ({biReport.chart_series.value_column || 'Series'})
                  </h3>
                  {biProjectId && (
                    <span className="text-[11px] text-violet-300">Packaged in Deliverables Center</span>
                  )}
                </div>

                {biReport.chart_series.values && biReport.chart_series.values.length > 1 ? (
                  <div className="rounded-xl border border-gray-800 bg-gray-950 p-4">
                    <svg viewBox="0 0 500 180" className="h-44 w-full">
                      {(() => {
                        const actual = biReport.chart_series.values || [];
                        const fc = biReport.chart_series.forecast_values || [];
                        const all = [...actual, ...fc];
                        const minV = Math.min(...all);
                        const maxV = Math.max(...all);
                        const span = maxV - minV || 1;
                        const pts = all.map((v, i) => ({
                          x: 20 + (i / Math.max(1, all.length - 1)) * 460,
                          y: 155 - ((v - minV) / span) * 130,
                          isFc: i >= actual.length,
                          v,
                        }));
                        const actLine = pts.slice(0, actual.length).map((p) => `${p.x},${p.y}`).join(' ');
                        const fcLine = pts.slice(actual.length - 1).map((p) => `${p.x},${p.y}`).join(' ');
                        return (
                          <>
                            <polyline fill="none" stroke="#8b5cf6" strokeWidth="2.5" points={actLine} />
                            <polyline fill="none" stroke="#10b981" strokeWidth="2" strokeDasharray="5,4" points={fcLine} />
                            {pts.map((p, idx) => (
                              <circle key={idx} cx={p.x} cy={p.y} r="3.5" fill={p.isFc ? '#10b981' : '#a78bfa'} />
                            ))}
                          </>
                        );
                      })()}
                    </svg>
                    <p className="mt-2 text-xs text-gray-400">
                      Trend: <strong className="text-white">{biReport.forecast.trend_direction}</strong> · Next 3 periods:{' '}
                      <span className="font-mono text-emerald-300">
                        {biReport.forecast.next_3_periods?.join(', ')}
                      </span>
                    </p>
                  </div>
                ) : (
                  <p className="text-xs text-gray-500">Not enough numeric rows to plot trend.</p>
                )}

                <h4 className="mt-4 text-xs font-semibold uppercase text-gray-400">Recommendations</h4>
                <ul className="mt-2 space-y-1.5 text-xs text-gray-300">
                  {biReport.recommendations.map((r, i) => (
                    <li key={i} className="rounded-lg bg-gray-950 p-2.5 border border-gray-800">{r}</li>
                  ))}
                </ul>
              </div>

              {/* Cleaning Log & Anomalies */}
              <div className="space-y-4 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
                <h3 className="text-sm font-semibold text-white">Cleaning Log & Detected Anomalies</h3>
                <div className="space-y-1 text-xs text-gray-300">
                  {biReport.cleaning_log.map((c, i) => (
                    <p key={i} className="rounded bg-gray-950 px-3 py-1.5">• {c}</p>
                  ))}
                </div>
                <h4 className="pt-2 text-xs font-semibold uppercase text-rose-400">
                  Anomalies ({biReport.anomalies.length})
                </h4>
                <div className="max-h-48 space-y-1.5 overflow-y-auto text-xs">
                  {biReport.anomalies.length === 0 ? (
                    <p className="text-gray-500">No statistical outliers flagged.</p>
                  ) : (
                    biReport.anomalies.map((a, idx) => (
                      <div key={idx} className="flex items-center justify-between rounded bg-rose-500/10 border border-rose-500/20 px-3 py-2 text-rose-200">
                        <span>Row {a.row_index} · <strong>{a.column}</strong> = {a.value}</span>
                        <span className="font-mono text-[11px]">Z={a.z_score}</span>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: Business Process Automation (#3) */}
      {tab === 'automation' && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-5 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="text-base font-semibold text-white">Classify Enquiry & Trigger Workflow</h2>
            <textarea
              rows={4}
              placeholder="Paste customer enquiry (e.g. 'Urgent: duplicate billing charge on invoice #442')..."
              value={enquiryText}
              onChange={(e) => setEnquiryText(e.target.value)}
              className="w-full rounded-xl border border-gray-700 bg-gray-950 p-3 text-xs text-white"
            />
            <button
              onClick={handleTriggerEnquiry}
              disabled={autoTriggering || !enquiryText.trim()}
              className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
            >
              {autoTriggering ? 'Classifying...' : 'Classify & Queue Action (Human Approval Gate)'}
            </button>

            <div className="border-t border-gray-800 pt-4 space-y-2">
              <h3 className="text-xs font-semibold uppercase text-gray-400">Automation Rules ({rules.length})</h3>
              <div className="flex gap-2">
                <input
                  type="text"
                  placeholder="Rule Name"
                  value={ruleName}
                  onChange={(e) => setRuleName(e.target.value)}
                  className="flex-1 rounded-xl border border-gray-700 bg-gray-950 px-3 py-1.5 text-xs text-white"
                />
                <select
                  value={ruleCat}
                  onChange={(e) => setRuleCat(e.target.value)}
                  className="rounded-xl border border-gray-700 bg-gray-950 px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="billing">billing</option>
                  <option value="technical_support">technical_support</option>
                  <option value="sales">sales</option>
                  <option value="compliance">compliance</option>
                </select>
                <select
                  aria-label="Automation action"
                  value={ruleAction}
                  onChange={(e) => setRuleAction(e.target.value as 'notify' | 'webhook' | 'crm_update')}
                  className="rounded-xl border border-gray-700 bg-gray-950 px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="notify">In-app notification</option>
                  <option value="webhook">HTTPS webhook</option>
                  <option value="crm_update">CRM update (not connected)</option>
                </select>
                {ruleAction === 'webhook' && (
                  <input
                    type="url"
                    required
                    placeholder="https://company.example/hook"
                    value={ruleTargetUrl}
                    onChange={(e) => setRuleTargetUrl(e.target.value)}
                    className="min-w-48 flex-1 rounded-xl border border-gray-700 bg-gray-950 px-3 py-1.5 text-xs text-white"
                  />
                )}
                <button
                  onClick={handleCreateRule}
                  className="rounded-xl bg-gray-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-gray-700"
                >
                  Add Rule
                </button>
              </div>
            </div>
          </div>

          <div className="space-y-3 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="text-base font-semibold text-white">Automation Runs & Approval Queue</h2>
            <div className="max-h-96 space-y-2.5 overflow-y-auto">
              {runs.length === 0 ? (
                <p className="text-xs text-gray-500">No automation runs yet.</p>
              ) : (
                runs.map((r) => (
                  <div key={r.id} className="rounded-xl border border-gray-800 bg-gray-950 p-3.5 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-violet-300 uppercase">
                        {r.classification} · {r.priority} priority
                      </span>
                      <span className="rounded-full bg-gray-800 px-2 py-0.5 text-[10px] uppercase text-gray-300">
                        {r.status}
                      </span>
                    </div>
                    <p className="mt-1.5 text-gray-400">{r.enquiry_text}</p>
                    {typeof r.action_result?.message === 'string' && (
                      <p className="mt-2 rounded-lg border border-gray-800 bg-gray-900 px-3 py-2 text-[11px] text-gray-300">
                        {r.action_result.message}
                      </p>
                    )}
                    {r.status === 'awaiting_approval' && (
                      <div className="mt-3 flex gap-2">
                        <button
                          onClick={async () => { await approveAutomationRun(r.id); await refreshTab(); }}
                          className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" /> Approve Action
                        </button>
                        <button
                          onClick={async () => { await rejectAutomationRun(r.id); await refreshTab(); }}
                          className="inline-flex items-center gap-1 rounded-lg bg-rose-600/80 px-3 py-1 text-[11px] font-semibold text-white hover:bg-rose-500"
                        >
                          <XCircle className="h-3.5 w-3.5" /> Reject
                        </button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: Security & Risk Management (#4) */}
      {tab === 'security' && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-4 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <FileCode2 className="h-4 w-4 text-rose-400" /> Static Security & Dependency Analyzer
            </h2>
            <input
              type="text"
              value={targetName}
              onChange={(e) => setTargetName(e.target.value)}
              className="w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-xs font-mono text-white"
              placeholder="Filename (e.g. app.py)"
            />
            <textarea
              rows={6}
              placeholder="Paste authorized Python/JS code to scan statically..."
              value={scanCode}
              onChange={(e) => setScanCode(e.target.value)}
              className="w-full rounded-xl border border-gray-700 bg-gray-950 p-3 font-mono text-xs text-white"
            />
            <textarea
              rows={2}
              placeholder="Optional requirements.txt lines..."
              value={scanDeps}
              onChange={(e) => setScanDeps(e.target.value)}
              className="w-full rounded-xl border border-gray-700 bg-gray-950 p-2.5 font-mono text-xs text-white"
            />
            <label className="flex items-center gap-2 text-xs text-gray-300">
              <input type="checkbox" checked={authConfirmed} onChange={(e) => setAuthConfirmed(e.target.checked)} />
              I confirm this code is authorized for static security analysis.
            </label>
            <button
              onClick={handleRunSecurityScan}
              disabled={!scanCode.trim()}
              className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
            >
              Run Static Security Scan
            </button>
          </div>

          <div className="space-y-4 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="text-base font-semibold text-white">Validation Findings ({scanHistory.length} scans)</h2>
            {scanResult ? (
              <div className="space-y-3 text-xs">
                <div className="flex items-center justify-between rounded-xl border border-gray-800 bg-gray-950 p-3">
                  <span>Overall Severity: <strong className="text-rose-400">{scanResult.report.overall_severity}</strong></span>
                  <span>Risk Score: <strong className="text-white">{scanResult.report.risk_score}/100</strong></span>
                </div>
                {scanResult.report.findings.map((f, idx) => (
                  <div key={idx} className="rounded-xl border border-rose-500/20 bg-rose-500/5 p-3">
                    <div className="flex justify-between font-semibold text-rose-300">
                      <span>[{f.rule_id}] {f.title}</span>
                      <span>Line {f.line} · {f.severity}</span>
                    </div>
                    <p className="mt-1 font-mono text-[11px] text-gray-400">{f.snippet}</p>
                    <p className="mt-1 text-emerald-300">Fix: {f.recommended_fix}</p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-gray-500">Submit authorized code on the left to inspect vulnerabilities & fixes.</p>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: Recruitment & HR Intelligence (#5) */}
      {tab === 'hr' && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-3 rounded-2xl border border-gray-800 bg-gray-900/60 p-6 text-xs">
            <h2 className="text-base font-semibold text-white">Candidate Profile & Skill Matcher</h2>
            <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-[11px] text-amber-200">
              Governance Rule: AI scores are decision-support aids only. Shortlisting & rejection strictly require human review.
            </p>
            <input
              type="text"
              placeholder="Job Title"
              value={jobTitle}
              onChange={(e) => setJobTitle(e.target.value)}
              className="w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
            />
            <input
              type="text"
              placeholder="Candidate Name"
              value={candidateName}
              onChange={(e) => setCandidateName(e.target.value)}
              className="w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
            />
            <input
              type="text"
              placeholder="Required Skills (comma-separated)"
              value={reqSkills}
              onChange={(e) => setReqSkills(e.target.value)}
              className="w-full rounded-xl border border-gray-700 bg-gray-950 px-3 py-2 text-white"
            />
            <textarea
              rows={4}
              placeholder="Paste resume text OR attach PDF/TXT below..."
              value={resumeText}
              onChange={(e) => setResumeText(e.target.value)}
              className="w-full rounded-xl border border-gray-700 bg-gray-950 p-3 text-white"
            />
            <input
              type="file"
              accept=".pdf,.txt,.md"
              onChange={(e) => setResumeFile(e.target.files?.[0] || null)}
              className="block w-full text-xs text-gray-400"
            />
            <p className="text-xs text-gray-500">Accepted: PDF, TXT, or Markdown · maximum 10 MB.</p>
            <button
              onClick={handleEvaluateCandidate}
              className="w-full rounded-xl bg-violet-600 py-2 font-semibold text-white hover:bg-violet-500"
            >
              Generate Skill Profile & Interview Questions
            </button>
          </div>

          <div className="space-y-3 rounded-2xl border border-gray-800 bg-gray-900/60 p-6">
            <h2 className="text-base font-semibold text-white">Human-Reviewed Shortlist Queue</h2>
            <div className="max-h-96 space-y-3 overflow-y-auto text-xs">
              {evaluations.length === 0 ? (
                <p className="text-gray-500">No candidate evaluations yet.</p>
              ) : (
                evaluations.map((ev) => (
                  <div key={ev.id} className="rounded-xl border border-gray-800 bg-gray-950 p-4 space-y-2">
                    <div className="flex items-center justify-between">
                      <div>
                        <strong className="text-sm text-white">{ev.candidate_name}</strong>
                        <span className="ml-2 text-gray-400">({ev.job_title})</span>
                      </div>
                      <span className="rounded-full bg-violet-500/20 px-2.5 py-0.5 font-mono font-semibold text-violet-300">
                        {ev.match_score}% match
                      </span>
                    </div>
                    <p className="text-[11px] text-emerald-300">
                      Matched: {ev.report.matched_required_skills.join(', ') || 'None'} · Missing:{' '}
                      <span className="text-amber-300">{ev.report.missing_required_skills.join(', ') || 'None'}</span>
                    </p>
                    <div className="text-[11px] text-gray-400">
                      Status: <strong className="uppercase text-white">{ev.review_status}</strong>
                    </div>
                    <div className="flex gap-2 pt-1">
                      <button
                        onClick={async () => { await submitHRDecision(ev.id, 'shortlisted_by_human'); await refreshTab(); }}
                        className="rounded-lg bg-emerald-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                      >
                        Human Shortlist
                      </button>
                      <button
                        onClick={async () => { await submitHRDecision(ev.id, 'rejected_by_human'); await refreshTab(); }}
                        className="rounded-lg bg-gray-800 px-3 py-1 text-[11px] font-semibold text-gray-300 hover:bg-rose-600 hover:text-white"
                      >
                        Human Reject
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
