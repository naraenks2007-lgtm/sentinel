import React from 'react';

const TONE_MAP: Record<string, string> = {
  healthy: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  resolved: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  successful: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  verified: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  completed: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  executed: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  success: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  approved: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  investigating: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  collecting_evidence: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  analyzing: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  verifying: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  running: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  pending: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  degraded: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  awaiting_approval: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  pending_approval: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  partially_successful: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  insufficient_evidence: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  simulated: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
  critical: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  high: 'bg-orange-500/15 text-orange-300 border-orange-500/30',
  down: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  failed: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  timed_out: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  failed_recovery: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  investigation_failed: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  monitoring_unavailable: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  rejected: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  unavailable: 'bg-slate-700/40 text-slate-300 border-slate-600/40',
  unknown: 'bg-slate-700/40 text-slate-300 border-slate-600/40',
  real: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
};

export function StatusBadge({ label }: { label: string }) {
  const key = (label || 'unknown').toLowerCase();
  const cls = TONE_MAP[key] || 'bg-slate-800 text-slate-300 border-slate-700';
  return (
    <span className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${cls}`}>
      {label}
    </span>
  );
}
