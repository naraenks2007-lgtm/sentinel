import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { BrainCircuit, Check, CheckCircle2, FileText, RotateCcw, ShieldAlert, Wrench, XCircle } from 'lucide-react';
import { DbRecoveryModal } from '../components/DbRecoveryModal';
import { StatusBadge } from '../components/StatusBadge';
import { ApiError, apiFetch } from '../services/api';
import type { IncidentItem } from '../types/sentinel';

interface IncidentDetailPayload {
  incident: IncidentItem;
  latest_investigation?: {
    id: string;
    status: string;
    abstained: boolean;
    provider_used: string | null;
    model_used: string | null;
    error_message: string | null;
    missing_evidence: string[];
    coordinator_summary: string | null;
    duration_ms: number | null;
  } | null;
  alerts: Array<{ id: string; metric_name: string; observed_value: number; severity: string; message: string; source: string; provenance: string; acknowledged?: boolean }>;
  agent_findings: Array<{ id: string; agent_name: string; summary: string; missing_evidence: string[]; provider_used: string | null; model_used?: string | null }>;
  hypotheses: Array<{
    id: string;
    rank: number;
    hypothesis: string;
    suspected_service: string | null;
    confidence_label: string;
    calibration_status: string;
    supporting_evidence: Array<{ source: string; reference: string; observation: string }>;
    contradictory_evidence: string[];
    recommended_action_id: string | null;
  }>;
  recoveries: Array<{
    id: string;
    action_key: string;
    target_service: string;
    risk_level: string;
    risk_tier?: number;
    policy_decision?: string;
    status: string;
    rationale: string;
    error_message: string | null;
  }>;
  verifications: Array<{
    id: string;
    status?: string;
    outcome: string;
    health_check_passed: boolean;
    summary: string;
    next_recommendation?: string | null;
    verified_at: string;
  }>;
}

