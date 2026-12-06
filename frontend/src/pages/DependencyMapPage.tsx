import React, { useEffect, useState } from 'react';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';
import type { DependencyGraph, IncidentItem } from '../types/sentinel';

interface BacktrackResult {
  affected_services: string[];
  upstream_callers: string[];
  downstream_dependencies: string[];
  suspected_origin: {
    service_slug: string;
    service_name: string;
    status: string;
    evidence_score: number;
    reasons: string[];
  } | null;
  candidates: Array<{
    service_slug: string;
    role_in_path: string;
    status: string;
    evidence_score: number;
    earliest_alert_at: string | null;
    reasons: string[];
  }>;
  graph: DependencyGraph;
}

const NODE_POSITIONS: Record<string, { x: number; y: number }> = {
  'demo-frontend': { x: 80, y: 120 },
  'toxiproxy-gateway': { x: 260, y: 120 },
  'demo-api': { x: 450, y: 120 },
  'demo-worker': { x: 640, y: 60 },
  'demo-postgres': { x: 640, y: 185 },
};

export function DependencyMapPage() {
  const [graph, setGraph] = useState<DependencyGraph | null>(null);
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [selectedIncident, setSelectedIncident] = useState('');
  const [backtrack, setBacktrack] = useState<BacktrackResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadGraph() {
    try {
      setError(null);
      const [g, incs] = await Promise.all([
        apiFetch<DependencyGraph>('/api/dependencies/graph'),
        apiFetch<IncidentItem[]>('/api/incidents'),
      ]);
      setGraph(g);
      setIncidents(incs);
      if (incs.length > 0 && !selectedIncident) setSelectedIncident(incs[0].id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load dependency map');
    }
  }

  useEffect(() => {
    loadGraph();
    const timer = setInterval(() => {
      loadGraph();
    }, 10000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!selectedIncident) return;
    apiFetch<BacktrackResult>(`/api/incidents/${selectedIncident}/backtrack`)
      .then(setBacktrack)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load backtracking'));
  }, [selectedIncident]);

  const suspectedSlug = backtrack?.suspected_origin?.service_slug;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Service Dependency Map & Backtracking</h1>
          <p className="text-xs text-slate-400">Traces failure propagation upstream/downstream using real health, alerts, and trace spans</p>
        </div>
        {incidents.length > 0 && (
          <select
            value={selectedIncident}
            onChange={(e) => setSelectedIncident(e.target.value)}
            className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
          >
            {incidents.map((i) => (
              <option key={i.id} value={i.id}>Backtrack {i.incident_code}: {i.title}</option>
            ))}
          </select>
        )}
      </div>

      {error && (
        <div className="rounded border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">{error}</div>
      )}

      {/* SVG Topology Visualization */}
      <div className="panel-card overflow-x-auto">
        <svg viewBox="0 0 800 260" className="h-64 w-full min-w-[640px]">
          <defs>
            <marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
              <path d="M0,0 L0,6 L7,3 z" fill="#475569" />
            </marker>
          </defs>
          {graph?.edges.map((edge) => {
            const p1 = NODE_POSITIONS[edge.source_slug] || { x: 100, y: 120 };
            const p2 = NODE_POSITIONS[edge.target_slug] || { x: 300, y: 120 };
            return (
              <g key={edge.id}>
                <line
                  x1={p1.x + 65}
                  y1={p1.y}
                  x2={p2.x - 65}
                  y2={p2.y}
                  stroke="#475569"
                  strokeWidth={2}
                  markerEnd="url(#arrow)"
                />
                <text x={(p1.x + p2.x) / 2} y={(p1.y + p2.y) / 2 - 6} fill="#94a3b8" fontSize="10" textAnchor="middle">
                  {edge.dependency_type}
                </text>
              </g>
            );
          })}
          {graph?.nodes.map((node, idx) => {
            const pos = NODE_POSITIONS[node.slug] || { x: 100 + idx * 140, y: 120 };
            const isOrigin = node.slug === suspectedSlug;
            const stroke = isOrigin
              ? '#f43f5e'
              : node.status === 'healthy'
              ? '#10b981'
              : node.status === 'down'
              ? '#ef4444'
              : '#38bdf8';
            return (
              <g key={node.id} transform={`translate(${pos.x - 65}, ${pos.y - 26})`}>
                <rect width="130" height="52" rx="8" fill="#0f172a" stroke={stroke} strokeWidth={isOrigin ? 2.5 : 1.5} />
                <text x="65" y="21" fill="#f8fafc" fontSize="11" fontWeight="600" textAnchor="middle">
                  {node.slug}
                </text>
                <text x="65" y="38" fill="#94a3b8" fontSize="10" textAnchor="middle">
                  {node.status} {isOrigin ? '★ origin' : ''}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {/* Backtracking Candidate Analysis */}
      {backtrack && (
        <div className="panel-card space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">Backtracking Candidates</h2>
            {backtrack.suspected_origin && (
              <StatusBadge label={`Suspected Origin: ${backtrack.suspected_origin.service_slug}`} />
            )}
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {backtrack.candidates.map((c) => (
              <div key={c.service_slug} className="rounded border border-slate-800 bg-slate-950/70 p-3 text-xs space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-semibold text-white">{c.service_slug}</span>
                  <div className="flex gap-1.5">
                    <StatusBadge label={c.role_in_path} />
                    <StatusBadge label={`score: ${c.evidence_score}`} />
                  </div>
                </div>
                <div className="text-slate-400">
                  {c.reasons.length ? c.reasons.join(' • ') : 'No direct fault signals observed'}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
