import React, { useEffect, useState } from 'react';
import { Pause, Play, RefreshCw } from 'lucide-react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { EmptyState } from '../components/EmptyState';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';

interface TimeseriesResponse {
  available: boolean;
  source: string;
  time_range: string;
  series: Array<{
    timestamp: string;
    request_volume?: number | null;
    error_rate?: number | null;
    latency_ms?: number | null;
    cpu_pct?: number | null;
    memory_pct?: number | null;
  }>;
}

interface MonitoringOverview {
  last_updated: string;
  telemetry_sources: Array<{ id: string; name: string; source_type: string; endpoint_url: string; status: string; last_error: string | null }>;
  services: Array<{ id: string; slug: string; name: string; status: string; last_checked_at: string | null }>;
  live_metrics: {
    available: boolean;
    source: string;
    provenance: string;
    observed_at?: string;
    error?: string;
    targets?: Array<{ job: string; instance: string; health: string; last_scrape: string | null; last_error: string | null }>;
    metrics: {
      request_rate_rps: number | null;
      error_rate_pct: number | null;
      error_count_2m?: number | null;
      avg_latency_ms: number | null;
      p95_latency_ms: number | null;
      p99_latency_ms: number | null;
      cpu_utilization_pct: number | null;
      memory_utilization_pct: number | null;
    };
  };
  firing_alerts: Array<{ id: string; metric_name: string; observed_value: number; severity: string; acknowledged: boolean; message: string; detected_at: string }>;
  logs: { available: boolean; error?: string; logs: Array<{ timestamp: string; service: string; line: string }> };
  traces: { available: boolean; source: string; traces: Array<Record<string, unknown>> };
}

