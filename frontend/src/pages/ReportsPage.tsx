import React, { useEffect, useState } from 'react';
import { Download, FileText } from 'lucide-react';
import { apiFetch, downloadReportFile } from '../services/api';
import type { IncidentItem } from '../types/sentinel';

interface ReportSummary {
  id: string;
  incident_id: string;
  title: string;
  report_format: string;
  created_at: string;
}

export function ReportsPage() {
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [selectedIncident, setSelectedIncident] = useState('');
  const [format, setFormat] = useState<'markdown' | 'pdf'>('markdown');
  const [preview, setPreview] = useState<string>('');
  const [busy, setBusy] = useState(false);

  async function load() {
    const [incs, reps] = await Promise.all([
      apiFetch<IncidentItem[]>('/api/incidents'),
      apiFetch<ReportSummary[]>('/api/reports'),
    ]);
    setIncidents(incs);
    setReports(reps);
    if (incs.length > 0 && !selectedIncident) setSelectedIncident(incs[0].id);
  }

  useEffect(() => {
    load();
  }, []);

  async function generate() {
    if (!selectedIncident) return;
    setBusy(true);
    try {
      const rep = await apiFetch<{ markdown_content: string }>('/api/reports/generate', {
        method: 'POST',
        body: JSON.stringify({ incident_id: selectedIncident, report_format: format }),
      });
      setPreview(rep.markdown_content);
      await load();
    } finally {
      setBusy(false);
    }
  }

  async function viewReport(id: string) {
    const rep = await apiFetch<{ markdown_content: string }>(`/api/reports/${id}`);
    setPreview(rep.markdown_content);
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-white">Incident Reports</h1>
        <p className="text-xs text-slate-400">Generate, preview, and download evidence-grounded Markdown and PDF incident reports</p>
      </div>

      <div className="panel-card flex flex-wrap items-center gap-3">
        <select value={selectedIncident} onChange={(e) => setSelectedIncident(e.target.value)} className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white">
          {incidents.map((i) => (
            <option key={i.id} value={i.id}>{i.incident_code}: {i.title}</option>
          ))}
        </select>
        <select value={format} onChange={(e) => setFormat(e.target.value as 'markdown' | 'pdf')} className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white">
          <option value="markdown">Markdown (.md)</option>
          <option value="pdf">PDF (.pdf)</option>
        </select>
        <button onClick={generate} disabled={busy || !selectedIncident} className="flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50">
          <FileText className="h-3.5 w-3.5" /> {busy ? 'Generating...' : 'Generate Report'}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="panel-card space-y-2">
          <h2 className="text-sm font-semibold text-white">Generated Reports</h2>
          {reports.length === 0 ? (
            <p className="text-xs text-slate-400">No reports generated yet.</p>
          ) : (
            reports.map((r) => (
              <div key={r.id} className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/60 p-2 text-xs">
                <button onClick={() => viewReport(r.id)} className="truncate text-left text-sky-300 hover:underline">
                  {r.title} ({r.report_format})
                </button>
                <button
                  onClick={() => downloadReportFile(r.id, `${r.title}.${r.report_format === 'pdf' ? 'pdf' : 'md'}`)}
                  className="ml-2 text-slate-300 hover:text-white"
                  title="Download"
                >
                  <Download className="h-3.5 w-3.5" />
                </button>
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
            <p className="text-xs text-slate-400">Select or generate a report to inspect its full 20-section contents.</p>
          )}
        </div>
      </div>
    </div>
  );
}
