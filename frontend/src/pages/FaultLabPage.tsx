import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { FlaskConical, OctagonX, Play } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';
import type { FaultExperiment, FaultScenario } from '../types/sentinel';

export function FaultLabPage() {
  const [scenarios, setScenarios] = useState<FaultScenario[]>([]);
  const [experiments, setExperiments] = useState<FaultExperiment[]>([]);
  const [duration, setDuration] = useState(60);
  const [intensity, setIntensity] = useState<'low' | 'medium' | 'high'>('medium');
  const [busy, setBusy] = useState(false);
  const [resultMsg, setResultMsg] = useState<string | null>(null);

  async function load() {
    const [s, e] = await Promise.all([
      apiFetch<FaultScenario[]>('/api/fault-lab/scenarios'),
      apiFetch<FaultExperiment[]>('/api/fault-lab/experiments'),
    ]);
    setScenarios(s);
    setExperiments(e);
  }

  useEffect(() => {
    load();
  }, []);

  async function triggerScenario(scenarioKey: string) {
    setBusy(true);
    setResultMsg(null);
    try {
      const res = await apiFetch<{ experiment: FaultExperiment; detection: { incident_code?: string; anomalies_detected: number } }>('/api/fault-lab/experiments', {
        method: 'POST',
        body: JSON.stringify({ scenario_key: scenarioKey, duration_seconds: duration, intensity }),
      });
      const incNote = res.detection.incident_code ? ` Opened incident ${res.detection.incident_code}.` : '';
      setResultMsg(`Started simulated experiment '${scenarioKey}'.${incNote}`);
      await load();
    } finally {
      setBusy(false);
    }
  }

  async function stopExperiment(expId: string) {
    setBusy(true);
    try {
      await apiFetch(`/api/fault-lab/experiments/${expId}/stop`, { method: 'POST' });
      setResultMsg('Emergency stop executed and isolated demo faults cleared.');
      await load();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Fault Injection Lab</h1>
          <p className="text-xs text-slate-400">
            Strictly scoped to the isolated Demo Environment. All observations generated during experiments are tagged <StatusBadge label="simulated" />.
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <label className="text-slate-400">Duration (s):</label>
          <input
            type="number"
            min={10}
            max={300}
            value={duration}
            onChange={(e) => setDuration(Number(e.target.value))}
            className="w-20 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white"
          />
          <label className="text-slate-400">Intensity:</label>
          <select
            value={intensity}
            onChange={(e) => setIntensity(e.target.value as 'low' | 'medium' | 'high')}
            className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white"
          >
            <option value="low">Low</option>
            <option value="medium">Medium</option>
            <option value="high">High</option>
          </select>
        </div>
      </div>

      {resultMsg && (
        <div className="rounded border border-violet-500/40 bg-violet-500/10 px-3 py-2 text-xs text-violet-200">{resultMsg}</div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {scenarios.map((sc) => (
          <div key={sc.scenario_key} className="panel-card flex flex-col justify-between space-y-3">
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 text-sm font-semibold text-white">
                  <FlaskConical className="h-4 w-4 text-violet-400" /> {sc.name}
                </span>
                <StatusBadge label={sc.target_service} />
              </div>
              <p className="text-xs text-slate-400">{sc.description}</p>
              <div className="text-[11px] text-slate-500">Tool: {sc.tool}</div>
            </div>
            <button
              onClick={() => triggerScenario(sc.scenario_key)}
              disabled={busy}
              className="flex w-full items-center justify-center gap-1.5 rounded bg-violet-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" /> Inject Fault
            </button>
          </div>
        ))}
      </div>

      {/* Experiment History */}
      <div className="panel-card space-y-3">
        <h2 className="text-sm font-semibold text-white">Recent Experiments</h2>
        {experiments.length === 0 ? (
          <p className="text-xs text-slate-400">No fault experiments executed yet.</p>
        ) : (
          <div className="space-y-2">
            {experiments.map((exp) => (
              <div key={exp.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800 bg-slate-950/70 p-3 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono font-semibold text-white">{exp.scenario_key}</span>
                  <StatusBadge label={exp.target_service} />
                  <StatusBadge label={exp.status} />
                  <StatusBadge label="simulated" />
                  {exp.incident_id && (
                    <Link to={`/incidents/${exp.incident_id}`} className="text-sky-400 hover:underline">
                      View Incident →
                    </Link>
                  )}
                </div>
                {exp.status === 'running' && (
                  <button
                    onClick={() => stopExperiment(exp.id)}
                    disabled={busy}
                    className="flex items-center gap-1 rounded bg-rose-600 px-2.5 py-1 text-xs text-white hover:bg-rose-500"
                  >
                    <OctagonX className="h-3.5 w-3.5" /> Emergency Stop
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
