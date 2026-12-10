import React, { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  Bell,
  ChevronRight,
  FileText,
  Layers,
  LayoutDashboard,
  LogOut,
  MapPin,
  Menu,
  Monitor,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  ScanSearch,
  Settings,
  ShieldCheck,
  Search,
  Sun,
  Users,
  Wrench,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useTheme, type ThemeMode } from '../context/ThemeContext';
import { apiRequest } from '../services/api';
import type { NotificationItem, NotificationsResponse } from '../types';

const ROUTE_TITLES: Record<string, string> = {
  '/': 'Overview',
  '/detection': 'AI Detection',
  '/map': 'Road Map',
  '/damages': 'Damage Records',
  '/repairs': 'Repair Verification',
  '/analytics': 'Road Analytics',
  '/reports': 'Reports',
  '/notifications': 'Notifications',
  '/users': 'User Management',
  '/settings': 'Settings',
};

export function AppLayout() {
  const { user, logout } = useAuth();
  const { mode, setMode } = useTheme();
  const location = useLocation();
  const navigate = useNavigate();

  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);

  useEffect(() => {
    setMobileOpen(false);
    setNotifOpen(false);
  }, [location.pathname]);

  const fetchNotifications = () => {
    apiRequest<NotificationsResponse>('/notifications?limit=10')
      .then((res) => {
        setNotifications(res.notifications);
        setUnreadCount(res.unread_count);
      })
      .catch(() => {});
  };

  useEffect(() => {
    fetchNotifications();
  }, [location.pathname]);

  const navItems = [
    { to: '/', label: 'Overview', icon: LayoutDashboard, roles: ['ADMIN', 'INSPECTOR', 'MAINTENANCE', 'PUBLIC'] },
    { to: '/detection', label: 'AI Detection', icon: ScanSearch, roles: ['ADMIN', 'INSPECTOR', 'PUBLIC'] },
    { to: '/map', label: 'Road Map', icon: MapPin, roles: ['ADMIN', 'INSPECTOR', 'MAINTENANCE', 'PUBLIC'] },
    { to: '/damages', label: 'Damage Records', icon: Layers, roles: ['ADMIN', 'INSPECTOR', 'MAINTENANCE', 'PUBLIC'] },
    { to: '/repairs', label: 'Repair Verification', icon: Wrench, roles: ['ADMIN', 'INSPECTOR', 'MAINTENANCE'] },
    { to: '/analytics', label: 'Road Analytics', icon: Activity, roles: ['ADMIN', 'INSPECTOR', 'MAINTENANCE'] },
    { to: '/reports', label: 'Reports', icon: FileText, roles: ['ADMIN', 'INSPECTOR', 'MAINTENANCE'] },
    { to: '/notifications', label: 'Notifications', icon: Bell, roles: ['ADMIN', 'INSPECTOR', 'MAINTENANCE', 'PUBLIC'] },
    { to: '/users', label: 'User Management', icon: Users, roles: ['ADMIN'] },
    { to: '/settings', label: 'Settings', icon: Settings, roles: ['ADMIN', 'INSPECTOR', 'MAINTENANCE', 'PUBLIC'] },
  ].filter((item) => !user || item.roles.includes(user.role));

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = searchQuery.trim();
    navigate(q ? `/damages?search=${encodeURIComponent(q)}` : '/damages');
  };

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  const handleNotifClick = async (n: NotificationItem) => {
    if (!n.is_read) {
      try {
        const res = await apiRequest<{ notification: NotificationItem; unread_count: number }>(
          `/notifications/${n.id}/read`,
          { method: 'POST' }
        );
        setNotifications((prev) => prev.map((x) => (x.id === n.id ? res.notification : x)));
        setUnreadCount(res.unread_count);
      } catch {
        // continue navigation
      }
    }
    setNotifOpen(false);
    if (n.link_path) {
      navigate(n.link_path);
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await apiRequest('/notifications/read-all', { method: 'POST' });
      setNotifications((prev) => prev.map((x) => ({ ...x, is_read: true })));
      setUnreadCount(0);
    } catch {
      // ignore transient error
    }
  };

  const currentPageLabel = location.pathname.startsWith('/damages/')
    ? 'Damage Identity Detail'
    : ROUTE_TITLES[location.pathname] || 'Workspace';

  const cycleTheme = () => {
    const order: ThemeMode[] = ['dark', 'light', 'system'];
    const idx = order.indexOf(mode);
    setMode(order[(idx + 1) % order.length]);
  };

  const ThemeIcon = mode === 'dark' ? Moon : mode === 'light' ? Sun : Monitor;

  const SidebarContent = (
    <div className="flex h-full flex-col justify-between bg-[var(--bg-secondary)] border-r border-[var(--border-subtle)]">
      <div>
        <div className="flex h-14 items-center justify-between border-b border-[var(--border-subtle)] px-3.5">
          <Link to="/" className="flex items-center gap-2.5 overflow-hidden">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-primary)]">
              <ShieldCheck className="h-4 w-4" strokeWidth={1.75} />
            </div>
            {!collapsed && (
              <span className="truncate text-sm font-semibold tracking-tight text-[var(--text-primary)]">
                RoadSense AI
              </span>
            )}
          </Link>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="hidden lg:inline-flex h-7 w-7 items-center justify-center rounded-lg text-[var(--text-muted)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)] cursor-pointer"
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? (
              <PanelLeftOpen className="h-4 w-4" strokeWidth={1.6} />
            ) : (
              <PanelLeftClose className="h-4 w-4" strokeWidth={1.6} />
            )}
          </button>
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="lg:hidden h-7 w-7 inline-flex items-center justify-center rounded-lg text-[var(--text-muted)]"
          >
            <X className="h-4 w-4" strokeWidth={1.6} />
          </button>
        </div>

        <nav className="space-y-1 p-2.5">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  `flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium transition-colors duration-150 ${
                    isActive
                      ? 'bg-[var(--bg-card)] text-[var(--text-primary)] border border-[var(--border-subtle)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)] border border-transparent'
                  }`
                }
                title={collapsed ? item.label : undefined}
              >
                <Icon className="h-4 w-4 shrink-0" strokeWidth={1.65} />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </NavLink>
            );
          })}
        </nav>
      </div>

      <div className="border-t border-[var(--border-subtle)] p-2.5">
        {!collapsed && user && (
          <div className="mb-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2">
            <div className="truncate text-xs font-medium text-[var(--text-primary)]">
              {user.name}
            </div>
            <div className="mt-0.5 flex items-center justify-between text-[11px] text-[var(--text-muted)]">
              <span className="truncate">{user.email}</span>
              <span className="ml-1 rounded border border-[var(--border-subtle)] px-1.5 py-0.2 text-[10px] font-medium text-[var(--text-secondary)]">
                {user.role}
              </span>
            </div>
          </div>
        )}
        <button
          type="button"
          onClick={handleLogout}
          className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)] transition-colors duration-150 cursor-pointer"
        >
          <LogOut className="h-4 w-4 shrink-0" strokeWidth={1.65} />
          {!collapsed && <span>Sign out</span>}
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[var(--bg-primary)] text-[var(--text-primary)]">
      {/* Desktop Sidebar */}
      <aside
        className={`hidden lg:block shrink-0 transition-all duration-200 ${
          collapsed ? 'w-16' : 'w-60'
        }`}
      >
        <div className="sticky top-0 h-screen">{SidebarContent}</div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/50"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 w-64 h-full">{SidebarContent}</aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-[var(--border-subtle)] bg-[var(--bg-primary)]/90 px-4 backdrop-blur-sm lg:px-6">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]"
            >
              <Menu className="h-4 w-4" strokeWidth={1.75} />
            </button>
            <nav className="flex items-center gap-1.5 text-xs text-[var(--text-muted)] truncate">
              <Link to="/" className="hover:text-[var(--text-primary)]">
                RoadSense
              </Link>
              <ChevronRight className="h-3.5 w-3.5 shrink-0" />
              <span className="font-medium text-[var(--text-primary)] truncate">
                {currentPageLabel}
              </span>
            </nav>
          </div>

          <div className="flex items-center gap-2">
            <form onSubmit={handleSearchSubmit} className="hidden sm:flex items-center relative">
              <Search
                className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-[var(--text-muted)]"
                strokeWidth={1.75}
              />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search ID or road..."
                className="w-48 md:w-64 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] pl-8 pr-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--text-secondary)]"
              />
            </form>

            {/* Notifications */}
            <div className="relative">
              <button
                type="button"
                onClick={() => {
                  const next = !notifOpen;
                  setNotifOpen(next);
                  if (next) fetchNotifications();
                }}
                className="relative inline-flex h-8 w-8 items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                title="Notifications"
              >
                <Bell className="h-4 w-4" strokeWidth={1.65} />
                {unreadCount > 0 && (
                  <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold text-white tabular-nums">
                    {unreadCount}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div className="absolute right-0 mt-2 w-80 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-3 shadow-lg z-40">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-[var(--text-primary)]">
                      Notifications
                    </span>
                    <div className="flex items-center gap-2 text-[11px]">
                      {unreadCount > 0 && (
                        <button
                          type="button"
                          onClick={() => void handleMarkAllRead()}
                          className="text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                        >
                          Mark all read
                        </button>
                      )}
                      <Link
                        to="/notifications"
                        onClick={() => setNotifOpen(false)}
                        className="text-[var(--text-primary)] underline"
                      >
                        View all
                      </Link>
                    </div>
                  </div>
                  {notifications.length === 0 ? (
                    <p className="text-xs text-[var(--text-muted)] py-3 text-center">
                      No notifications right now.
                    </p>
                  ) : (
                    <div className="space-y-1.5 max-h-72 overflow-y-auto text-xs">
                      {notifications.slice(0, 6).map((n) => (
                        <button
                          key={n.id}
                          type="button"
                          onClick={() => void handleNotifClick(n)}
                          className={`w-full rounded-lg border px-2.5 py-2 text-left transition-colors cursor-pointer ${
                            n.is_read
                              ? 'border-[var(--border-subtle)] bg-[var(--bg-secondary)]/40 text-[var(--text-secondary)]'
                              : 'border-[var(--border-subtle)] bg-[var(--bg-secondary)] text-[var(--text-primary)]'
                          }`}
                        >
                          <div className="flex items-center gap-1.5">
                            {!n.is_read && (
                              <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-red-500" />
                            )}
                            <span className="font-medium truncate">{n.title}</span>
                          </div>
                          <div className="mt-0.5 line-clamp-2 text-[11px] text-[var(--text-muted)]">
                            {n.message}
                          </div>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Theme Selector */}
            <button
              type="button"
              onClick={cycleTheme}
              className="inline-flex h-8 items-center gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
              title={`Theme: ${mode} (click to cycle)`}
            >
              <ThemeIcon className="h-3.5 w-3.5" strokeWidth={1.75} />
              <span className="hidden md:inline capitalize">{mode}</span>
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 p-4 lg:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
