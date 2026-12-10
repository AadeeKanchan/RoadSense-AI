import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, Check, CheckCheck } from 'lucide-react';
import { apiRequest, ApiError } from '../services/api';
import {
  AlertBanner,
  Button,
  Card,
  EmptyState,
  LoadingState,
} from '../components/ui/Primitives';
import type { NotificationItem, NotificationsResponse } from '../types';

export function NotificationsPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [category, setCategory] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadNotifications = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ limit: '60' });
      if (unreadOnly) qs.set('unread_only', '1');
      if (category) qs.set('category', category);
      const res = await apiRequest<NotificationsResponse>(`/notifications?${qs.toString()}`);
      setItems(res.notifications);
      setUnreadCount(res.unread_count);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load notifications.');
    } finally {
      setLoading(false);
    }
  }, [unreadOnly, category]);

  useEffect(() => {
    void loadNotifications();
  }, [loadNotifications]);

  const handleMarkRead = async (n: NotificationItem, shouldNavigate = false) => {
    if (!n.is_read) {
      try {
        const res = await apiRequest<{ notification: NotificationItem; unread_count: number }>(
          `/notifications/${n.id}/read`,
          { method: 'POST' }
        );
        setItems((prev) =>
          prev
            .map((item) => (item.id === n.id ? res.notification : item))
            .filter((item) => (!unreadOnly ? true : !item.is_read))
        );
        setUnreadCount(res.unread_count);
      } catch {
        // navigate cleanly if requested
      }
    }
    if (shouldNavigate && n.link_path) {
      navigate(n.link_path);
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await apiRequest('/notifications/read-all', { method: 'POST' });
      setItems((prev) =>
        unreadOnly ? [] : prev.map((n) => ({ ...n, is_read: true }))
      );
      setUnreadCount(0);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to mark all notifications read.');
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
            Notifications
          </h1>
          <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
            Role-specific updates for reports, repair assignments, deadlines, and verifications.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setUnreadOnly((v) => !v)}
            className={`rounded-xl border px-3 py-1.5 text-xs font-medium cursor-pointer transition-colors ${
              unreadOnly
                ? 'border-[var(--text-primary)] bg-[var(--bg-elevated)] text-[var(--text-primary)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]'
            }`}
          >
            Unread ({unreadCount})
          </button>

          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-1.5 text-xs outline-none"
          >
            <option value="">All Categories</option>
            <option value="report">Reports</option>
            <option value="inspection">Inspection</option>
            <option value="assignment">Assignments</option>
            <option value="deadline">Deadlines</option>
            <option value="verification">Verification</option>
            <option value="system">System</option>
          </select>

          {unreadCount > 0 && (
            <Button variant="secondary" size="sm" onClick={() => void handleMarkAllRead()}>
              <CheckCheck className="h-3.5 w-3.5" />
              Mark all read
            </Button>
          )}
        </div>
      </div>

      {error && <AlertBanner type="error" message={error} onDismiss={() => setError(null)} />}

      {loading ? (
        <LoadingState label="Loading notifications..." />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Bell}
          title={unreadOnly ? 'No unread notifications' : 'No notifications yet'}
          description="Updates relevant to your role, reports, or assigned tasks will appear here."
        />
      ) : (
        <Card className="divide-y divide-[var(--border-subtle)]">
          {items.map((n) => (
            <div
              key={n.id}
              className={`flex flex-col gap-2 p-4 sm:flex-row sm:items-start sm:justify-between transition-colors ${
                n.is_read ? '' : 'bg-[var(--bg-secondary)]/60'
              }`}
            >
              <button
                type="button"
                onClick={() => void handleMarkRead(n, true)}
                className="flex-1 text-left cursor-pointer min-w-0"
              >
                <div className="flex flex-wrap items-center gap-2">
                  {!n.is_read && (
                    <span className="h-2 w-2 shrink-0 rounded-full bg-red-500" />
                  )}
                  <span className="text-xs font-semibold text-[var(--text-primary)]">
                    {n.title}
                  </span>
                  <span className="rounded border border-[var(--border-subtle)] px-1.5 py-0.2 text-[10px] capitalize text-[var(--text-muted)]">
                    {n.category}
                  </span>
                </div>
                <p className="mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
                  {n.message}
                </p>
                {n.created_at && (
                  <div className="mt-1 text-[11px] text-[var(--text-muted)]">
                    {new Date(n.created_at).toLocaleString()}
                  </div>
                )}
              </button>

              {!n.is_read && (
                <button
                  type="button"
                  onClick={() => void handleMarkRead(n, false)}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1 text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                >
                  <Check className="h-3 w-3" />
                  Mark read
                </button>
              )}
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}
