import React, { useEffect, useState } from 'react';
import { BrainCircuit } from 'lucide-react';
import { EmptyState } from '../components/EmptyState';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';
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

export function InvestigationPage() {
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [findings, setFindings] = useState<Finding[]>([]);
  const [hypotheses, setHypotheses] = useState<Array<{ id: string; hypothesis: string; confidence_label: string; calibration_status: string; recommended_action_id: string | null }>>([]);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    apiFetch<IncidentItem[]>('/api/incidents').then((list) => {
      setIncidents(list);
      if (list.length > 0) setSelectedId(list[0].id);
    });
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    Promise.all([
      apiFetch<Finding[]>(`/api/incidents/${selectedId}/findings`),
      apiFetch<Array<{ id: string; hypothesis: string; confidence_label: string; calibration_status: string; recommended_action_id: string | null }>>(`/api/incidents/${selectedId}/hypotheses`),
    ]).then(([f, h]) => {
      setFindings(f);
      setHypotheses(h);
    });
  }, [selectedId]);

  async function triggerInvestigation() {
    if (!selectedId) return;
    setRunning(true);
    try {
      await apiFetch(`/api/incidents/${selectedId}/investigate`, { method: 'POST' });
      const [f, h] = await Promise.all([
        apiFetch<Finding[]>(`/api/incidents/${selectedId}/findings`),
        apiFetch<Array<{ id: string; hypothesis: string; confidence_label: string; calibration_status: string; recommended_action_id: string | null }>>(`/api/incidents/${selectedId}/hypotheses`),
      ]);
      setFindings(f);
      setHypotheses(h);
    } finally {
      setRunning(false);
    }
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
        </div>
      </div>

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
        </>
      )}
    </div>
  );
}
