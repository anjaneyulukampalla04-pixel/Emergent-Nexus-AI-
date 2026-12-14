import { useEffect, useState } from 'react';
import { NavLink } from 'react-router-dom';
import {
  Sparkles,
  LayoutDashboard,
  Terminal,
  Network,
  FolderArchive,
  Brain,
  Activity,
  Store,
  Building2,
  Layers,
  Bell,
  CheckCheck,
  Globe,
} from 'lucide-react';
import { useEnterprise } from '../context/EnterpriseContext';
import { t, type Locale } from '../i18n';
import {
  getNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from '../services/api';
import type { NotificationItem } from '../types/enterprise';

export function Navbar() {
  const { workspaceId, workspaces, setWorkspaceId, locale, setLocale, user } = useEnterprise();
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [notifOpen, setNotifOpen] = useState(false);

  const loadNotifs = async () => {
    try {
      const items = await getNotifications(false);
      setNotifications(items);
    } catch { /* ignore */ }
  };

  useEffect(() => {
    loadNotifs();
    const timer = setInterval(loadNotifs, 10000);
    return () => clearInterval(timer);
  }, [workspaceId]);

  const unreadCount = notifications.filter((n) => !n.is_read).length;

  const handleMarkAll = async () => {
    try {
      await markAllNotificationsRead();
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
    } catch { /* ignore */ }
  };

  const handleMarkOne = async (id: string) => {
    try {
      await markNotificationRead(id);
      setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, is_read: true } : n)));
    } catch { /* ignore */ }
  };

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors whitespace-nowrap ${
      isActive
        ? 'bg-violet-600/25 text-violet-300 border border-violet-500/40 shadow-sm'
        : 'text-gray-400 hover:text-gray-100 hover:bg-gray-800/60'
    }`;

  return (
    <header className="sticky top-0 z-50 border-b border-gray-800/80 bg-gray-950/90 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-3 px-4 sm:px-6">
        <div className="flex items-center gap-2.5 shrink-0">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 to-indigo-600 shadow-lg shadow-violet-500/20">
            <Sparkles className="h-4 w-4 text-white" />
          </div>
          <span className="text-base font-semibold tracking-tight text-white hidden xl:inline">
            Aether Intelligence
          </span>
          <span className="rounded-full border border-violet-500/30 bg-violet-500/10 px-2 py-0.5 text-[11px] font-medium text-violet-300">
            Phase 4
          </span>
        </div>

        <nav className="flex items-center gap-1 overflow-x-auto">
          <NavLink to="/" end className={linkClass}>
            <LayoutDashboard className="h-3.5 w-3.5" />
            <span>{t(locale, 'dashboard')}</span>
          </NavLink>
          <NavLink to="/orchestration" className={linkClass}>
            <Network className="h-3.5 w-3.5" />
            <span>{t(locale, 'orchestration')}</span>
          </NavLink>
          <NavLink to="/deliverables" className={linkClass}>
            <FolderArchive className="h-3.5 w-3.5" />
            <span>{t(locale, 'deliverables')}</span>
          </NavLink>
          <NavLink to="/knowledge" className={linkClass}>
            <Brain className="h-3.5 w-3.5" />
            <span>{t(locale, 'knowledge')}</span>
          </NavLink>
          <NavLink to="/agentops" className={linkClass}>
            <Activity className="h-3.5 w-3.5" />
            <span>{t(locale, 'agentops')}</span>
          </NavLink>
          <NavLink to="/marketplace" className={linkClass}>
            <Store className="h-3.5 w-3.5" />
            <span>{t(locale, 'marketplace')}</span>
          </NavLink>
          <NavLink to="/domains" className={linkClass}>
            <Layers className="h-3.5 w-3.5" />
            <span>{t(locale, 'domains')}</span>
          </NavLink>
          <NavLink to="/enterprise" className={linkClass}>
            <Building2 className="h-3.5 w-3.5" />
            <span>{t(locale, 'enterprise')}</span>
          </NavLink>
          <NavLink to="/workspace" className={linkClass}>
            <Terminal className="h-3.5 w-3.5" />
            <span>{t(locale, 'singleTask')}</span>
          </NavLink>
        </nav>

        {/* Right Enterprise Controls: Workspace Switcher, Locale, Notifications */}
        <div className="relative flex items-center gap-2 shrink-0">
          <select
            aria-label="Active Workspace"
            value={workspaceId}
            onChange={(e) => setWorkspaceId(e.target.value)}
            className="hidden md:block rounded-lg border border-gray-800 bg-gray-900 px-2 py-1 text-[11px] text-gray-300 focus:outline-none"
          >
            {workspaces.length === 0 && <option value="default">Default Workspace</option>}
            {workspaces.map((ws) => (
              <option key={ws.id} value={ws.id}>
                {ws.name}
              </option>
            ))}
          </select>

          <div className="hidden lg:flex items-center gap-1 rounded-lg border border-gray-800 bg-gray-900 px-1.5 py-1 text-[11px] text-gray-300">
            <Globe className="h-3 w-3 text-gray-500" />
            <select
              aria-label="Language"
              value={locale}
              onChange={(e) => setLocale(e.target.value as Locale)}
              className="bg-transparent text-gray-300 focus:outline-none"
            >
              <option value="en">EN</option>
              <option value="es">ES</option>
              <option value="fr">FR</option>
            </select>
          </div>

          <button
            onClick={() => setNotifOpen((o) => !o)}
            className="relative rounded-lg border border-gray-800 bg-gray-900 p-1.5 text-gray-300 hover:bg-gray-800"
            title={t(locale, 'notifications')}
          >
            <Bell className="h-4 w-4" />
            {unreadCount > 0 && (
              <span className="absolute -right-1 -top-1 flex h-4 w-4 items-center justify-center rounded-full bg-rose-500 text-[10px] font-bold text-white">
                {unreadCount}
              </span>
            )}
          </button>

          {user && (
            <NavLink
              to="/enterprise"
              className="hidden sm:inline-flex items-center rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-300"
            >
              {user.role}
            </NavLink>
          )}

          {/* Notifications Drawer */}
          {notifOpen && (
            <div className="absolute right-0 top-11 z-50 w-80 rounded-2xl border border-gray-800 bg-gray-900 p-4 shadow-2xl">
              <div className="mb-3 flex items-center justify-between">
                <span className="text-xs font-semibold text-white">{t(locale, 'notifications')}</span>
                <button
                  onClick={handleMarkAll}
                  className="inline-flex items-center gap-1 text-[11px] text-violet-400 hover:text-violet-300"
                >
                  <CheckCheck className="h-3.5 w-3.5" /> Mark all read
                </button>
              </div>
              <div className="max-h-64 space-y-2 overflow-y-auto">
                {notifications.length === 0 ? (
                  <p className="py-6 text-center text-xs text-gray-500">No alerts yet.</p>
                ) : (
                  notifications.map((n) => (
                    <button
                      key={n.id}
                      onClick={() => handleMarkOne(n.id)}
                      className={`w-full rounded-xl border p-2.5 text-left text-xs transition-colors ${
                        n.is_read
                          ? 'border-gray-800/60 bg-gray-950/40 text-gray-500'
                          : 'border-violet-500/30 bg-violet-500/10 text-gray-200'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-semibold">{n.title}</span>
                        <span className="text-[10px] uppercase text-gray-500">{n.severity}</span>
                      </div>
                      <p className="mt-1 text-[11px] opacity-80">{n.message}</p>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
