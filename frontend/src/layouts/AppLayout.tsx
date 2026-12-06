import React, { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  Bell,
  BellOff,
  Bot,
  BrainCircuit,
  FileText,
  FlaskConical,
  LayoutDashboard,
  LogOut,
  Menu,
  Network,
  Server,
  Settings,
  ShieldCheck,
  Wrench,
  X,
} from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../contexts/AuthContext';
import { apiFetch } from '../services/api';

interface NotificationItem {
  id: string;
  kind: string;
  incident_id: string | null;
  incident_code: string | null;
  title: string;
  message: string;
  severity: string;
  status: string;
  affected_services: string[];
  requires_developer_password: boolean;
  created_at: string;
}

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
  const [mobileOpen, setMobileOpen] = useState(false);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [notifOpen, setNotifOpen] = useState(false);
  const [toasts, setToasts] = useState<NotificationItem[]>([]);
  const [pushEnabled, setPushEnabled] = useState<boolean>(() => localStorage.getItem('sentinel_push_enabled') !== 'false');
  const seenIdsRef = useRef<Set<string>>(new Set());
  const initializedRef = useRef(false);

  async function togglePushNotifications() {
    const next = !pushEnabled;
    if (next && typeof window !== 'undefined' && 'Notification' in window && Notification.permission === 'default') {
      try {
        await Notification.requestPermission();
      } catch {
        // ignore browser permission prompt error
      }
    }
    setPushEnabled(next);
    localStorage.setItem('sentinel_push_enabled', String(next));
  }

  useEffect(() => {
    let active = true;
    async function pollNotifications() {
      try {
        const res = await apiFetch<{ count: number; notifications: NotificationItem[] }>('/api/notifications');
        if (!active) return;
        const list = res.notifications || [];
        setNotifications(list);

        if (!initializedRef.current) {
          list.forEach((n) => seenIdsRef.current.add(n.id));
          initializedRef.current = true;
          return;
        }

        const fresh = list.filter((n) => !seenIdsRef.current.has(n.id));
        if (fresh.length > 0) {
          fresh.forEach((n) => seenIdsRef.current.add(n.id));
          setToasts((prev) => [...fresh, ...prev].slice(0, 4));

          if (
            pushEnabled &&
            typeof window !== 'undefined' &&
            'Notification' in window &&
            Notification.permission === 'granted'
          ) {
            fresh.slice(0, 2).forEach((n) => {
              try {
                new Notification(`Sentinel Alert: ${n.title}`, { body: n.message });
              } catch {
                // ignore notification API errors
              }
            });
          }
        }
      } catch {
        // ignore transient poll failures
      }
    }

    pollNotifications();
    const timer = setInterval(pollNotifications, 5000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [pushEnabled]);

  const sidebarContent = (
    <>
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-4">
        <div className="flex items-center gap-2.5">
          <ShieldCheck className="h-6 w-6 text-sky-400" />
          <div>
            <div className="text-sm font-semibold tracking-wide text-white">PROJECT SENTINEL</div>
            <div className="text-[11px] text-slate-400">AIOps Investigation & Recovery</div>
          </div>
        </div>
        <button
          onClick={() => setMobileOpen(false)}
          className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white md:hidden"
          aria-label="Close navigation"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto px-2.5 py-3">
        {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === '/'}
            onClick={() => setMobileOpen(false)}
            className={({ isActive }) =>
              `flex items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                isActive
                  ? 'border border-sky-500/30 bg-sky-500/15 text-sky-300'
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
            <div className="text-[11px] text-slate-400">
              {user?.email} ({user?.role})
            </div>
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
    </>
  );

  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100 md:flex-row">
      {/* Mobile Header */}
      <header className="flex items-center justify-between border-b border-slate-800 bg-slate-900/90 px-4 py-3 md:hidden">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-5 w-5 text-sky-400" />
          <span className="text-sm font-semibold text-white">PROJECT SENTINEL</span>
        </div>
        <button
          onClick={() => setMobileOpen(true)}
          className="rounded border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800"
          aria-label="Open navigation"
        >
          <Menu className="h-4 w-4" />
        </button>
      </header>

      {/* Mobile Drawer Overlay */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div className="fixed inset-0 bg-black/60" onClick={() => setMobileOpen(false)} />
          <aside className="relative z-50 flex w-64 flex-col border-r border-slate-800 bg-slate-900">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-slate-800 bg-slate-900/70 md:flex">
        {sidebarContent}
      </aside>

      <div className="flex flex-1 flex-col overflow-hidden">
        {/* Top Utility Bar with Live Notifications */}
        <header className="flex items-center justify-end gap-3 border-b border-slate-800 bg-slate-900/50 px-4 py-2.5 md:px-6">
          <button
            onClick={togglePushNotifications}
            className={`flex items-center gap-1.5 rounded border px-2.5 py-1 text-[11px] font-medium transition-colors ${
              pushEnabled
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                : 'border-slate-700 bg-slate-800 text-slate-400'
            }`}
            title="Toggle real-time error push notifications"
          >
            {pushEnabled ? <Bell className="h-3.5 w-3.5" /> : <BellOff className="h-3.5 w-3.5" />}
            Push Alerts: {pushEnabled ? 'ON' : 'OFF'}
          </button>

          <div className="relative">
            <button
              onClick={() => setNotifOpen(!notifOpen)}
              className="relative flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700"
              aria-label="Toggle notifications"
            >
              <Bell className="h-3.5 w-3.5 text-sky-400" />
              <span>Alerts</span>
              {notifications.length > 0 && (
                <span className="rounded-full bg-rose-600 px-1.5 py-0.2 text-[10px] font-bold text-white">
                  {notifications.length}
                </span>
              )}
            </button>

            {notifOpen && (
              <div className="absolute right-0 z-50 mt-2 w-80 rounded-lg border border-slate-700 bg-slate-900 p-3 shadow-2xl">
                <div className="mb-2 flex items-center justify-between border-b border-slate-800 pb-2">
                  <span className="text-xs font-semibold text-white">Active Error Notifications</span>
                  <button onClick={() => setNotifOpen(false)} className="text-slate-400 hover:text-white">
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
                {notifications.length === 0 ? (
                  <p className="py-3 text-center text-xs text-slate-400">No active errors or stopped containers.</p>
                ) : (
                  <div className="max-h-72 space-y-2 overflow-y-auto">
                    {notifications.map((n) => (
                      <div key={n.id} className="rounded border border-slate-800 bg-slate-950/80 p-2 text-xs">
                        <div className="flex items-center justify-between gap-1">
                          <span className="font-semibold text-white">{n.title}</span>
                          <StatusBadge label={n.severity} />
                        </div>
                        <p className="mt-1 text-[11px] text-slate-400">{n.message}</p>
                        {n.incident_id && (
                          <Link
                            to={`/incidents/${n.incident_id}`}
                            onClick={() => setNotifOpen(false)}
                            className="mt-1.5 inline-block text-[11px] text-sky-400 hover:underline"
                          >
                            Inspect & Recover →
                          </Link>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </header>

        <main className="flex-1 overflow-y-auto p-4 md:p-6">
          <div className="mx-auto max-w-7xl">
            <Outlet />
          </div>
        </main>
      </div>

      {/* Live Push Notification Toasts */}
      {toasts.length > 0 && (
        <div className="fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2">
          {toasts.map((t) => (
            <div key={t.id} className="rounded-lg border border-rose-500/50 bg-slate-900 p-3 shadow-2xl">
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-rose-300">
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                  <span>{t.title}</span>
                </div>
                <button
                  onClick={() => setToasts((prev) => prev.filter((x) => x.id !== t.id))}
                  className="text-slate-400 hover:text-white"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
              <p className="mt-1 text-[11px] text-slate-300">{t.message}</p>
              {t.incident_id && (
                <Link
                  to={`/incidents/${t.incident_id}`}
                  onClick={() => setToasts((prev) => prev.filter((x) => x.id !== t.id))}
                  className="mt-1.5 inline-block text-[11px] font-medium text-sky-400 hover:underline"
                >
                  Open Incident →
                </Link>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
