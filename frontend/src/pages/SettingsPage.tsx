import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';

interface SettingsStatus {
  workspace: { id: string; slug: string; name: string; environment: string; hindsight_bank_id: string };
  providers: {
    ollama_enabled: boolean;
    ollama?: { configured: boolean; available?: boolean; model: string; detail?: string };
    groq: { configured: boolean; available?: boolean; model: string; detail?: string };
    openrouter: { configured: boolean; available?: boolean; model: string; detail?: string };
  };
  memory: { configured: boolean; status: string; bank_id: string; error?: string; note: string };
  telemetry_sources: Array<{ name: string; source_type: string; endpoint_url: string; status: string; last_error?: string }>;
  security: { secrets_exposed_to_browser: boolean; ollama_dependency: boolean; recovery_requires_human_approval: boolean };
}

export function SettingsPage() {
  const [data, setData] = useState<SettingsStatus | null>(null);
  const [evaluation, setEvaluation] = useState<Record<string, unknown> | null>(null);
  const [probing, setProbing] = useState(false);

  async function load(probe = false) {
    setProbing(probe);
    try {
      const [s, e] = await Promise.all([
        apiFetch<SettingsStatus>(`/api/settings/status?probe_providers=${probe}`),
        apiFetch<Record<string, unknown>>('/api/dashboard/evaluation'),
      ]);
      setData(s);
      setEvaluation(e);
    } finally {
      setProbing(false);
    }
  }

  useEffect(() => {
    load(false);
  }, []);

  if (!data) return <div className="text-sm text-slate-400">Loading settings...</div>;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-white">Settings & Integration Health</h1>
          <p className="text-xs text-slate-400">Secrets are configured via backend environment variables and never exposed to the browser.</p>
        </div>
        <button onClick={() => load(true)} disabled={probing} className="flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500">
          <RefreshCw className="h-3.5 w-3.5" /> {probing ? 'Probing Providers...' : 'Test Provider Connections'}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="panel-card space-y-2 text-xs">
          <h2 className="text-sm font-semibold text-white">LLM Providers (Ollama + Groq + OpenRouter)</h2>
          {data.providers.ollama && (
            <div className="flex items-center justify-between rounded bg-slate-950/60 p-2">
              <span>Ollama ({data.providers.ollama.model})</span>
              <StatusBadge label={data.providers.ollama.configured ? (data.providers.ollama.available === false ? 'unavailable' : 'configured') : 'unconfigured'} />
            </div>
          )}
          <div className="flex items-center justify-between rounded bg-slate-950/60 p-2">
            <span>Groq ({data.providers.groq.model})</span>
            <StatusBadge label={data.providers.groq.configured ? (data.providers.groq.available === false ? 'unavailable' : 'configured') : 'unconfigured'} />
          </div>
          <div className="flex items-center justify-between rounded bg-slate-950/60 p-2">
            <span>OpenRouter ({data.providers.openrouter.model})</span>
            <StatusBadge label={data.providers.openrouter.configured ? (data.providers.openrouter.available === false ? 'unavailable' : 'configured') : 'unconfigured'} />
          </div>
          <div className="text-[11px] text-slate-400">Local Ollama enabled: <span className="font-mono">{String(data.providers.ollama_enabled)}</span></div>
        </div>

        <div className="panel-card space-y-2 text-xs">
          <h2 className="text-sm font-semibold text-white">Hindsight Persistent Memory</h2>
          <div className="flex items-center justify-between">
            <span>Bank ID: <span className="font-mono text-sky-300">{data.memory.bank_id}</span></span>
            <StatusBadge label={data.memory.status} />
          </div>
          {data.memory.error && <div className="text-amber-300">{data.memory.error}</div>}
          <div className="text-[11px] text-slate-400">{data.memory.note}</div>
        </div>
      </div>

      <div className="panel-card space-y-2 text-xs">
        <h2 className="text-sm font-semibold text-white">Telemetry Sources</h2>
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          {data.telemetry_sources.map((src) => (
            <div key={src.source_type} className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/60 p-2.5">
              <div>
                <div className="font-medium text-white">{src.name}</div>
                <div className="font-mono text-[11px] text-slate-400">{src.endpoint_url}</div>
              </div>
              <StatusBadge label={src.status} />
            </div>
          ))}
        </div>
      </div>

      {evaluation && (
        <div className="panel-card space-y-2 text-xs">
          <h2 className="text-sm font-semibold text-white">Measured Evaluation Metrics</h2>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <div><span className="text-slate-400">Investigations:</span> <div className="font-semibold text-white">{String(evaluation.total_investigations)}</div></div>
            <div><span className="text-slate-400">Avg Investigation (ms):</span> <div className="font-semibold text-white">{String(evaluation.avg_investigation_duration_ms ?? 'N/A')}</div></div>
            <div><span className="text-slate-400">Recovery Success %:</span> <div className="font-semibold text-white">{String(evaluation.recovery_success_rate_pct ?? 'N/A')}</div></div>
            <div><span className="text-slate-400">Verification Success %:</span> <div className="font-semibold text-white">{String(evaluation.verification_success_rate_pct ?? 'N/A')}</div></div>
            <div><span className="text-slate-400">MTTR (s):</span> <div className="font-semibold text-white">{String(evaluation.mean_time_to_recovery_seconds ?? 'N/A')}</div></div>
          </div>
          <p className="text-[11px] text-slate-400">{String(evaluation.root_cause_accuracy_note)}</p>
        </div>
      )}
    </div>
  );
}
