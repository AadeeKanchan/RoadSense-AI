import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Activity, Clock, RefreshCw, ShieldAlert } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiRequest, ApiError } from '../services/api';
import {
  AlertBanner,
  Button,
  Card,
  EmptyState,
  LoadingState,
  SeverityBadge,
  StatusBadge,
} from '../components/ui/Primitives';
import type { AnalyticsChartsResponse } from '../types';

const SEV_COLORS: Record<string, string> = {
  Low: '#71717A',
  Moderate: '#F59E0B',
  High: '#EF4444',
  Critical: '#DC2626',
};

export function AnalyticsPage() {
  const [data, setData] = useState<AnalyticsChartsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [damageType, setDamageType] = useState('');
  const [severity, setSeverity] = useState('');
  const [status, setStatus] = useState('');
  const [location, setLocation] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const loadAnalytics = async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (damageType) params.set('damage_type', damageType);
      if (severity) params.set('severity', severity);
      if (status) params.set('status', status);
      if (location.trim()) params.set('location', location.trim());
      if (dateFrom) params.set('date_from', dateFrom);
      if (dateTo) params.set('date_to', dateTo);

      const res = await apiRequest<AnalyticsChartsResponse>(
        `/analytics/charts?${params.toString()}`
      );
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load analytics.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadAnalytics();
  }, [damageType, severity, status, dateFrom, dateTo]);

  const handleClear = () => {
    setDamageType('');
    setSeverity('');
    setStatus('');
    setLocation('');
    setDateFrom('');
    setDateTo('');
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
          Road Analytics & Recurrence Monitoring
        </h1>
        <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
          Longitudinal defect trends, repair verification latency, recurring failure tracking, and road risk hotspots.
        </p>
      </div>

      {/* Filters */}
      <Card className="p-3.5">
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-6">
          <input
            type="text"
            value={location}
            onChange={(e) => setLocation(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && void loadAnalytics()}
            placeholder="Filter by road or zone..."
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
          />
          <select
            value={damageType}
            onChange={(e) => setDamageType(e.target.value)}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
          >
            <option value="">All Defect Types</option>
            <option value="Pothole">Pothole</option>
            <option value="Longitudinal Crack">Longitudinal Crack</option>
            <option value="Transverse Crack">Transverse Crack</option>
            <option value="Alligator Cracking">Alligator Cracking</option>
          </select>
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
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
          />
          <div className="flex gap-1.5">
            <Button size="sm" variant="secondary" onClick={() => void loadAnalytics()} className="flex-1">
              Apply
            </Button>
            <Button size="sm" variant="ghost" onClick={handleClear}>
              Reset
            </Button>
          </div>
        </div>
      </Card>

      {error && <AlertBanner type="error" message={error} />}

      {loading ? (
        <LoadingState label="Aggregating database analytics..." />
      ) : !data || data.total_records === 0 ? (
        <EmptyState
          icon={Activity}
          title="No records available for analytics"
          description="Adjust filters or record road inspections to generate trend charts and recurrence metrics."
        />
      ) : (
        <>
          {/* Recurrence & Latency Summary Cards */}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Card className="p-4">
              <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                <span>Recurring Defects</span>
                <RefreshCw className="h-3.5 w-3.5 text-red-500" />
              </div>
              <div className="mt-2 text-2xl font-semibold tabular-nums">
                {data.recurrence_stats.recurring_defects_count}
              </div>
            </Card>
            <Card className="p-4">
              <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                <span>Failed / Rejected Repairs</span>
                <ShieldAlert className="h-3.5 w-3.5 text-amber-500" />
              </div>
              <div className="mt-2 text-2xl font-semibold tabular-nums">
                {data.recurrence_stats.repeated_repair_failures}
              </div>
            </Card>
            <Card className="p-4">
              <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                <span>Avg Days to Recurrence</span>
                <Clock className="h-3.5 w-3.5 text-[var(--text-muted)]" />
              </div>
              <div className="mt-2 text-2xl font-semibold tabular-nums">
                {data.recurrence_stats.avg_days_to_recurrence !== null
                  ? `${data.recurrence_stats.avg_days_to_recurrence}d`
                  : 'N/A'}
              </div>
            </Card>
            <Card className="p-4">
              <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                <span>Avg Verification Time</span>
                <Clock className="h-3.5 w-3.5 text-[var(--text-muted)]" />
              </div>
              <div className="mt-2 text-2xl font-semibold tabular-nums">
                {data.recurrence_stats.avg_verification_hours !== null
                  ? `${data.recurrence_stats.avg_verification_hours}h`
                  : 'N/A'}
              </div>
            </Card>
          </div>

          {/* Charts Grid */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card className="p-5">
              <h2 className="mb-3 text-sm font-semibold">Monthly Damage & Repair Trends</h2>
              <div className="h-60">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={data.monthly_trends}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" vertical={false} />
                    <XAxis dataKey="month" tick={{ fontSize: 11, fill: 'var(--text-secondary)' }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: 'var(--text-muted)' }} width={28} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: 'var(--bg-card)',
                        borderColor: 'var(--border-subtle)',
                        borderRadius: '10px',
                        fontSize: '12px',
                      }}
                    />
                    <Legend wrapperStyle={{ fontSize: '11px' }} />
                    <Line type="monotone" dataKey="new_defects" name="New Defects" stroke="#A1A1AA" strokeWidth={2} />
                    <Line type="monotone" dataKey="recurring" name="Recurring" stroke="#EF4444" strokeWidth={2} />
                    <Line type="monotone" dataKey="repairs_verified" name="Verified Repairs" stroke="#10B981" strokeWidth={2} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <Card className="p-5">
              <h2 className="mb-3 text-sm font-semibold">Distribution by Defect Type</h2>
              <div className="h-60">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.by_type}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" vertical={false} />
                    <XAxis dataKey="name" tick={{ fontSize: 11, fill: 'var(--text-secondary)' }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: 'var(--text-muted)' }} width={28} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: 'var(--bg-card)',
                        borderColor: 'var(--border-subtle)',
                        borderRadius: '10px',
                        fontSize: '12px',
                      }}
                    />
                    <Bar dataKey="count" fill="#71717A" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <Card className="p-5">
              <h2 className="mb-3 text-sm font-semibold">Severity Breakdown</h2>
              <div className="h-56">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.by_severity}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" vertical={false} />
                    <XAxis dataKey="name" tick={{ fontSize: 11, fill: 'var(--text-secondary)' }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: 'var(--text-muted)' }} width={28} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: 'var(--bg-card)',
                        borderColor: 'var(--border-subtle)',
                        borderRadius: '10px',
                        fontSize: '12px',
                      }}
                    />
                    <Bar dataKey="count" radius={[6, 6, 0, 0]}>
                      {data.by_severity.map((entry) => (
                        <Cell key={entry.name} fill={SEV_COLORS[entry.name] || '#71717A'} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <Card className="p-5">
              <h2 className="mb-3 text-sm font-semibold">High-Risk Road Sections</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                      <th className="pb-2 font-medium">Road / Section</th>
                      <th className="pb-2 text-right font-medium">Defects</th>
                      <th className="pb-2 text-right font-medium">Recurring</th>
                      <th className="pb-2 text-right font-medium">Peak Risk</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {data.high_risk_roads.map((r) => (
                      <tr key={r.road}>
                        <td className="py-2.5 text-[var(--text-primary)] max-w-[220px] truncate">
                          {r.road}
                        </td>
                        <td className="py-2.5 text-right tabular-nums">{r.count}</td>
                        <td className="py-2.5 text-right tabular-nums text-red-500">
                          {r.recurring}
                        </td>
                        <td className="py-2.5 text-right font-semibold tabular-nums">
                          {r.max_risk}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>

          {/* Dedicated Recurring Damage Monitoring Table */}
          <Card className="p-5 space-y-3">
            <div>
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                Recurring Damage Monitoring
              </h2>
              <p className="text-xs text-[var(--text-muted)]">
                Defects re-observed after an earlier repair record. Recurrence flags indicate locations needing root-cause drainage or sub-base inspection rather than assumed contractor fault.
              </p>
            </div>

            {data.recurrence_stats.recurring_defects.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)]">
                No recurring road damage records detected under the current filters.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                      <th className="pb-2.5 font-medium">Damage ID</th>
                      <th className="pb-2.5 font-medium">Road</th>
                      <th className="pb-2.5 font-medium">First Observed</th>
                      <th className="pb-2.5 font-medium">Last Repair</th>
                      <th className="pb-2.5 font-medium">Latest Recurrence</th>
                      <th className="pb-2.5 text-right font-medium">Attempts</th>
                      <th className="pb-2.5 text-right font-medium">Recurrences</th>
                      <th className="pb-2.5 font-medium">Severity</th>
                      <th className="pb-2.5 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {data.recurrence_stats.recurring_defects.map((d) => (
                      <tr key={d.id} className="hover:bg-[var(--bg-elevated)]/60">
                        <td className="py-2.5 font-mono text-[11px] font-semibold">
                          <Link to={`/damages/${d.id}`} className="hover:underline">
                            {d.damage_code}
                          </Link>
                        </td>
                        <td className="py-2.5 max-w-[200px] truncate text-[var(--text-secondary)]">
                          {d.road_name || 'Unspecified'}
                        </td>
                        <td className="py-2.5 text-[var(--text-muted)]">
                          {new Date(d.first_observed_at).toLocaleDateString()}
                        </td>
                        <td className="py-2.5 text-[var(--text-muted)]">
                          {d.last_repair_date
                            ? new Date(d.last_repair_date).toLocaleDateString()
                            : 'N/A'}
                        </td>
                        <td className="py-2.5 text-[var(--text-muted)]">
                          {new Date(d.last_observed_at).toLocaleDateString()}
                        </td>
                        <td className="py-2.5 text-right tabular-nums">{d.repair_attempts}</td>
                        <td className="py-2.5 text-right font-semibold tabular-nums text-red-500">
                          {d.recurrence_count}
                        </td>
                        <td className="py-2.5">
                          <SeverityBadge severity={d.effective_severity} />
                        </td>
                        <td className="py-2.5">
                          <StatusBadge status={d.status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
