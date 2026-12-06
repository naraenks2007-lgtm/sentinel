import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';
import type { ServiceItem } from '../types/sentinel';

export function ServicesPage() {
  const [services, setServices] = useState<ServiceItem[]>([]);
  const [selected, setSelected] = useState<ServiceItem | null>(null);
  const [deps, setDeps] = useState<{ upstream: unknown[]; downstream: unknown[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load(refresh = false, showSpinner = false) {
    if (showSpinner) setLoading(true);
    setError(null);
    try {
      const qs = refresh ? '?refresh=true' : '';
      const list = await apiFetch<ServiceItem[]>(`/api/services${qs}`);
      setServices(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load services');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(true, true);
    const timer = setInterval(() => {
      load(false, false);
    }, 5000);
    return () => clearInterval(timer);
  }, []);

  async function probeService(svc: ServiceItem) {
    setError(null);
    try {
      const updated = await apiFetch<ServiceItem>(`/api/services/${svc.id}/health`);
      setServices((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      const d = await apiFetch<{ upstream: unknown[]; downstream: unknown[] }>(`/api/services/${svc.id}/dependencies`);
      setSelected(updated);
      setDeps(d);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Health probe failed');
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-white">Monitored Services</h1>
          <p className="text-xs text-slate-400">Live service registry, health probes, and dependency metadata (auto-refreshes every 5s)</p>
        </div>
        <button onClick={() => load(true, true)} className="flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700">
          <RefreshCw className="h-3.5 w-3.5" /> Probe & Reload
        </button>
      </div>

      {error && (
        <div className="flex items-center justify-between rounded border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          <span>{error}</span>
          <button onClick={() => load(true, true)} className="rounded bg-rose-600 px-2.5 py-1 text-white hover:bg-rose-500">
            Retry
          </button>
        </div>
      )}

      {loading ? (
        <div className="text-sm text-slate-400">Loading services...</div>
      ) : (
        <div className="overflow-hidden rounded-lg border border-slate-800 bg-slate-900/80">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-900 text-slate-400">
              <tr>
                <th className="px-4 py-3">Service</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Owner</th>
                <th className="px-4 py-3">Version</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {services.map((svc) => (
                <tr key={svc.id} className="hover:bg-slate-800/40">
                  <td className="px-4 py-3">
                    <div className="font-medium text-white">{svc.name}</div>
                    <div className="font-mono text-[11px] text-slate-400">{svc.slug}</div>
                  </td>
                  <td className="px-4 py-3 text-slate-300">{svc.service_type}</td>
                  <td className="px-4 py-3 text-slate-300">{svc.owner}</td>
                  <td className="px-4 py-3 font-mono text-slate-300">{svc.version}</td>
                  <td className="px-4 py-3"><StatusBadge label={svc.status} /></td>
                  <td className="px-4 py-3 text-right">
                    <button
                      onClick={() => probeService(svc)}
                      className="rounded border border-sky-500/40 bg-sky-500/10 px-2.5 py-1 text-xs text-sky-300 hover:bg-sky-500/20"
                    >
                      Run Health Probe
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div className="panel-card space-y-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">Service Detail: {selected.name}</h2>
            <StatusBadge label={selected.status} />
          </div>
          <div className="text-xs text-slate-400">Health Endpoint: <span className="font-mono text-slate-200">{selected.health_endpoint || 'N/A'}</span></div>
          <div className="text-xs text-slate-400">
            Upstream edges: {deps?.upstream.length ?? 0} | Downstream edges: {deps?.downstream.length ?? 0}
          </div>
        </div>
      )}
    </div>
  );
}
