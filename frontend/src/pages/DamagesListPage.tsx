import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ArrowUpRight, Layers, RefreshCw, Search, Trash2 } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiRequest, ApiError } from '../services/api';
import { ConfirmModal } from '../components/ui/ConfirmModal';
import {
  AlertBanner,
  Button,
  Card,
  EmptyState,
  LoadingState,
  SeverityBadge,
  StatusBadge,
} from '../components/ui/Primitives';
import type { DamageRecord } from '../types';

export function DamagesListPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === 'ADMIN';

  const [searchParams, setSearchParams] = useSearchParams();
  const [search, setSearch] = useState(searchParams.get('search') || '');
  const [severity, setSeverity] = useState('');
  const [status, setStatus] = useState('');
  const [sortBy, setSortBy] = useState<'last_observed' | 'risk'>('risk');
  const [recurringOnly, setRecurringOnly] = useState(false);

  const [damages, setDamages] = useState<DamageRecord[]>([]);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [bulkDeleting, setBulkDeleting] = useState(false);
  const [confirmBulkOpen, setConfirmBulkOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  useEffect(() => {
    setSearch(searchParams.get('search') || '');
  }, [searchParams]);

  const loadDamages = async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (search.trim()) params.set('search', search.trim());
      if (severity) params.set('severity', severity);
      if (status) params.set('status', status);
      if (recurringOnly) params.set('recurring_only', 'true');
      params.set('sort_by', sortBy);

      const res = await apiRequest<{ damages: DamageRecord[] }>(`/damages?${params.toString()}`);
      setDamages(res.damages);
      const visibleSet = new Set(res.damages.map((d) => d.id));
      setSelectedIds((prev) => prev.filter((id) => visibleSet.has(id)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load damage records.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadDamages();
  }, [severity, status, sortBy, recurringOnly, searchParams]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    if (search.trim()) {
      setSearchParams({ search: search.trim() });
    } else {
      setSearchParams({});
    }
  };

  const allVisibleSelected =
    damages.length > 0 && damages.every((d) => selectedIds.includes(d.id));

  const toggleSelectAll = () => {
    if (allVisibleSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(damages.map((d) => d.id));
    }
  };

  const toggleRow = (id: number) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const handleBulkDelete = async () => {
    if (selectedIds.length === 0) return;
    setConfirmBulkOpen(false);
    setBulkDeleting(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const res = await apiRequest<{ deleted_count: number; message: string }>(
        '/damages/bulk-delete',
        {
          method: 'POST',
          body: JSON.stringify({ damage_ids: selectedIds }),
        }
      );
      setSuccessMsg(res.message);
      setSelectedIds([]);
      await loadDamages();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to delete selected records.');
    } finally {
      setBulkDeleting(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
            Permanent Damage Records
          </h1>
          <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
            Every tracked road defect maintains a persistent RS-ID across inspections, repairs, and recurrences.
          </p>
        </div>
        <Link to="/detection">
          <Button size="sm">Log New Inspection</Button>
        </Link>
      </div>

      {error && <AlertBanner type="error" message={error} onDismiss={() => setError(null)} />}
      {successMsg && (
        <AlertBanner type="success" message={successMsg} onDismiss={() => setSuccessMsg(null)} />
      )}

      <Card className="p-3.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <form onSubmit={handleSearch} className="relative flex-1 min-w-[200px]">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-[var(--text-muted)]" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search RS-ID, road name, zone, or defect type..."
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] pl-8 pr-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
            />
          </form>

          <select
            value={severity}
            onChange={(e) => setSeverity(e.target.value)}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
          >
            <option value="">All Severities</option>
            <option value="Critical">Critical</option>
            <option value="High">High</option>
            <option value="Moderate">Moderate</option>
            <option value="Low">Low</option>
          </select>

          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
          >
            <option value="">All Statuses</option>
            <option value="Reported">Reported</option>
            <option value="Verified">Verified</option>
            <option value="Repair Initiated">Repair Initiated</option>
            <option value="Repaired">Repaired</option>
            <option value="Monitoring">Monitoring</option>
            <option value="Recurring">Recurring</option>
          </select>

          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as 'last_observed' | 'risk')}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
          >
            <option value="risk">Sort: Risk Priority</option>
            <option value="last_observed">Sort: Recently Observed</option>
          </select>

          <button
            type="button"
            onClick={() => setRecurringOnly((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium cursor-pointer transition-colors ${
              recurringOnly
                ? 'border-red-500/40 bg-red-500/10 text-red-500'
                : 'border-[var(--border-subtle)] bg-[var(--bg-secondary)] text-[var(--text-secondary)]'
            }`}
          >
            <RefreshCw className="h-3 w-3" />
            Recurring Only
          </button>
        </div>
      </Card>

      {loading ? (
        <LoadingState label="Loading permanent damage inventory..." />
      ) : damages.length === 0 ? (
        <EmptyState
          icon={Layers}
          title="No damage records found"
          description="Try clearing search filters or submit an inspection from the AI Detection module."
          action={
            <Link to="/detection">
              <Button size="sm">Open AI Detection</Button>
            </Link>
          }
        />
      ) : (
        <div className="space-y-2.5">
          {isAdmin && selectedIds.length > 0 && (
            <Card className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 border-red-500/30 bg-red-500/5">
              <span className="text-xs font-medium text-[var(--text-primary)] tabular-nums">
                {selectedIds.length} record{selectedIds.length === 1 ? '' : 's'} selected
              </span>
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setSelectedIds([])}
                  disabled={bulkDeleting}
                >
                  Clear selection
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => setConfirmBulkOpen(true)}
                  disabled={bulkDeleting}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  {bulkDeleting ? 'Deleting...' : `Delete Selected (${selectedIds.length})`}
                </Button>
              </div>
            </Card>
          )}

          <Card className="overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] bg-[var(--bg-secondary)] text-[var(--text-muted)]">
                    {isAdmin && (
                      <th className="w-10 px-3 py-3">
                        <input
                          type="checkbox"
                          aria-label="Select all visible damage records"
                          checked={allVisibleSelected}
                          onChange={toggleSelectAll}
                          className="cursor-pointer rounded"
                        />
                      </th>
                    )}
                    <th className="px-4 py-3 font-medium">Damage ID</th>
                  <th className="px-4 py-3 font-medium">Type</th>
                  <th className="px-4 py-3 font-medium">Road / Zone</th>
                  <th className="px-4 py-3 font-medium">Severity</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 text-right font-medium">Obs.</th>
                  <th className="px-4 py-3 text-right font-medium">Repairs</th>
                  <th className="px-4 py-3 text-right font-medium">Recurrence</th>
                  <th className="px-4 py-3 text-right font-medium">Risk Score</th>
                  <th className="px-4 py-3 text-right font-medium">Detail</th>
                </tr>
              </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {damages.map((d) => (
                    <tr key={d.id} className="hover:bg-[var(--bg-elevated)]/60">
                      {isAdmin && (
                        <td className="px-3 py-3">
                          <input
                            type="checkbox"
                            aria-label={`Select ${d.damage_code}`}
                            checked={selectedIds.includes(d.id)}
                            onChange={() => toggleRow(d.id)}
                            className="cursor-pointer rounded"
                          />
                        </td>
                      )}
                      <td className="px-4 py-3 font-mono text-[11px] font-semibold">
                      <Link to={`/damages/${d.id}`} className="hover:underline">
                        {d.damage_code}
                      </Link>
                      {d.is_sample_data && (
                        <div className="text-[10px] font-sans font-normal text-[var(--text-muted)]">
                          Sample Data
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 font-medium text-[var(--text-primary)]">
                      {d.damage_type}
                    </td>
                    <td className="px-4 py-3 text-[var(--text-secondary)]">
                      <div className="max-w-[240px] truncate">
                        {d.road_name || `${d.latitude.toFixed(4)}, ${d.longitude.toFixed(4)}`}
                      </div>
                      {d.ward_or_zone && (
                        <div className="text-[11px] text-[var(--text-muted)]">{d.ward_or_zone}</div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <SeverityBadge severity={d.effective_severity} />
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={d.status} />
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {d.observation_count ?? 1}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">{d.repair_attempts}</td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      <span className={d.recurrence_count > 0 ? 'font-semibold text-red-500' : ''}>
                        {d.recurrence_count}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums font-semibold">
                      {d.risk_score ?? '-'}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        to={`/damages/${d.id}`}
                        className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] px-2 py-1 text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      >
                        Inspect
                        <ArrowUpRight className="h-3 w-3" />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        </div>
      )}

      <ConfirmModal
        open={confirmBulkOpen}
        title={`Delete ${selectedIds.length} Damage Record(s)?`}
        description="This permanently removes all selected damage records along with their linked observations, repair history, and audit logs. This action cannot be undone."
        confirmLabel={`Delete ${selectedIds.length} Record(s)`}
        danger
        onConfirm={() => void handleBulkDelete()}
        onCancel={() => setConfirmBulkOpen(false)}
      />
    </div>
  );
}
