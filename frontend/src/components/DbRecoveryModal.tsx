import React, { useState } from 'react';
import { Database, ShieldAlert, X } from 'lucide-react';

interface DbRecoveryModalProps {
  open: boolean;
  title?: string;
  description?: string;
  busy?: boolean;
  error?: string | null;
  onCancel: () => void;
  onConfirm: (password: string) => Promise<void> | void;
}

export function DbRecoveryModal({
  open,
  title = 'Developer Consent Required — Database Recovery',
  description = 'Resolving a PostgreSQL database outage affects stateful database connections/containers. Confirm developer consent and enter the database recovery password to proceed.',
  busy = false,
  error = null,
  onCancel,
  onConfirm,
}: DbRecoveryModalProps) {
  const [acknowledged, setAcknowledged] = useState(false);
  const [password, setPassword] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  if (!open) return null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!acknowledged) {
      setLocalError('Please confirm developer consent before resolving the database.');
      return;
    }
    if (!password.trim()) {
      setLocalError('Please enter the developer password.');
      return;
    }
    setLocalError(null);
    await onConfirm(password);
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
      <div className="w-full max-w-md rounded-lg border border-amber-500/40 bg-slate-900 p-5 shadow-2xl">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2 text-amber-300">
            <Database className="h-5 w-5 shrink-0" />
            <h3 className="text-sm font-semibold text-white">{title}</h3>
          </div>
          <button onClick={onCancel} className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mt-2 text-xs text-slate-300">{description}</p>

        <form onSubmit={handleSubmit} className="mt-4 space-y-3">
          <label className="flex items-start gap-2 rounded border border-slate-800 bg-slate-950/70 p-2.5 text-xs text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(e) => setAcknowledged(e.target.checked)}
              className="mt-0.5 rounded border-slate-600 bg-slate-900"
            />
            <span>
              <strong className="text-amber-300">Developer Concern:</strong> I understand this action restarts/recycles the PostgreSQL database and confirm I want to resolve it.
            </span>
          </label>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Developer Password</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter developer password (e.g. 1234)"
              autoFocus
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white focus:border-amber-500 focus:outline-none"
            />
          </div>

          {(localError || error) && (
            <div className="flex items-center gap-1.5 rounded border border-rose-500/40 bg-rose-500/10 px-2.5 py-2 text-xs text-rose-300">
              <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
              <span>{localError || error}</span>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onCancel}
              className="rounded border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {busy ? 'Resolving DB...' : 'Confirm & Resolve DB'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
