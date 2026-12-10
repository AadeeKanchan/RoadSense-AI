import { useEffect, useState } from 'react';
import { Download, FileSpreadsheet, FileText } from 'lucide-react';
import { apiDownload, apiRequest, ApiError } from '../services/api';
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

export function ReportsPage() {
  const [title, setTitle] = useState('Road Infrastructure Condition & Repair Audit');
  const [severity, setSeverity] = useState('');
  const [damageType, setDamageType] = useState('');
  const [status, setStatus] = useState('');
  const [roadName, setRoadName] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const [preview, setPreview] = useState<{ count: number; damages: DamageRecord[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState<'pdf' | 'csv' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const buildQueryString = () => {
    const params = new URLSearchParams();
    if (severity) params.set('severity', severity);
    if (damageType) params.set('damage_type', damageType);
    if (status) params.set('status', status);
    if (roadName.trim()) params.set('road_name', roadName.trim());
    if (dateFrom) params.set('date_from', dateFrom);
    if (dateTo) params.set('date_to', dateTo);
    return params;
  };

  const loadPreview = async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = buildQueryString().toString();
      const res = await apiRequest<{ count: number; damages: DamageRecord[] }>(
        `/reports/preview?${qs}`
      );
      setPreview(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load report preview.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadPreview();
  }, [severity, damageType, status, dateFrom, dateTo]);

  const handleExport = async (format: 'pdf' | 'csv') => {
    setDownloading(format);
    setError(null);
    try {
      const params = buildQueryString();
      params.set('format', format);
      params.set('title', title.trim() || 'RoadSense AI Condition Report');
      await apiDownload(
        `/reports/export?${params.toString()}`,
        `roadsense_report.${format}`
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : `Failed to export ${format.toUpperCase()} report.`);
    } finally {
      setDownloading(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
            Report Generation
          </h1>
          <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
            Filter road damage and repair records to generate structured PDF audit reports or CSV datasets.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => handleExport('csv')}
            disabled={downloading !== null}
          >
            <FileSpreadsheet className="h-3.5 w-3.5" />
            {downloading === 'csv' ? 'Exporting CSV...' : 'Export CSV'}
          </Button>
          <Button
            size="sm"
            onClick={() => handleExport('pdf')}
            disabled={downloading !== null}
          >
            <Download className="h-3.5 w-3.5" />
            {downloading === 'pdf' ? 'Generating PDF...' : 'Download PDF Report'}
          </Button>
        </div>
      </div>

      {error && <AlertBanner type="error" message={error} onDismiss={() => setError(null)} />}

      <Card className="p-5 space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="sm:col-span-2">
            <label className="mb-1 block text-[11px] font-medium text-[var(--text-secondary)]">
              PDF Report Title
            </label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-[11px] font-medium text-[var(--text-secondary)]">
              Road / Location Filter
            </label>
            <input
              type="text"
              value={roadName}
              onChange={(e) => setRoadName(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && void loadPreview()}
              placeholder="e.g. Kolar Road"
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-[11px] font-medium text-[var(--text-secondary)]">
              Severity Filter
            </label>
            <select
              value={severity}
              onChange={(e) => setSeverity(e.target.value)}
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none"
            >
              <option value="">All Severities</option>
              <option value="Critical">Critical</option>
              <option value="High">High</option>
              <option value="Moderate">Moderate</option>
              <option value="Low">Low</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-[11px] font-medium text-[var(--text-secondary)]">
              Defect Type
            </label>
            <select
              value={damageType}
              onChange={(e) => setDamageType(e.target.value)}
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none"
            >
              <option value="">All Types</option>
              <option value="Pothole">Pothole</option>
              <option value="Longitudinal Crack">Longitudinal Crack</option>
              <option value="Transverse Crack">Transverse Crack</option>
              <option value="Alligator Cracking">Alligator Cracking</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-[11px] font-medium text-[var(--text-secondary)]">
              Status
            </label>
            <select
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none"
            >
              <option value="">All Statuses</option>
              <option value="Reported">Reported</option>
              <option value="Verified">Verified</option>
              <option value="Repair Initiated">Repair Initiated</option>
              <option value="Repaired">Repaired</option>
              <option value="Monitoring">Monitoring</option>
              <option value="Recurring">Recurring</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-[11px] font-medium text-[var(--text-secondary)]">
              From Date
            </label>
            <input
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none"
            />
          </div>

          <div className="flex items-end gap-2">
            <div className="flex-1">
              <label className="mb-1 block text-[11px] font-medium text-[var(--text-secondary)]">
                To Date
              </label>
              <input
                type="date"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none"
              />
            </div>
            <Button variant="secondary" size="sm" onClick={() => void loadPreview()}>
              Filter
            </Button>
          </div>
        </div>
      </Card>

      {loading ? (
        <LoadingState label="Preparing report preview..." />
      ) : !preview || preview.count === 0 ? (
        <EmptyState
          icon={FileText}
          title="No matching records for report"
          description="Modify your filter selection or log road damage observations first."
        />
      ) : (
        <Card className="p-5 space-y-3">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-[var(--text-primary)]">
              Report Preview ({preview.count} matching record{preview.count === 1 ? '' : 's'})
            </span>
            <span className="text-[var(--text-muted)]">
              PDF includes summary metrics, severity chart, inventory & repair log
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                  <th className="pb-2.5 font-medium">Damage ID</th>
                  <th className="pb-2.5 font-medium">Type</th>
                  <th className="pb-2.5 font-medium">Road</th>
                  <th className="pb-2.5 font-medium">Severity</th>
                  <th className="pb-2.5 font-medium">Status</th>
                  <th className="pb-2.5 text-right font-medium">Recurrences</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {preview.damages.map((d) => (
                  <tr key={d.id}>
                    <td className="py-2 font-mono text-[11px] font-medium">{d.damage_code}</td>
                    <td className="py-2">{d.damage_type}</td>
                    <td className="py-2 text-[var(--text-secondary)]">
                      {d.road_name || `${d.latitude.toFixed(4)}, ${d.longitude.toFixed(4)}`}
                    </td>
                    <td className="py-2">
                      <SeverityBadge severity={d.effective_severity} />
                    </td>
                    <td className="py-2">
                      <StatusBadge status={d.status} />
                    </td>
                    <td className="py-2 text-right tabular-nums">{d.recurrence_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
