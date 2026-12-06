import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { BrainCircuit, CheckCircle2, Play, ShieldCheck, Wrench } from 'lucide-react';
import { DbRecoveryModal } from '../components/DbRecoveryModal';
import { EmptyState } from '../components/EmptyState';
import { StatusBadge } from '../components/StatusBadge';
import { ApiError, apiFetch } from '../services/api';
import type { IncidentItem } from '../types/sentinel';

interface Finding {
  id: string;
  agent_name: string;
  summary: string;
  findings: Array<{ source: string; reference: string; observation: string; provenance: string }>;
  possible_explanations: string[];
  missing_evidence: string[];
  provider_used: string | null;
  model_used: string | null;
  tokens_used: number;
  latency_ms: number;
}

interface RecoveryItem {
  id: string;
  action_key: string;
  target_service: string;
  risk_level: string;
  risk_tier?: number;
  status: string;
  rationale: string;
  error_message: string | null;
}

export function InvestigationPage() {
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [findings, setFindings] = useState<Finding[]>([]);
  const [hypotheses, setHypotheses] = useState<Array<{ id: string; hypothesis: string; confidence_label: string; calibration_status: string; recommended_action_id: string | null }>>([]);
  const [recoveries, setRecoveries] = useState<RecoveryItem[]>([]);
  const [running, setRunning] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const [dbPromptOpen, setDbPromptOpen] = useState(false);
  const [dbModalError, setDbModalError] = useState<string | null>(null);

  async function loadIncidentInvestigation(incId: string) {
    const [f, h, d] = await Promise.all([
      apiFetch<Finding[]>(`/api/incidents/${incId}/findings`),
      apiFetch<Array<{ id: string; hypothesis: string; confidence_label: string; calibration_status: string; recommended_action_id: string | null }>>(`/api/incidents/${incId}/hypotheses`),
      apiFetch<{ recoveries: RecoveryItem[] }>(`/api/incidents/${incId}`).catch(() => ({ recoveries: [] })),
    ]);
    setFindings(f);
    setHypotheses(h);
    setRecoveries(d.recoveries || []);
  }

  useEffect(() => {
    apiFetch<IncidentItem[]>('/api/incidents').then((list) => {
      setIncidents(list);
      if (list.length > 0) setSelectedId(list[0].id);
    });
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    loadIncidentInvestigation(selectedId).catch((err) => {
      setActionErr(err instanceof Error ? err.message : 'Failed to load investigation');
    });
  }, [selectedId]);

  async function triggerInvestigation() {
    if (!selectedId) return;
    setRunning(true);
    setActionErr(null);
    setActionMsg(null);
    try {
      const res = await apiFetch<{ status: string; message?: string }>(`/api/incidents/${selectedId}/investigate`, { method: 'POST' });
      setActionMsg(`Investigation ${res.status}${res.message ? `: ${res.message}` : ''}`);
      await loadIncidentInvestigation(selectedId);
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : 'Investigation failed');
    } finally {
      setRunning(false);
    }
  }

  async function handleRecoveryAction(execId: string, act: 'approve' | 'execute') {
    setRunning(true);
    setActionErr(null);
    setActionMsg(null);
    try {
      const body = act === 'approve' ? JSON.stringify({ comment: 'Approved from Investigation view' }) : undefined;
      await apiFetch(`/api/recovery/${execId}/${act}`, { method: 'POST', body });
      setActionMsg(act === 'approve' ? 'Recovery approved. Click Execute to run it.' : 'Recovery executed. Click Verify Recovery to confirm health.');
      await loadIncidentInvestigation(selectedId);
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : `Recovery ${act} failed`);
    } finally {
      setRunning(false);
    }
  }

  async function handleVerify() {
    if (!selectedId) return;
    setRunning(true);
    setActionErr(null);
    setActionMsg(null);
    try {
      const lastExec = recoveries.find((r) => r.status === 'executed');
      const qs = lastExec ? `?recovery_execution_id=${lastExec.id}` : '';
      const res = await apiFetch<{ status?: string; outcome: string }>(`/api/incidents/${selectedId}/verify${qs}`, { method: 'POST' });
      setActionMsg(`Verification ${res.status || res.outcome}: ${res.outcome}`);
      await loadIncidentInvestigation(selectedId);
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : 'Verification failed');
    } finally {
      setRunning(false);
    }
  }

  async function executeAiRecover(developerPassword?: string) {
    if (!selectedId) return;
    setRunning(true);
    setActionErr(null);
    setActionMsg(null);
    setDbModalError(null);
    try {
      const body = developerPassword
        ? JSON.stringify({ developer_password: developerPassword, developer_concern_acknowledged: true })
        : undefined;
      const res = await apiFetch<{
        recovery?: { action_key: string; status: string } | null;
        verification?: { status: string; outcome: string } | null;
      }>(`/api/incidents/${selectedId}/recover`, { method: 'POST', body });
      const act = res.recovery ? `${res.recovery.action_key} (${res.recovery.status})` : 'no action';
      const ver = res.verification ? `Verification ${res.verification.status} (${res.verification.outcome})` : '';
      setActionMsg(`AI Recovery: ${act}. ${ver}`.trim());
      setDbPromptOpen(false);
      await loadIncidentInvestigation(selectedId);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'developer_password_required') {
        if (developerPassword) setDbModalError(err.message);
        else setDbPromptOpen(true);
      } else {
        setActionErr(err instanceof Error ? err.message : 'AI recovery failed');
      }
    } finally {
      setRunning(false);
    }
  }

  function handleAiRecover() {
    const selectedInc = incidents.find((i) => i.id === selectedId);
    const isDb =
      selectedInc?.affected_services.includes('demo-postgres') ||
      selectedInc?.title.toLowerCase().includes('postgresql') ||
      selectedInc?.title.toLowerCase().includes('database');
    if (isDb) {
      setDbModalError(null);
      setDbPromptOpen(true);
      return;
    }
    void executeAiRecover();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Multi-Agent AI Investigation</h1>
          <p className="text-xs text-slate-400">Specialist agents inspect metrics, logs, traces, and Hindsight memory before Root Cause Coordinator synthesis</p>
        </div>
        <div className="flex gap-2">
          <select
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value)}
            className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
          >
            {incidents.map((i) => (
              <option key={i.id} value={i.id}>{i.incident_code}: {i.title}</option>
            ))}
          </select>
          <button
            onClick={triggerInvestigation}
            disabled={!selectedId || running}
            className="flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <BrainCircuit className="h-3.5 w-3.5" /> {running ? 'Investigating...' : 'Run Investigation'}
          </button>
          {selectedId && (
            <>
              <button
                onClick={handleAiRecover}
                disabled={running}
                className="flex items-center gap-1.5 rounded bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
              >
                <Wrench className="h-3.5 w-3.5" /> {running ? 'Working...' : 'Recover with AI'}
              </button>
              <button
                onClick={handleVerify}
                disabled={running}
                className="flex items-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                <CheckCircle2 className="h-3.5 w-3.5" /> Verify Recovery
              </button>
            </>
          )}
        </div>
      </div>

      {actionErr && <div className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">{actionErr}</div>}
      {actionMsg && <div className="rounded border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">{actionMsg}</div>}

      {findings.length === 0 ? (
        <EmptyState
          title="No specialist agent findings yet"
          description="Select an incident and click 'Run Investigation' to execute the multi-agent pipeline."
        />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {findings.map((f) => (
              <div key={f.id} className="panel-card space-y-2">
                <div className="flex items-center justify-between">
                  <h2 className="font-mono text-sm font-semibold text-sky-300">{f.agent_name}</h2>
                  <div className="flex gap-1.5 text-[11px] text-slate-400">
                    <StatusBadge label={f.provider_used || 'deterministic'} />
                    <span>{f.latency_ms}ms</span>
                  </div>
                </div>
                <p className="text-xs text-slate-200">{f.summary}</p>
                {f.findings.length > 0 && (
                  <div className="space-y-1 border-t border-slate-800 pt-2">
                    {f.findings.map((item, i) => (
                      <div key={i} className="text-xs text-slate-300">
                        • <span className="font-mono text-emerald-400">[{item.source}]</span> {item.observation}
                      </div>
                    ))}
                  </div>
                )}
                {f.missing_evidence.length > 0 && (
                  <div className="rounded bg-amber-500/10 p-2 text-[11px] text-amber-300">
                    Missing evidence: {f.missing_evidence.join('; ')}
                  </div>
                )}
              </div>
            ))}
          </div>

          <div className="panel-card space-y-2">
            <h2 className="text-sm font-semibold text-white">Root Cause Coordinator Synthesis</h2>
            {hypotheses.length === 0 ? (
              <p className="text-xs text-amber-300">Insufficient evidence to determine the root cause.</p>
            ) : (
              hypotheses.map((h) => (
                <div key={h.id} className="rounded border border-slate-800 bg-slate-950/70 p-3 text-xs space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-white">{h.hypothesis}</span>
                    <div className="flex gap-1.5">
                      <StatusBadge label={h.confidence_label} />
                      <StatusBadge label={h.calibration_status} />
                    </div>
                  </div>
                  <div className="text-slate-400">Recommended allowlisted action: <span className="font-mono text-emerald-300">{h.recommended_action_id || 'none'}</span></div>
                </div>
              ))
            )}
          </div>

          {recoveries.length > 0 && (
            <div className="panel-card space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-white">AI Recovery Proposals</h2>
                <Link to={`/incidents/${selectedId}`} className="text-xs text-sky-400 hover:underline">
                  Full Incident View →
                </Link>
              </div>
              {recoveries.map((rec) => (
                <div key={rec.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800 bg-slate-950/70 p-3 text-xs">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono font-semibold text-white">{rec.action_key}</span>
                      <StatusBadge label={rec.target_service} />
                      <StatusBadge label={`Level ${rec.risk_tier || 2}`} />
                      <StatusBadge label={rec.status} />
                    </div>
                    <div className="text-slate-400">{rec.rationale}</div>
                    {rec.error_message && <div className="text-rose-400">{rec.error_message}</div>}
                  </div>
                  <div className="flex gap-2">
                    {rec.status === 'pending_approval' && (
                      <button
                        onClick={() => handleRecoveryAction(rec.id, 'approve')}
                        disabled={running}
                        className="flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-white hover:bg-emerald-500"
                      >
                        <ShieldCheck className="h-3.5 w-3.5" /> Approve
                      </button>
                    )}
                    {rec.status === 'approved' && (
                      <button
                        onClick={() => handleRecoveryAction(rec.id, 'execute')}
                        disabled={running}
                        className="flex items-center gap-1 rounded bg-amber-600 px-2.5 py-1 text-white hover:bg-amber-500"
                      >
                        <Play className="h-3.5 w-3.5" /> Execute
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
      <DbRecoveryModal
        open={dbPromptOpen}
        busy={running}
        error={dbModalError}
        onCancel={() => {
          setDbPromptOpen(false);
          setDbModalError(null);
        }}
        onConfirm={async (pwd) => {
          await executeAiRecover(pwd);
        }}
      />
    </div>
  );
}
