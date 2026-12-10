import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, Clock, Database, Eye, Layers, ScanSearch, Wrench } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiRequest, ApiError } from '../services/api';
import {
  AlertBanner,
  Button,
  Card,
  EmptyState,
  LoadingState,
  SeverityBadge,
} from '../components/ui/Primitives';
import type { OverviewResponse } from '../types';

export function OverviewPage() {
  const { user } = useAuth();
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [seeding, setSeeding] = useState(false);

  const loadOverview = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<OverviewResponse>('/analytics/overview');
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load dashboard overview.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadOverview();
  }, []);

  const handleLoadSample = async () => {
    setSeeding(true);
    setError(null);
    try {
      await apiRequest('/settings/sample-data', { method: 'POST' });
      await loadOverview();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load sample dataset.');
    } finally {
      setSeeding(false);
    }
  };

  if (loading) return <LoadingState label="Loading overview..." />;
  if (error) return <AlertBanner type="error" message={error} />;
  if (!data) return null;

  const { kpis, recent_observations = [], recent_activity } = data;
  const isEmpty = kpis.total_defects === 0;

  const statCards = [
    { label: 'Total Recorded Damages', value: kpis.total_defects, icon: Layers },
    { label: 'Open Damages', value: kpis.open_damages, icon: Wrench, tone: 'text-amber-500' },
    { label: 'Repairs Awaiting Review', value: kpis.pending_verifications, icon: Clock, tone: 'text-amber-500' },
    { label: 'Repairs Likely Improved', value: kpis.repairs_likely_improved, icon: CheckCircle2, tone: 'text-emerald-500' },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
            Overview
          </h1>
          <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
            Road damage inventory and repair verification summary.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {user && ['ADMIN', 'INSPECTOR', 'PUBLIC'].includes(user.role) && (
            <Link to="/detection">
              <Button size="sm">
                <ScanSearch className="h-3.5 w-3.5" strokeWidth={1.75} />
                New Inspection
              </Button>
            </Link>
          )}
          {user?.role === 'ADMIN' && isEmpty && (
            <Button variant="secondary" size="sm" onClick={handleLoadSample} disabled={seeding}>
              <Database className="h-3.5 w-3.5" strokeWidth={1.75} />
              {seeding ? 'Loading Sample Data...' : 'Load Sample Dataset'}
            </Button>
          )}
        </div>
      </div>

      {/* 4 Essential KPI Cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {statCards.map((card) => {
          const Icon = card.icon;
          return (
            <Card key={card.label} className="p-4">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-[var(--text-secondary)]">
                  {card.label}
                </span>
                <Icon
                  className={`h-3.5 w-3.5 shrink-0 ${card.tone || 'text-[var(--text-muted)]'}`}
                  strokeWidth={1.75}
                />
              </div>
              <div className="mt-2.5 text-2xl font-semibold tracking-tight tabular-nums text-[var(--text-primary)]">
                {card.value}
              </div>
            </Card>
          );
        })}
      </div>

      {isEmpty ? (
        <EmptyState
          icon={Layers}
          title="No road damage records yet"
          description="Submit an inspection in AI Detection to record your first defect."
          action={
            <Link to="/detection">
              <Button size="sm">Open AI Detection</Button>
            </Link>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {/* Recent Observations */}
          <Card className="p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2">
                <Eye className="h-4 w-4 text-[var(--text-muted)]" />
                Recent Observations
              </h2>
              <Link
                to="/damages"
                className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                View all
              </Link>
            </div>

            {recent_observations.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)]">No observations recorded yet.</p>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]">
                {recent_observations.map((obs) => (
                  <div
                    key={obs.id}
                    className="flex items-center justify-between gap-3 py-2.5 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <Link
                          to={`/damages/${obs.damage_id}`}
                          className="font-mono text-[11px] font-medium text-[var(--text-primary)] hover:underline"
                        >
                          {obs.damage_code || `#${obs.damage_id}`}
                        </Link>
                        <span className="text-[var(--text-secondary)]">{obs.damage_type}</span>
                      </div>
                      <div className="mt-0.5 truncate text-[11px] text-[var(--text-muted)]">
                        {obs.road_name || 'Unspecified location'}
                      </div>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0">
                      <SeverityBadge severity={obs.predicted_severity} />
                      <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                        {obs.observed_at
                          ? new Date(obs.observed_at).toLocaleDateString()
                          : '-'}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* Simple Recent Activity */}
          <Card className="p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2">
                <Clock className="h-4 w-4 text-[var(--text-muted)]" />
                Recent Activity
              </h2>
            </div>

            {recent_activity.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)]">No activity logged yet.</p>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]">
                {recent_activity.slice(0, 6).map((ev) => (
                  <div key={ev.id} className="py-2.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <Link
                        to={`/damages/${ev.damage_id}`}
                        className="font-mono text-[11px] font-medium text-[var(--text-primary)] hover:underline"
                      >
                        {ev.damage_code || `#${ev.damage_id}`}
                      </Link>
                      <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                        {new Date(ev.timestamp).toLocaleDateString()}
                      </span>
                    </div>
                    <p className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                      {ev.description}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
