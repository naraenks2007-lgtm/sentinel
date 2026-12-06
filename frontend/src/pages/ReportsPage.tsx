import React, { useEffect, useState } from 'react';
import { Download, FileText } from 'lucide-react';
import { apiFetch, downloadReportFile } from '../services/api';
import type { IncidentItem } from '../types/sentinel';

interface ReportSummary {
  id: string;
  incident_id: string;
  title: string;
  report_format: string;
  version?: number;
  last_trigger_event?: string;
  created_at: string;
  updated_at?: string;
}

export function ReportsPage() {
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [selectedIncident, setSelectedIncident] = useState('');
  const [format, setFormat] = useState<'markdown' | 'pdf' | 'json'>('markdown');
  const [preview, setPreview] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setError(null);
    try {
      const [incs, reps] = await Promise.all([
        apiFetch<IncidentItem[]>('/api/incidents'),
        apiFetch<ReportSummary[]>('/api/reports'),
      ]);
      setIncidents(incs);
      setReports(reps);
      if (incs.length > 0 && !selectedIncident) setSelectedIncident(incs[0].id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load reports');
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function generate() {
    if (!selectedIncident) return;
    setBusy(true);
    setError(null);
    try {
      const rep = await apiFetch<{ markdown_content: string; json_content?: Record<string, unknown> }>('/api/reports/generate', {
        method: 'POST',
        body: JSON.stringify({ incident_id: selectedIncident, report_format: format }),
      });
      setPreview(format === 'json' ? JSON.stringify(rep.json_content, null, 2) : rep.markdown_content);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to generate report');
    } finally {
      setBusy(false);
    }
  }

  async function viewReport(r: ReportSummary) {
    setError(null);
    try {
      const rep = await apiFetch<{ markdown_content: string; json_content?: Record<string, unknown> }>(`/api/reports/${r.id}`);
      setPreview(r.report_format === 'json' ? JSON.stringify(rep.json_content, null, 2) : rep.markdown_content);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load report preview');
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-white">Incident Reports</h1>
        <p className="text-xs text-slate-400">Automatically refreshed across incident lifecycle events. View in-app or export as Markdown, PDF, or JSON.</p>
      </div>

      {error && <div className="rounded border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">{error}</div>}

      <div className="panel-card flex flex-wrap items-center gap-3">
        <select value={selectedIncident} onChange={(e) => setSelectedIncident(e.target.value)} className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white">
          {incidents.map((i) => (
            <option key={i.id} value={i.id}>{i.incident_code}: {i.title}</option>
          ))}
        </select>
        <select value={format} onChange={(e) => setFormat(e.target.value as 'markdown' | 'pdf' | 'json')} className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white">
          <option value="markdown">Markdown (.md)</option>
          <option value="pdf">PDF (.pdf)</option>
          <option value="json">JSON (.json)</option>
        </select>
        <button onClick={generate} disabled={busy || !selectedIncident} className="flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50">
          <FileText className="h-3.5 w-3.5" /> {busy ? 'Refreshing...' : 'Generate / Refresh Report'}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="panel-card space-y-2">
          <h2 className="text-sm font-semibold text-white">Incident Reports</h2>
          {reports.length === 0 ? (
            <p className="text-xs text-slate-400">No reports generated yet.</p>
          ) : (
            reports.map((r) => (
              <div key={r.id} className="flex items-center justify-between gap-2 rounded border border-slate-800 bg-slate-950/60 p-2 text-xs">
                <button onClick={() => viewReport(r)} className="truncate text-left text-sky-300 hover:underline">
                  <div>{r.title} ({r.report_format})</div>
                  <div className="text-[10px] text-slate-400">v{r.version || 1} • {r.last_trigger_event || 'manual'}</div>
                </button>
                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    onClick={() => downloadReportFile(r.id, `${r.title}.${r.report_format === 'pdf' ? 'pdf' : r.report_format === 'json' ? 'json' : 'md'}`)}
                    className="rounded border border-slate-700 px-1.5 py-1 text-[10px] text-slate-300 hover:text-white"
                    title="Download"
                  >
                    <Download className="h-3 w-3" />
                  </button>
                  <button
                    onClick={() => downloadReportFile(`${r.id}?format=json`, `${r.title}.json`)}
                    className="rounded border border-slate-700 px-1.5 py-1 text-[10px] text-slate-300 hover:text-white"
                    title="Export JSON"
                  >
                    JSON
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="panel-card lg:col-span-2">
          <h2 className="mb-2 text-sm font-semibold text-white">Report Preview</h2>
          {preview ? (
            <pre className="max-h-[520px] overflow-y-auto whitespace-pre-wrap rounded bg-slate-950 p-4 font-mono text-xs text-slate-200">
              {preview}
            </pre>
          ) : (
            <p className="text-xs text-slate-400">Select or generate a report to inspect its contents.</p>
          )}
        </div>
      </div>
    </div>
  );
}
