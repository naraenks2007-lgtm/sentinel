import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { EmptyState } from '../components/EmptyState';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';

interface TelemetrySource {
  id: string;
  name: string;
  source_type: string;
  endpoint_url: string;
  status: string;
  last_error: string | null;
}

export function MonitoringPage() {
  const [sources, setSources] = useState<TelemetrySource[]>([]);
  const [logs, setLogs] = useState<{ available: boolean; error?: string; logs: Array<{ timestamp: string; service: string; line: string }> } | null>(null);
  const [traces, setTraces] = useState<{ available: boolean; source: string; traces: Array<Record<string, unknown>> } | null>(null);
  const [logql, setLogql] = useState('{job=~".+"}');
  const [loading, setLoading] = useState(true);

  async function loadAll() {
    setLoading(true);
    try {
      const [s, l, t] = await Promise.all([
        apiFetch<TelemetrySource[]>('/api/telemetry/sources?refresh=true'),
        apiFetch<{ available: boolean; error?: string; logs: Array<{ timestamp: string; service: string; line: string }> }>(`/api/telemetry/logs?logql=${encodeURIComponent(logql)}`),
        apiFetch<{ available: boolean; source: string; traces: Array<Record<string, unknown>> }>('/api/telemetry/traces'),
      ]);
      setSources(s);
      setLogs(l);
      setTraces(t);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-white">Monitoring & Telemetry Explorer</h1>
          <p className="text-xs text-slate-400">Live Prometheus, Loki logs, and OpenTelemetry trace spans</p>
        </div>
        <button onClick={loadAll} className="flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700">
          <RefreshCw className="h-3.5 w-3.5" /> Refresh Telemetry
        </button>
      </div>

      {/* Telemetry Sources */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
        {sources.map((src) => (
          <div key={src.id} className="panel-card space-y-1">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-white">{src.name}</span>
              <StatusBadge label={src.status} />
            </div>
            <div className="truncate font-mono text-[11px] text-slate-400">{src.endpoint_url}</div>
            {src.last_error && <div className="truncate text-[11px] text-amber-400">{src.last_error}</div>}
          </div>
        ))}
      </div>

      {/* Loki Logs Explorer */}
      <div className="panel-card space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-white">Loki Application Logs</h2>
          <div className="flex gap-2">
            <input
              value={logql}
              onChange={(e) => setLogql(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 font-mono text-xs text-slate-200"
            />
            <button onClick={loadAll} className="rounded bg-sky-600 px-3 py-1 text-xs text-white hover:bg-sky-500">
              Query
            </button>
          </div>
        </div>

        {loading ? (
          <div className="text-xs text-slate-400">Querying Loki...</div>
        ) : logs?.available && logs.logs.length > 0 ? (
          <div className="max-h-64 space-y-1 overflow-y-auto rounded bg-slate-950 p-3 font-mono text-[11px]">
            {logs.logs.map((entry, idx) => (
              <div key={idx} className="border-b border-slate-900 pb-1 text-slate-300">
                <span className="text-slate-500">{entry.timestamp}</span>{' '}
                <span className="text-sky-400">[{entry.service}]</span> {entry.line}
              </div>
            ))}
          </div>
        ) : (
          <EmptyState
            title="Loki logs unavailable or empty"
            description={logs?.error || 'Start Loki + Promtail via Docker Compose to stream container logs.'}
          />
        )}
      </div>

      {/* OpenTelemetry Traces */}
      <div className="panel-card space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">OpenTelemetry Traces</h2>
          <span className="text-xs text-slate-400">Source: {traces?.source || 'otel'}</span>
        </div>
        {traces?.available && traces.traces.length > 0 ? (
          <div className="max-h-64 overflow-y-auto">
            <table className="w-full text-left font-mono text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2">Trace ID</th>
                  <th className="py-2">Service</th>
                  <th className="py-2">Operation</th>
                  <th className="py-2">Duration</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {traces.traces.map((tr, i) => (
                  <tr key={i}>
                    <td className="py-1.5 text-sky-400">{String(tr.traceID || tr.trace_id || '').slice(0, 14)}</td>
                    <td className="py-1.5">{String(tr.rootServiceName || tr.service_name || 'demo-api')}</td>
                    <td className="py-1.5">{String(tr.rootTraceName || tr.operation || '-')}</td>
                    <td className="py-1.5">{String(tr.durationMs || tr.duration_ms || '-')} ms</td>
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
