import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { EmptyState } from '../components/EmptyState';
import { StatusBadge } from '../components/StatusBadge';
import { apiFetch } from '../services/api';
import type { IncidentItem } from '../types/sentinel';

export function IncidentsPage() {
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [showCreate, setShowCreate] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [severity, setSeverity] = useState<'low' | 'medium' | 'high' | 'critical'>('high');

  async function load() {
    const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : '';
    const data = await apiFetch<IncidentItem[]>(`/api/incidents${qs}`);
    setIncidents(data);
  }

  useEffect(() => {
    load();
  }, [statusFilter]);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    await apiFetch('/api/incidents', {
      method: 'POST',
      body: JSON.stringify({
        title,
        description,
        severity,
        primary_service_slug: 'demo-api',
        affected_services: ['demo-api'],
        provenance: 'real',
      }),
    });
    setTitle('');
    setDescription('');
    setShowCreate(false);
    await load();
  }

  const filtered = incidents.filter(
    (i) =>
      i.title.toLowerCase().includes(search.toLowerCase()) ||
      i.incident_code.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Incidents</h1>
          <p className="text-xs text-slate-400">Full lifecycle: Detected → Investigating → Root Cause → Approval → Recovery → Verifying → Resolved</p>
        </div>
        <button
          onClick={() => setShowCreate(!showCreate)}
          className="flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
        >
          <Plus className="h-3.5 w-3.5" /> New Incident
        </button>
      </div>

      {showCreate && (
        <form onSubmit={handleCreate} className="panel-card space-y-3">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <input
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Incident title"
              className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white md:col-span-2"
            />
            <select
              value={severity}
              onChange={(e) => setSeverity(e.target.value as 'low' | 'medium' | 'high' | 'critical')}
              className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            >
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
              <option value="critical">Critical</option>
            </select>
          </div>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Observed symptoms..."
            className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            rows={2}
          />
          <button type="submit" className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500">
            Create Incident
          </button>
        </form>
      )}

      <div className="flex flex-wrap gap-3">
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search by code or title..."
          className="w-64 rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
        />
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
        >
          <option value="">All statuses</option>
          <option value="detected">Detected</option>
          <option value="investigating">Investigating</option>
          <option value="awaiting_approval">Awaiting Approval</option>
          <option value="verifying">Verifying</option>
          <option value="resolved">Resolved</option>
          <option value="insufficient_evidence">Insufficient Evidence</option>
        </select>
      </div>

      {filtered.length === 0 ? (
        <EmptyState
          title="No matching incidents"
          description="Trigger a scenario in the Fault Injection Lab or create an incident manually."
        />
      ) : (
        <div className="overflow-hidden rounded-lg border border-slate-800 bg-slate-900/80">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-900 text-slate-400">
              <tr>
                <th className="px-4 py-3">Code</th>
                <th className="px-4 py-3">Title</th>
                <th className="px-4 py-3">Severity</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Provenance</th>
                <th className="px-4 py-3">Affected Services</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {filtered.map((inc) => (
                <tr key={inc.id} className="hover:bg-slate-800/40">
                  <td className="px-4 py-3 font-mono text-sky-400">{inc.incident_code}</td>
                  <td className="px-4 py-3 font-medium text-white">{inc.title}</td>
                  <td className="px-4 py-3"><StatusBadge label={inc.severity} /></td>
                  <td className="px-4 py-3"><StatusBadge label={inc.status} /></td>
                  <td className="px-4 py-3"><StatusBadge label={inc.provenance} /></td>
                  <td className="px-4 py-3 text-slate-300">{inc.affected_services.join(', ') || '-'}</td>
                  <td className="px-4 py-3 text-right">
                    <Link
                      to={`/incidents/${inc.id}`}
                      className="rounded border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700"
                    >
                      Inspect
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