export function MonitoringPage() {
  const [data, setData] = useState<MonitoringOverview | null>(null);
  const [series, setSeries] = useState<TimeseriesResponse | null>(null);
  const [logql, setLogql] = useState('{service=~".+"}');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [autoRefresh, setAutoRefresh] = useState(true);

  async function loadAll(showSpinner = false) {
    if (showSpinner) setLoading(true);
    setError(null);
    try {
      const [res, ts] = await Promise.all([
        apiFetch<MonitoringOverview>(`/api/monitoring/overview?logql=${encodeURIComponent(logql)}`),
        apiFetch<TimeseriesResponse>('/api/dashboard/metrics?minutes=30').catch(() => null),
      ]);
      setData(res);
      if (ts && Array.isArray(ts.series)) {
        setSeries(ts);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch live monitoring telemetry');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadAll(true);
  }, []);

  useEffect(() => {
    if (!autoRefresh) return;
    const timer = setInterval(() => {
      loadAll(false);
    }, 10000);
    return () => clearInterval(timer);
  }, [autoRefresh, logql]);

  const m = data?.live_metrics.metrics;
  const fmt = (v: number | null | undefined, suffix = '') => (v === null || v === undefined ? 'N/A' : `${v}${suffix}`);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Live Monitoring & Telemetry</h1>
          <p className="text-xs text-slate-400">
            Last updated: {data?.last_updated ? new Date(data.last_updated).toLocaleTimeString() : 'Never'}
            {data?.live_metrics.provenance && (
              <>
                {' '}• Provenance: <StatusBadge label={data.live_metrics.provenance} />
              </>
            )}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => setAutoRefresh(!autoRefresh)}
            className="flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
          >
            {autoRefresh ? <Pause className="h-3.5 w-3.5 text-emerald-400" /> : <Play className="h-3.5 w-3.5 text-slate-400" />}
            {autoRefresh ? 'Auto-Refresh: ON (10s)' : 'Auto-Refresh: PAUSED'}
          </button>
          <button
            onClick={() => loadAll(true)}
            className="flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh Now
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center justify-between rounded border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          <span>{error}</span>
          <button onClick={() => loadAll(true)} className="rounded bg-rose-600 px-2.5 py-1 text-white hover:bg-rose-500">
            Retry
          </button>
        </div>
      )}

      {/* Telemetry Sources */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {data?.telemetry_sources.map((src) => (
          <div key={src.id} className="panel-card space-y-1">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-white">{src.name}</span>
              <StatusBadge label={src.status === 'unavailable' ? 'monitoring_unavailable' : src.status} />
            </div>
            <div className="truncate font-mono text-[11px] text-slate-400">{src.endpoint_url}</div>
            {src.last_error && <div className="truncate text-[11px] text-amber-400">{src.last_error}</div>}
          </div>
        ))}
      </div>

      {/* Live Prometheus KPIs */}
      <div className="panel-card space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">Live Prometheus Metrics</h2>
          <StatusBadge label={data?.live_metrics.available ? 'healthy' : 'monitoring_unavailable'} />
        </div>
        {!data?.live_metrics.available ? (
          <EmptyState
            title="Monitoring Unavailable"
            description={data?.live_metrics.error || 'Prometheus is unreachable. No fabricated metrics are displayed.'}
          />
        ) : (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
            <div className="rounded border border-slate-800 bg-slate-950/70 p-2.5">
              <div className="text-[11px] text-slate-400">Request Rate</div>
              <div className="mt-1 text-base font-semibold text-white">{fmt(m?.request_rate_rps, ' req/s')}</div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-2.5">
              <div className="text-[11px] text-slate-400">Error Rate</div>
              <div className="mt-1 text-base font-semibold text-white">{fmt(m?.error_rate_pct, '%')}</div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-2.5">
              <div className="text-[11px] text-slate-400">Avg Latency</div>
              <div className="mt-1 text-base font-semibold text-white">{fmt(m?.avg_latency_ms, ' ms')}</div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-2.5">
              <div className="text-[11px] text-slate-400">P95 Latency</div>
              <div className="mt-1 text-base font-semibold text-white">{fmt(m?.p95_latency_ms, ' ms')}</div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-2.5">
              <div className="text-[11px] text-slate-400">CPU Utilization</div>
              <div className="mt-1 text-base font-semibold text-white">{fmt(m?.cpu_utilization_pct, '%')}</div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-2.5">
              <div className="text-[11px] text-slate-400">Memory Utilization</div>
              <div className="mt-1 text-base font-semibold text-white">{fmt(m?.memory_utilization_pct, '%')}</div>
            </div>
          </div>
        )}
      </div>

      {/* Telemetry Time-Series Graphs */}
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
              title="No time-series points available"
              description="Waiting for Prometheus scrapes or recorded metric observations."
            />
          )}
        </div>

        <div className="panel-card">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">Latency & Resource Utilization</h2>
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
              title="No latency/resource points available"
              description="Prometheus is either unreachable or has not collected samples yet."
            />
          )}
        </div>
      </div>

      {/* Service Health & Prometheus Targets & Firing Alerts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="panel-card space-y-2">
          <h2 className="text-sm font-semibold text-white">Service Health Probes</h2>
          {data?.services.map((s) => (
            <div key={s.id} className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/60 px-2.5 py-2 text-xs">
              <span className="font-mono text-slate-200">{s.slug}</span>
              <StatusBadge label={s.status} />
            </div>
          ))}
        </div>

        <div className="panel-card space-y-2">
          <h2 className="text-sm font-semibold text-white">Prometheus Scrape Targets</h2>
          {data?.live_metrics.targets?.length ? (
            data.live_metrics.targets.map((t, i) => (
              <div key={i} className="rounded border border-slate-800 bg-slate-950/60 px-2.5 py-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-slate-200">{t.job} ({t.instance})</span>
                  <StatusBadge label={t.health === 'up' ? 'healthy' : 'down'} />
                </div>
                {t.last_error && <div className="mt-1 truncate text-[11px] text-rose-400">{t.last_error}</div>}
              </div>
            ))
          ) : (
            <p className="text-xs text-slate-400">No Prometheus targets reported.</p>
          )}
        </div>

        <div className="panel-card space-y-2">
          <h2 className="text-sm font-semibold text-white">Active Firing Alerts</h2>
          {data?.firing_alerts.length ? (
            data.firing_alerts.map((a) => (
              <div key={a.id} className="rounded border border-slate-800 bg-slate-950/60 px-2.5 py-2 text-xs space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-amber-300">{a.metric_name}</span>
                  <StatusBadge label={a.severity} />
                </div>
                <div className="text-slate-300">{a.message}</div>
              </div>
            ))
          ) : (
            <p className="text-xs text-slate-400">No active firing alerts.</p>
          )}
        </div>
      </div>

      {/* Loki Logs Explorer */}
      <div className="panel-card space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-white">Loki Application Logs</h2>
          <div className="flex flex-wrap gap-2">
            <input
              value={logql}
              onChange={(e) => setLogql(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 font-mono text-xs text-slate-200"
            />
            <button onClick={() => loadAll(true)} className="rounded bg-sky-600 px-3 py-1 text-xs text-white hover:bg-sky-500">
              Query
            </button>
          </div>
        </div>

        {loading && !data ? (
          <div className="text-xs text-slate-400">Querying Loki...</div>
        ) : data?.logs.available && data.logs.logs.length > 0 ? (
          <div className="max-h-64 space-y-1 overflow-y-auto rounded bg-slate-950 p-3 font-mono text-[11px]">
            {data.logs.logs.map((entry, idx) => (
              <div key={idx} className="border-b border-slate-900 pb-1 text-slate-300">
                <span className="text-slate-500">{entry.timestamp}</span>{' '}
                <span className="text-sky-400">[{entry.service}]</span> {entry.line}
              </div>
            ))}
          </div>
        ) : (
          <EmptyState
            title="Loki logs unavailable or empty"
            description={data?.logs.error || 'No matching container log streams found.'}
          />
        )}
      </div>

      {/* OpenTelemetry Traces */}
      <div className="panel-card space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">OpenTelemetry Traces</h2>
          <span className="text-xs text-slate-400">Source: {data?.traces.source || 'otel'}</span>
        </div>
        {data?.traces.available && data.traces.traces.length > 0 ? (
          <div className="max-h-64 overflow-x-auto overflow-y-auto">
            <table className="w-full text-left font-mono text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2 pr-3">Trace ID</th>
                  <th className="py-2 pr-3">Service</th>
                  <th className="py-2 pr-3">Operation</th>
                  <th className="py-2 pr-3">Duration</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {data.traces.traces.map((tr, i) => (
                  <tr key={i}>
                    <td className="py-1.5 pr-3 text-sky-400">{String(tr.traceID || tr.trace_id || '').slice(0, 14)}</td>
                    <td className="py-1.5 pr-3">{String(tr.rootServiceName || tr.service_name || 'demo-api')}</td>
                    <td className="py-1.5 pr-3">{String(tr.rootTraceName || tr.operation || '-')}</td>
                    <td className="py-1.5 pr-3">{String(tr.durationMs || tr.duration_ms || '-')} ms</td>
                    <td className="py-1.5"><StatusBadge label={String(tr.status || 'OK')} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            title="No OpenTelemetry traces recorded yet"
            description="Traffic hitting Demo API will emit OTLP spans to Tempo / Sentinel OTel receiver."
          />
        )}
      </div>
    </div>
  );
}
