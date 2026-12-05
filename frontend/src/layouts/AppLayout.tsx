import React from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  Bot,
  BrainCircuit,
  FileText,
  FlaskConical,
  LayoutDashboard,
  LogOut,
  Network,
  Server,
  Settings,
  ShieldCheck,
  Wrench,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';

const NAV_ITEMS = [
  { to: '/', label: 'Overview Dashboard', icon: LayoutDashboard },
  { to: '/services', label: 'Services', icon: Server },
  { to: '/monitoring', label: 'Monitoring', icon: Activity },
  { to: '/incidents', label: 'Incidents', icon: AlertTriangle },
  { to: '/investigation', label: 'AI Investigation', icon: BrainCircuit },
  { to: '/dependencies', label: 'Dependency Map', icon: Network },
  { to: '/recovery', label: 'Recovery Center', icon: Wrench },
  { to: '/fault-lab', label: 'Fault Injection Lab', icon: FlaskConical },
  { to: '/copilot', label: 'Sentinel Copilot', icon: Bot },
  { to: '/reports', label: 'Reports', icon: FileText },
  { to: '/settings', label: 'Settings', icon: Settings },
];

export function AppLayout() {
  const { user, logout } = useAuth();

  return (
    <div className="flex min-h-screen bg-slate-950 text-slate-100">
      <aside className="flex w-64 shrink-0 flex-col border-r border-slate-800 bg-slate-900/70">
        <div className="flex items-center gap-2.5 border-b border-slate-800 px-4 py-4">
          <ShieldCheck className="h-6 w-6 text-sky-400" />
          <div>
            <div className="text-sm font-semibold tracking-wide text-white">PROJECT SENTINEL</div>
            <div className="text-[11px] text-slate-400">AIOps Investigation & Recovery</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto px-2.5 py-3">
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              className={({ isActive }) =>
                `flex items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                  isActive
                    ? 'bg-sky-500/15 text-sky-300 border border-sky-500/30'
                    : 'text-slate-300 hover:bg-slate-800/70 hover:text-white'
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-slate-800 p-3">
          <div className="mb-2 flex items-center justify-between text-xs">
            <div className="truncate">
              <div className="font-medium text-slate-200">{user?.full_name}</div>
              <div className="text-[11px] text-slate-400">{user?.email} ({user?.role})</div>
            </div>
          </div>
          <button
            onClick={logout}
            className="flex w-full items-center justify-center gap-1.5 rounded border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800 hover:text-white"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign out
          </button>
        </div>
      </aside>

      <main className="flex-1 overflow-y-auto p-6">
        <div className="mx-auto max-w-7xl">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
