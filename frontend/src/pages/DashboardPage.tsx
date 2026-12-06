import React, { useEffect, useState } from 'react';
import { RefreshCw, ScanSearch, Wrench } from 'lucide-react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { DbRecoveryModal } from '../components/DbRecoveryModal';
import { EmptyState } from '../components/EmptyState';
import { StatusBadge } from '../components/StatusBadge';
import { ApiError, apiFetch } from '../services/api';
import type { DashboardSummary } from '../types/sentinel';

interface TimeseriesPoint {
  timestamp: string;
  request_volume?: number | null;
  error_rate?: number | null;
  latency_ms?: number | null;
  cpu_pct?: number | null;
  memory_pct?: number | null;
}

interface ActivityData {
  recent_incidents: Array<{
    id: string;
    incident_code: string;
    title: string;
    severity: string;
    status: string;
    provenance: string;
    updated_at: string;
  }>;
  recent_audit_events: Array<{
    id: string;
    action: string;
    resource_type: string;
    outcome: string;
    created_at: string;
  }>;
}

export function DashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [series, setSeries] = useState<{ available: boolean; source: string; time_range: string; series: TimeseriesPoint[] } | null>(null);
  const [activity, setActivity] = useState<ActivityData | null>(null);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [recoveringId, setRecoveringId] = useState<string | null>(null);
  const [dbTarget, setDbTarget] = useState<{ id: string; code: string } | null>(null);
  const [dbModalError, setDbModalError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load(refreshHealth = false) {
    setError(null);
    try {
      const [sum, ts, act] = await Promise.all([
        apiFetch<DashboardSummary>(`/api/dashboard/summary?refresh_health=${refreshHealth}`),
        apiFetch<{ available: boolean; source: string; time_range: string; series: TimeseriesPoint[] }>('/api/dashboard/metrics?minutes=30'),
        apiFetch<ActivityData>('/api/dashboard/activity'),
      ]);
      setSummary(sum);
      setSeries(ts);
      setActivity(act);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load dashboard');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(true);
    const timer = setInterval(() => {
      load(false);
    }, 10000);
    return () => clearInterval(timer);
  }, []);

  async function handleRunDetection() {
    setScanning(true);
    try {
      await apiFetch('/api/detection/run', { method: 'POST' });
      await load(true);
    } finally {
      setScanning(false);
    }
  }

  async function executeRecoverIncident(incId: string, code: string, developerPassword?: string) {
    setRecoveringId(incId);
    setFeedback(null);
    setDbModalError(null);
    try {
      const body = developerPassword
        ? JSON.stringify({ developer_password: developerPassword, developer_concern_acknowledged: true })
        : undefined;
      const res = await apiFetch<{
        recovery?: { action_key: string; status: string } | null;
        verification?: { status: string; outcome: string } | null;
      }>(`/api/incidents/${incId}/recover`, { method: 'POST', body });
      const act = res.recovery ? `${res.recovery.action_key} (${res.recovery.status})` : 'checked';
      const ver = res.verification ? `Verification: ${res.verification.status}` : '';
      setFeedback(`${code}: ${act}. ${ver}`.trim());
      setDbTarget(null);
      await load(true);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'developer_password_required') {
        if (developerPassword) setDbModalError(err.message);
        else setDbTarget({ id: incId, code });
      } else {
        setError(err instanceof Error ? err.message : `Failed to recover ${code}`);
      }
    } finally {
      setRecoveringId(null);
    }
  }

  function handleRecoverIncident(inc: ActivityData['recent_incidents'][number]) {
    const t = inc.title.toLowerCase();
    if (t.includes('postgresql') || t.includes('database') || t.includes('demo-postgres')) {
      setDbModalError(null);
      setDbTarget({ id: inc.id, code: inc.incident_code });
      return;
    }
    void executeRecoverIncident(inc.id, inc.incident_code);
  }

  if (loading) return <div className="text-sm text-slate-400">Loading operational telemetry...</div>;
  if (error) return <div className="rounded border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-300">{error}</div>;
  if (!summary) return null;

  const m = summary.telemetry.metrics;
  const fmt = (v: number | null, suffix = '') => (v === null || v === undefined ? 'N/A' : `${v}${suffix}`);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Operational Overview</h1>
          <p className="text-xs text-slate-400">
            Workspace: {summary.workspace.name} • Provenance: <StatusBadge label={summary.telemetry.provenance} />
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => load(true)}
            className="flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh Probes
          </button>
          <button
            onClick={handleRunDetection}
            disabled={scanning}
            className="flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <ScanSearch className="h-3.5 w-3.5" /> {scanning ? 'Scanning...' : 'Run Anomaly Scan'}
          </button>
        </div>
      </div>

      {/* Top KPI Cards */}
      {feedback && (
        <div className="rounded border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">{feedback}</div>
      )}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <div className="panel-card">
          <div className="text-xs text-slate-400">Overall System Health</div>
          <div className="mt-2 flex items-center justify-between">
            <StatusBadge label={summary.overall_health} />
            <span className="text-xs text-slate-400">
              {summary.healthy_services}/{summary.monitored_services} healthy
            </span>
          </div>
        </div>
        <div className="panel-card">
          <div className="text-xs text-slate-400">Active / Resolved Incidents</div>
          <div className="mt-2 text-2xl font-semibold text-white">
            {summary.active_incidents} <span className="text-sm font-normal text-slate-400">/ {summary.resolved_incidents}</span>
          </div>
        </div>
        <div className="panel-card">
          <div className="text-xs text-slate-400">Firing / Critical Alerts</div>
          <div className="mt-2 text-2xl font-semibold text-white">
            {summary.firing_alerts} <span className="text-sm font-normal text-rose-400">({summary.critical_alerts} critical)</span>
          </div>
        </div>
        <div className="panel-card">
          <div className="text-xs text-slate-400">Service Availability</div>
          <div className="mt-2 text-2xl font-semibold text-white">
            {fmt(summary.service_availability_pct, '%')}
          </div>
        </div>
      </div>

      {/* Real Telemetry KPIs */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-6">
        <div className="panel-card">
          <div className="text-[11px] text-slate-400">Error Rate</div>
          <div className="mt-1 text-lg font-semibold">{fmt(m.error_rate_pct, '%')}</div>
        </div>
        <div className="panel-card">
          <div className="text-[11px] text-slate-400">Avg Latency</div>
          <div className="mt-1 text-lg font-semibold">{fmt(m.avg_latency_ms, ' ms')}</div>
        </div>
        <div className="panel-card">
          <div className="text-[11px] text-slate-400">P95 Latency</div>
          <div className="mt-1 text-lg font-semibold">{fmt(m.p95_latency_ms, ' ms')}</div>
        </div>
        <div className="panel-card">
          <div className="text-[11px] text-slate-400">P99 Latency</div>
          <div className="mt-1 text-lg font-semibold">{fmt(m.p99_latency_ms, ' ms')}</div>
        </div>
        <div className="panel-card">
          <div className="text-[11px] text-slate-400">CPU / Memory</div>
          <div className="mt-1 text-lg font-semibold">
            {fmt(m.cpu_utilization_pct, '%')} / {fmt(m.memory_utilization_pct, '%')}
          </div>
        </div>
        <div className="panel-card">
          <div className="text-[11px] text-slate-400">Subsystem Status</div>
          <div className="mt-1 flex flex-wrap gap-1">
            <StatusBadge label={`Mem: ${summary.memory_status}`} />
            <StatusBadge label={`Inv: ${summary.ai_investigation_status}`} />
          </div>
        </div>
      </div>

      {/* Real Prometheus Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="panel-card">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">Request Volume & Error Rate</h2>
            <span className="text-[11px] text-slate-400">
              Source: {series?.source || 'prometheus'} | Range: {series?.time_range || 'last_30m'}
            </span>
          </div>
          {series && series.available && series.series.length > 0 ? (
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height={224}>
                <LineChart data={series.series}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="timestamp" tick={{ fontSize: 10, fill: '#94a3b8' }} />
                  <YAxis tick={{ fontSize: 10, fill: '#94a3b8' }} />
                  <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }} />
                  <Line type="monotone" dataKey="request_volume" name="Req/s" stroke="#38bdf8" dot={false} connectNulls />
                  <Line type="monotone" dataKey="error_rate" name="Error %" stroke="#fb7185" dot={false} connectNulls />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState
              title="No live Prometheus time-series data yet"
              description="Start the Docker Compose observability stack or generate demo traffic to view real Prometheus metrics. Sentinel never renders fabricated chart series."
            />
          )}
        </div>

        <div className="panel-card">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">Response Latency & Resource Utilization</h2>
            <span className="text-[11px] text-slate-400">
              Source: {series?.source || 'prometheus'} | Range: {series?.time_range || 'last_30m'}
            </span>
          </div>
          {series && series.available && series.series.length > 0 ? (
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height={224}>
                <LineChart data={series.series}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="timestamp" tick={{ fontSize: 10, fill: '#94a3b8' }} />
                  <YAxis tick={{ fontSize: 10, fill: '#94a3b8' }} />
                  <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }} />
                  <Line type="monotone" dataKey="latency_ms" name="Latency (ms)" stroke="#f59e0b" dot={false} connectNulls />
                  <Line type="monotone" dataKey="cpu_pct" name="CPU %" stroke="#34d399" dot={false} connectNulls />
                  <Line type="monotone" dataKey="memory_pct" name="Memory %" stroke="#a78bfa" dot={false} connectNulls />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState
              title="Latency & Resource Series Empty"
              description="Prometheus is either unreachable or has not scraped demo-api samples yet."
            />
          )}
        </div>
      </div>

      {/* Recent Incidents & Audit Events */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="panel-card">
          <h2 className="mb-3 text-sm font-semibold text-white">Recent Incidents</h2>
          {activity?.recent_incidents.length ? (
            <div className="space-y-2">
              {activity.recent_incidents.map((inc) => (
                <div key={inc.id} className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs">
                  <div>
                    <span className="font-mono text-sky-400">{inc.incident_code}</span>{' '}
                    <span className="text-slate-200">{inc.title}</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <StatusBadge label={inc.severity} />
                    <StatusBadge label={inc.status} />
                    {inc.status !== 'resolved' && (
                      <button
                        onClick={() => handleRecoverIncident(inc)}
                        disabled={recoveringId === inc.id}
                        className="inline-flex items-center gap-1 rounded bg-amber-600 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-amber-500 disabled:opacity-50"
                      >
                        <Wrench className="h-3 w-3" /> {recoveringId === inc.id ? 'Recovering...' : 'Recover'}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-400">No incidents recorded yet. Use the Fault Injection Lab to trigger a controlled scenario.</p>
          )}
        </div>

        <div className="panel-card">
          <h2 className="mb-3 text-sm font-semibold text-white">Recent Audit Activity</h2>
          {activity?.recent_audit_events.length ? (
            <div className="space-y-2">
              {activity.recent_audit_events.slice(0, 6).map((ev) => (
                <div key={ev.id} className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs">
                  <span className="font-mono text-slate-300">{ev.action}</span>
                  <StatusBadge label={ev.outcome} />
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-400">No audit events recorded yet.</p>
          )}
        </div>
      </div>
      <DbRecoveryModal
        open={Boolean(dbTarget)}
        title={dbTarget ? `Developer Consent Required — ${dbTarget.code}` : undefined}
        busy={Boolean(dbTarget && recoveringId === dbTarget.id)}
        error={dbModalError}
        onCancel={() => {
          setDbTarget(null);
          setDbModalError(null);
        }}
        onConfirm={async (pwd) => {
          if (dbTarget) await executeRecoverIncident(dbTarget.id, dbTarget.code, pwd);
        }}
      />
    </div>
  );
}
