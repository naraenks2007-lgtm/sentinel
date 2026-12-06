import React, { useEffect, useState } from 'react';
import { OctagonX, Play, ShieldCheck, XCircle } from 'lucide-react';
import { DbRecoveryModal } from '../components/DbRecoveryModal';
import { StatusBadge } from '../components/StatusBadge';
import { ApiError, apiFetch } from '../services/api';
import type { IncidentItem, RecoveryExecution, RemediationAction } from '../types/sentinel';

export function RecoveryPage() {
  const [actions, setActions] = useState<RemediationAction[]>([]);
  const [executions, setExecutions] = useState<RecoveryExecution[]>([]);
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [selectedIncident, setSelectedIncident] = useState('');
  const [selectedAction, setSelectedAction] = useState('restore_demo_config');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dbExecId, setDbExecId] = useState<string | null>(null);
  const [dbModalError, setDbModalError] = useState<string | null>(null);

  async function load() {
    const [a, e, i] = await Promise.all([
      apiFetch<RemediationAction[]>('/api/recovery/actions'),
      apiFetch<RecoveryExecution[]>('/api/recovery/executions'),
      apiFetch<IncidentItem[]>('/api/incidents'),
    ]);
    setActions(a);
    setExecutions(e);
    setIncidents(i);
    if (i.length > 0 && !selectedIncident) setSelectedIncident(i[0].id);
  }

  useEffect(() => {
    load();
  }, []);

  async function handlePropose(ev: React.FormEvent) {
    ev.preventDefault();
    const act = actions.find((a) => a.action_key === selectedAction);
    if (!act || !selectedIncident) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch('/api/recovery/proposals', {
        method: 'POST',
        body: JSON.stringify({
          incident_id: selectedIncident,
          action_key: act.action_key,
          target_service: act.allowed_target,
          rationale: `Operator proposed ${act.name}`,
          expected_impact: act.description,
        }),
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Proposal failed');
    } finally {
      setBusy(false);
    }
  }

  async function actOnExecution(
    id: string,
    action: 'approve' | 'reject' | 'execute' | 'stop',
    developerPassword?: string
  ) {
    if (action === 'execute' && !developerPassword) {
      const execObj = executions.find((x) => x.id === id);
      if (execObj && (execObj.target_service === 'demo-postgres' || execObj.action_key === 'recycle_demo_db_connections')) {
        setDbModalError(null);
        setDbExecId(id);
        return;
      }
    }
    setBusy(true);
    setError(null);
    setDbModalError(null);
    try {
      let body: string | undefined;
      if (action === 'approve' || action === 'reject') {
        body = JSON.stringify({ comment: `Operator ${action}` });
      } else if (action === 'execute' && developerPassword) {
        body = JSON.stringify({ developer_password: developerPassword, developer_concern_acknowledged: true });
      }
      await apiFetch(`/api/recovery/${id}/${action}`, { method: 'POST', body });
      setDbExecId(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError && err.code === 'developer_password_required') {
        if (developerPassword) setDbModalError(err.message);
        else setDbExecId(id);
      } else {
        setError(err instanceof Error ? err.message : 'Operation failed');
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-white">Controlled Recovery Center</h1>
        <p className="text-xs text-slate-400">Allowlisted remediation actions enforced by deterministic safety policy & human approval</p>
      </div>

      {error && <div className="rounded border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">{error}</div>}

      {/* Propose Allowlisted Action */}
      <form onSubmit={handlePropose} className="panel-card flex flex-wrap items-end gap-3">
        <div>
          <label className="mb-1 block text-xs text-slate-400">Incident</label>
          <select value={selectedIncident} onChange={(e) => setSelectedIncident(e.target.value)} className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white">
            {incidents.map((i) => (
              <option key={i.id} value={i.id}>{i.incident_code}: {i.title}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-xs text-slate-400">Allowlisted Action</label>
          <select value={selectedAction} onChange={(e) => setSelectedAction(e.target.value)} className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white">
            {actions.map((a) => (
              <option key={a.id} value={a.action_key}>{a.name} ({a.allowed_target})</option>
            ))}
          </select>
        </div>
        <button type="submit" disabled={busy || !selectedIncident} className="rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50">
          Propose Recovery
        </button>
      </form>

      {/* Executions Queue */}
      <div className="panel-card space-y-3">
        <h2 className="text-sm font-semibold text-white">Recovery Executions & Approvals</h2>
        {executions.length === 0 ? (
          <p className="text-xs text-slate-400">No recovery executions queued.</p>
        ) : (
          <div className="space-y-2">
            {executions.map((ex) => (
              <div key={ex.id} className="flex flex-wrap items-center justify-between gap-3 rounded border border-slate-800 bg-slate-950/70 p-3 text-xs">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-semibold text-white">{ex.action_key}</span>
                    <StatusBadge label={ex.target_service} />
                    <StatusBadge label={`Level ${ex.risk_tier || 2} (${ex.risk_level})`} />
                    <StatusBadge label={ex.status} />
                  </div>
                  <div className="text-slate-400">{ex.rationale}</div>
                  {ex.error_message && <div className="text-rose-400">{ex.error_message}</div>}
                </div>
                <div className="flex flex-wrap gap-2">
                  {ex.status === 'pending_approval' && (
                    <>
                      <button onClick={() => actOnExecution(ex.id, 'approve')} disabled={busy} className="flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-white hover:bg-emerald-500">
                        <ShieldCheck className="h-3.5 w-3.5" /> Approve
                      </button>
                      <button onClick={() => actOnExecution(ex.id, 'reject')} disabled={busy} className="flex items-center gap-1 rounded bg-rose-600 px-2.5 py-1 text-white hover:bg-rose-500">
                        <XCircle className="h-3.5 w-3.5" /> Reject
                      </button>
                    </>
                  )}
                  {ex.status === 'approved' && (
                    <button onClick={() => actOnExecution(ex.id, 'execute')} disabled={busy} className="flex items-center gap-1 rounded bg-amber-600 px-2.5 py-1 text-white hover:bg-amber-500">
                      <Play className="h-3.5 w-3.5" /> Execute
                    </button>
                  )}
                  {['pending_approval', 'approved', 'running'].includes(ex.status) && (
                    <button onClick={() => actOnExecution(ex.id, 'stop')} disabled={busy} className="flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-rose-300 hover:bg-rose-500/20">
                      <OctagonX className="h-3.5 w-3.5" /> Emergency Stop
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Action Catalog Reference */}
      <div className="panel-card space-y-2">
        <h2 className="text-sm font-semibold text-white">Allowlisted Backend Action Registry</h2>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {actions.map((a) => (
            <div key={a.id} className="rounded border border-slate-800 bg-slate-950/60 p-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-mono font-semibold text-sky-300">{a.action_key}</span>
                <StatusBadge label={`risk: ${a.risk_level}`} />
              </div>
              <p className="mt-1 text-slate-300">{a.description}</p>
              <div className="mt-1 text-[11px] text-slate-500">
                Target: {a.allowed_target} | Timeout: {a.timeout_seconds}s | Approval required: {String(a.requires_approval)}
              </div>
            </div>
          ))}
        </div>
      </div>
      <DbRecoveryModal
        open={Boolean(dbExecId)}
        busy={busy}
        error={dbModalError}
        onCancel={() => {
          setDbExecId(null);
          setDbModalError(null);
        }}
        onConfirm={async (pwd) => {
          if (dbExecId) await actOnExecution(dbExecId, 'execute', pwd);
        }}
      />
    </div>
  );
}