export function IncidentDetailPage() {
  const { id } = useParams();
  const [detail, setDetail] = useState<IncidentDetailPayload | null>(null);
  const [timeline, setTimeline] = useState<Array<{ id: string; event_type: string; actor: string; summary: string; created_at: string }>>([]);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dbPromptMode, setDbPromptMode] = useState<{ type: 'recover' | 'execute'; execId?: string } | null>(null);
  const [dbModalError, setDbModalError] = useState<string | null>(null);

  async function load() {
    if (!id) return;
    setError(null);
    try {
      const [d, tl] = await Promise.all([
        apiFetch<IncidentDetailPayload>(`/api/incidents/${id}`),
        apiFetch<Array<{ id: string; event_type: string; actor: string; summary: string; created_at: string }>>(`/api/incidents/${id}/timeline`),
      ]);
      setDetail(d);
      setTimeline(tl);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load incident details');
    }
  }

  useEffect(() => {
    load();
  }, [id]);

  async function runAction(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setFeedback(null);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Operation failed');
    } finally {
      setBusy(false);
    }
  }

  async function runInvestigate() {
    if (!id) return;
    await runAction(async () => {
      const res = await apiFetch<{ status: string; abstained: boolean; message?: string }>(`/api/incidents/${id}/investigate`, { method: 'POST' });
      setFeedback(`Investigation state: ${res.status}${res.message ? ` — ${res.message}` : ''}`);
      await load();
    });
  }

  async function handleAcknowledge() {
    if (!id) return;
    await runAction(async () => {
      await apiFetch(`/api/incidents/${id}/acknowledge`, { method: 'POST' });
      setFeedback('Incident and alerts acknowledged.');
      await load();
    });
  }

  async function handleEscalate() {
    if (!id) return;
    await runAction(async () => {
      await apiFetch(`/api/incidents/${id}/escalate`, { method: 'POST' });
      setFeedback('Incident escalated and report updated.');
      await load();
    });
  }

  async function handleApprove(execId: string) {
    await runAction(async () => {
      await apiFetch(`/api/recovery/${execId}/approve`, { method: 'POST', body: JSON.stringify({ comment: 'Approved by operator' }) });
      await load();
    });
  }

  async function handleReject(execId: string) {
    await runAction(async () => {
      await apiFetch(`/api/recovery/${execId}/reject`, { method: 'POST', body: JSON.stringify({ comment: 'Rejected by operator' }) });
      await load();
    });
  }

  async function executeApproved(execId: string, developerPassword?: string) {
    setBusy(true);
    setError(null);
    setFeedback(null);
    setDbModalError(null);
    try {
      const body = developerPassword
        ? JSON.stringify({ developer_password: developerPassword, developer_concern_acknowledged: true })
        : undefined;
      await apiFetch(`/api/recovery/${execId}/execute`, { method: 'POST', body });
      setFeedback('Recovery executed. Run independent verification to confirm service recovery.');
      setDbPromptMode(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError && err.code === 'developer_password_required') {
        if (developerPassword) setDbModalError(err.message);
        else setDbPromptMode({ type: 'execute', execId });
      } else {
        setError(err instanceof Error ? err.message : 'Operation failed');
      }
    } finally {
      setBusy(false);
    }
  }

  function handleExecute(execId: string) {
    const rec = detail?.recoveries.find((r) => r.id === execId);
    if (rec && (rec.target_service === 'demo-postgres' || rec.action_key === 'recycle_demo_db_connections')) {
      setDbModalError(null);
      setDbPromptMode({ type: 'execute', execId });
      return;
    }
    void executeApproved(execId);
  }

  async function handleVerify(execId?: string) {
    if (!id) return;
    await runAction(async () => {
      const qs = execId ? `?recovery_execution_id=${execId}` : '';
      const res = await apiFetch<{ status?: string; outcome: string }>(`/api/incidents/${id}/verify${qs}`, { method: 'POST' });
      setFeedback(`Verification ${res.status || res.outcome}: ${res.outcome}`);
      await load();
    });
  }

  async function executeAiRecover(developerPassword?: string) {
    if (!id) return;
    setBusy(true);
    setError(null);
    setFeedback(null);
    setDbModalError(null);
    try {
      const body = developerPassword
        ? JSON.stringify({ developer_password: developerPassword, developer_concern_acknowledged: true })
        : undefined;
      const res = await apiFetch<{
        incident_status: string;
        recovery?: { action_key: string; status: string; error_message?: string | null } | null;
        verification?: { status: string; outcome: string; summary: string } | null;
      }>(`/api/incidents/${id}/recover`, { method: 'POST', body });
      const actionNote = res.recovery ? `${res.recovery.action_key} (${res.recovery.status})` : 'no action';
      const verNote = res.verification ? `Verification ${res.verification.status} (${res.verification.outcome})` : '';
      setFeedback(`AI Recovery: ${actionNote}. ${verNote}`.trim());
      setDbPromptMode(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError && err.code === 'developer_password_required') {
        if (developerPassword) setDbModalError(err.message);
        else setDbPromptMode({ type: 'recover' });
      } else {
        setError(err instanceof Error ? err.message : 'Recovery failed');
      }
    } finally {
      setBusy(false);
    }
  }

  function handleAiRecover() {
    const isDb =
      detail?.incident.affected_services.includes('demo-postgres') ||
      detail?.incident.title.toLowerCase().includes('postgresql') ||
      detail?.incident.title.toLowerCase().includes('database');
    if (isDb) {
      setDbModalError(null);
      setDbPromptMode({ type: 'recover' });
      return;
    }
    void executeAiRecover();
  }

  async function handleGenerateReport() {
    if (!id) return;
    await runAction(async () => {
      await apiFetch('/api/reports/generate', { method: 'POST', body: JSON.stringify({ incident_id: id, report_format: 'markdown' }) });
      setFeedback('Incident report refreshed with latest incident data.');
    });
  }

  if (error && !detail) {
    return (
      <div className="rounded border border-rose-500/40 bg-rose-500/10 p-4 text-xs text-rose-300">
        {error}
        <button onClick={load} className="ml-3 rounded bg-rose-600 px-2.5 py-1 text-white">Retry</button>
      </div>
    );
  }
  if (!detail) return <div className="text-sm text-slate-400">Loading incident details...</div>;

  const { incident, latest_investigation: inv } = detail;
  const lastExecuted = detail.recoveries.find((r) => r.status === 'executed');
  const invStatus = inv?.status || 'NOT_STARTED';

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-sm font-bold text-sky-400">{incident.incident_code}</span>
            <StatusBadge label={incident.severity} />
            <StatusBadge label={incident.status} />
            <StatusBadge label={`Inv: ${invStatus}`} />
            <StatusBadge label={`Verify: ${incident.verification_status || 'NOT_STARTED'}`} />
            <StatusBadge label={incident.provenance} />
          </div>
          <h1 className="mt-1 text-xl font-semibold text-white">{incident.title}</h1>
          <p className="mt-1 text-xs text-slate-400">{incident.description}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {!incident.acknowledged && (
            <button onClick={handleAcknowledge} disabled={busy} className="flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700">
              <Check className="h-3.5 w-3.5" /> Acknowledge
            </button>
          )}
          <button onClick={runInvestigate} disabled={busy} className="flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50">
            {invStatus === 'FAILED' || invStatus === 'INSUFFICIENT_EVIDENCE' ? (
              <><RotateCcw className="h-3.5 w-3.5" /> Retry Investigation</>
            ) : (
              <><BrainCircuit className="h-3.5 w-3.5" /> Investigate with AI Agents</>
            )}
          </button>
          {incident.status !== 'resolved' && (
            <button onClick={handleAiRecover} disabled={busy} className="flex items-center gap-1.5 rounded bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50">
              <Wrench className="h-3.5 w-3.5" /> {busy ? 'Recovering...' : 'Recover with AI'}
            </button>
          )}
          <button onClick={() => handleVerify(lastExecuted?.id)} disabled={busy} className="flex items-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50">
            <CheckCircle2 className="h-3.5 w-3.5" /> Verify Recovery
          </button>
          <button onClick={handleEscalate} disabled={busy} className="rounded border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-300 hover:bg-amber-500/20">
            Escalate
          </button>
          <button onClick={handleGenerateReport} disabled={busy} className="flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700">
            <FileText className="h-3.5 w-3.5" /> Refresh Report
          </button>
        </div>
      </div>

      {error && <div className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">{error}</div>}
      {feedback && <div className="rounded border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">{feedback}</div>}
      {inv?.status === 'FAILED' && inv.error_message && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          <span>Investigation failed: {inv.error_message}</span>
          <button onClick={runInvestigate} disabled={busy} className="rounded bg-rose-600 px-2.5 py-1 text-white hover:bg-rose-500">
            Retry Investigation
          </button>
        </div>
      )}

      {/* Hypotheses & Evidence */}
      <div className="panel-card space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">Root-Cause Hypotheses & Evidence</h2>
          {inv?.provider_used && <span className="text-[11px] text-slate-400">Provider: {inv.provider_used} ({inv.model_used})</span>}
        </div>
        {detail.hypotheses.length === 0 ? (
          <p className="text-xs text-slate-400">
            {inv?.status === 'INSUFFICIENT_EVIDENCE'
              ? 'Insufficient evidence to determine the root cause.'
              : 'No root-cause hypothesis recorded yet.'}
          </p>
        ) : (
          detail.hypotheses.map((h) => (
            <div key={h.id} className="space-y-2 rounded border border-slate-800 bg-slate-950/70 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-medium text-white">#{h.rank}: {h.hypothesis}</span>
                <div className="flex gap-1.5">
                  <StatusBadge label={`Confidence: ${h.confidence_label}`} />
                  <StatusBadge label={h.calibration_status} />
                </div>
              </div>
              <div className="text-xs text-slate-400">
                Suspected origin: <span className="font-mono text-sky-300">{h.suspected_service || 'unknown'}</span> | Recommended action: <span className="font-mono text-emerald-300">{h.recommended_action_id || 'none'}</span>
              </div>
              {h.supporting_evidence.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[11px] font-semibold text-slate-300">Supporting Evidence:</div>
                  {h.supporting_evidence.map((ev, idx) => (
                    <div key={idx} className="text-xs text-slate-300">• [{ev.source}] <span className="font-mono text-slate-400">{ev.reference}</span>: {ev.observation}</div>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {/* Specialist Agent Findings */}
      {detail.agent_findings.length > 0 && (
        <div className="panel-card space-y-2">
          <h2 className="text-sm font-semibold text-white">Specialist Agent Findings</h2>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {detail.agent_findings.map((af) => (
              <div key={af.id} className="rounded border border-slate-800 bg-slate-950/60 p-2.5 text-xs space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-semibold text-sky-300">{af.agent_name}</span>
                  <StatusBadge label={af.provider_used || 'deterministic'} />
                </div>
                <p className="text-slate-300">{af.summary}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 3-Level Risk Remediation & Human Approval */}
      <div className="panel-card space-y-3">
        <h2 className="text-sm font-semibold text-white">Controlled Recovery & 3-Level Risk Policy</h2>
        {detail.recoveries.length === 0 ? (
          <p className="text-xs text-slate-400">No recovery actions proposed yet.</p>
        ) : (
          <div className="space-y-2">
            {detail.recoveries.map((rec) => (
              <div key={rec.id} className="flex flex-wrap items-center justify-between gap-3 rounded border border-slate-800 bg-slate-950/70 p-3">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-semibold text-white">{rec.action_key}</span>
                    <StatusBadge label={`target: ${rec.target_service}`} />
                    <StatusBadge label={`Level ${rec.risk_tier || 2} (${rec.risk_level})`} />
                    <StatusBadge label={rec.status} />
                  </div>
                  <p className="text-xs text-slate-400">{rec.rationale}</p>
                  {rec.policy_decision && <div className="text-[11px] text-slate-500">Policy: {rec.policy_decision}</div>}
                  {rec.error_message && <p className="text-xs text-rose-400">{rec.error_message}</p>}
                </div>
                <div className="flex flex-wrap gap-2">
                  {rec.status === 'pending_approval' && (
                    <>
                      <button onClick={() => handleApprove(rec.id)} disabled={busy} className="flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-xs text-white hover:bg-emerald-500">
                        <ShieldAlert className="h-3.5 w-3.5" /> Approve
                      </button>
                      <button onClick={() => handleReject(rec.id)} disabled={busy} className="flex items-center gap-1 rounded bg-rose-600 px-2.5 py-1 text-xs text-white hover:bg-rose-500">
                        <XCircle className="h-3.5 w-3.5" /> Reject
                      </button>
                    </>
                  )}
                  {rec.status === 'approved' && (
                    <button onClick={() => handleExecute(rec.id)} disabled={busy} className="rounded bg-amber-600 px-3 py-1 text-xs font-medium text-white hover:bg-amber-500">
                      Execute Approved Recovery
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Verification Results & Timeline */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="panel-card space-y-2">
          <h2 className="text-sm font-semibold text-white">Independent Verification History</h2>
          {detail.verifications.length === 0 ? (
            <p className="text-xs text-slate-400">Verification status: {incident.verification_status}. Click Verify Recovery after execution.</p>
          ) : (
            detail.verifications.map((v) => (
              <div key={v.id} className="space-y-1 rounded border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
                <div className="flex items-center justify-between">
                  <div className="flex gap-1.5">
                    <StatusBadge label={v.status || v.outcome} />
                    <StatusBadge label={v.outcome} />
                  </div>
                  <span className="text-[11px] text-slate-400">{new Date(v.verified_at).toLocaleString()}</span>
                </div>
                <p className="text-slate-300">{v.summary}</p>
                {v.next_recommendation && <p className="text-amber-300">Next step: {v.next_recommendation}</p>}
              </div>
            ))
          )}
        </div>

        <div className="panel-card space-y-2">
          <h2 className="text-sm font-semibold text-white">Incident Timeline</h2>
          <div className="max-h-64 space-y-2 overflow-y-auto">
            {timeline.map((ev) => (
              <div key={ev.id} className="border-l-2 border-sky-500/40 pl-3 text-xs">
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span className="font-mono text-sky-300">{ev.event_type}</span>
                  <span>{new Date(ev.created_at).toLocaleTimeString()}</span>
                </div>
                <div className="text-slate-200">{ev.summary}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
      <DbRecoveryModal
        open={Boolean(dbPromptMode)}
        title={`Developer Consent Required — ${incident.incident_code}`}
        busy={busy}
        error={dbModalError}
        onCancel={() => {
          setDbPromptMode(null);
          setDbModalError(null);
        }}
        onConfirm={async (pwd) => {
          if (dbPromptMode?.type === 'execute' && dbPromptMode.execId) {
            await executeApproved(dbPromptMode.execId, pwd);
          } else {
            await executeAiRecover(pwd);
          }
        }}
      />
    </div>
  );
}
