import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  ChevronDown,
  ChevronUp,
  Trash2,
  Wrench,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiRequest, ApiError } from '../services/api';
import { ConfirmModal } from '../components/ui/ConfirmModal';
import { LocationMapSection } from '../components/RoadSegmentMap';
import {
  AlertBanner,
  Button,
  Card,
  LoadingState,
  SeverityBadge,
  StatusBadge,
} from '../components/ui/Primitives';
import type { DamageDetail, DamageStatus, SeverityLevel, User } from '../types';

const STATUS_OPTIONS: DamageStatus[] = [
  'Reported',
  'Verified',
  'Repair Initiated',
  'Repaired',
  'Monitoring',
  'Recurring',
];

const SEVERITY_OPTIONS: SeverityLevel[] = ['Low', 'Moderate', 'High', 'Critical'];

export function DamageDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { user } = useAuth();

  const [detail, setDetail] = useState<DamageDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [showDetails, setShowDetails] = useState(false);

  const [reviewedSeverity, setReviewedSeverity] = useState<SeverityLevel>('Moderate');
  const [reason, setReason] = useState('');
  const [status, setStatus] = useState<DamageStatus>('Verified');
  const [savingReview, setSavingReview] = useState(false);

  const [showInlineInitiate, setShowInlineInitiate] = useState(false);
  const [assignees, setAssignees] = useState<User[]>([]);
  const [initRepairNotes, setInitRepairNotes] = useState('');
  const [initAssigneeId, setInitAssigneeId] = useState('');
  const [initPriority, setInitPriority] = useState('Medium');
  const [initDueAt, setInitDueAt] = useState('');
  const [initiatingRepair, setInitiatingRepair] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const loadDetail = async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<DamageDetail>(`/damages/${id}`);
      setDetail(res);
      setReviewedSeverity(res.effective_severity);
      setStatus(res.status);
      setReason(res.severity_change_reason || '');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load damage details.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadDetail();
  }, [id]);

  useEffect(() => {
    if (user && ['ADMIN', 'INSPECTOR'].includes(user.role)) {
      apiRequest<{ users: User[] }>('/users/assignees')
        .then((res) => setAssignees(res.users))
        .catch(() => {});
    }
  }, [user]);

  const handleSaveReview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setSavingReview(true);
    setError(null);
    setFeedback(null);
    try {
      await apiRequest(`/damages/${detail.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          reviewed_severity: reviewedSeverity,
          severity_change_reason: reason.trim() || 'Reviewed by inspector',
          status,
        }),
      });
      setFeedback('Damage severity and status updated.');
      await loadDetail();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to update damage record.');
    } finally {
      setSavingReview(false);
    }
  };

  const handleInitiateRepair = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setInitiatingRepair(true);
    setError(null);
    setFeedback(null);
    try {
      await apiRequest('/repairs/initiate', {
        method: 'POST',
        body: JSON.stringify({
          damage_id: detail.id,
          notes: initRepairNotes.trim() || `Repair initiated for ${detail.damage_code}.`,
          assigned_to_id: initAssigneeId ? Number(initAssigneeId) : null,
          priority: initPriority,
          due_at: initDueAt ? new Date(initDueAt).toISOString() : null,
        }),
      });
      setInitRepairNotes('');
      setInitAssigneeId('');
      setInitPriority('Medium');
      setInitDueAt('');
      setShowInlineInitiate(false);
      setFeedback(`Repair initiated for ${detail.damage_code}.`);
      await loadDetail();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to initiate repair.');
    } finally {
      setInitiatingRepair(false);
    }
  };

  const handleDelete = async () => {
    if (!detail) return;
    setDeleting(true);
    try {
      await apiRequest(`/damages/${detail.id}`, { method: 'DELETE' });
      navigate('/damages', { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Delete failed.');
      setDeleting(false);
      setDeleteOpen(false);
    }
  };

  if (loading) return <LoadingState label="Loading damage record..." />;
  if (error && !detail) return <AlertBanner type="error" message={error} />;
  if (!detail) return null;

  const canReview = user && ['ADMIN', 'INSPECTOR'].includes(user.role);
  const canInitiateRepair = user && ['ADMIN', 'INSPECTOR', 'MAINTENANCE'].includes(user.role);
  const latestObsWithImg = detail.observations.find((o) => o.image_url || o.annotated_image_url);
  const hasActiveRepair = detail.repairs.some(
    (r) =>
      r.verification_status !== 'Verified by Inspector' &&
      r.verification_status !== 'Rejected by Inspector'
  );
  const eligibleForInitiate =
    canInitiateRepair &&
    !hasActiveRepair &&
    !['Repaired', 'Monitoring'].includes(detail.status);

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <Link
            to="/damages"
            className="inline-flex items-center gap-1 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Damage Records
          </Link>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="font-mono text-xl font-semibold tracking-tight">
              {detail.damage_code}
            </h1>
            <span className="text-sm text-[var(--text-secondary)]">· {detail.damage_type}</span>
            <SeverityBadge severity={detail.effective_severity} />
            <StatusBadge status={detail.status} />
          </div>
          <p className="text-xs text-[var(--text-secondary)]">
            {detail.road_name || `${detail.latitude.toFixed(5)}, ${detail.longitude.toFixed(5)}`}
            {detail.ward_or_zone ? ` · ${detail.ward_or_zone}` : ''}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link to={`/repairs?damage_id=${detail.id}`}>
            <Button variant="secondary" size="sm">
              Open in Review Queue
            </Button>
          </Link>
          {eligibleForInitiate && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setShowInlineInitiate((v) => !v)}
            >
              <Wrench className="h-3.5 w-3.5" />
              Initiate Repair
            </Button>
          )}
          {user?.role === 'ADMIN' && (
            <Button variant="danger" size="sm" onClick={() => setDeleteOpen(true)}>
              <Trash2 className="h-3.5 w-3.5" />
              Delete
            </Button>
          )}
        </div>
      </div>

      {showInlineInitiate && eligibleForInitiate && (
        <Card className="p-4">
          <form onSubmit={handleInitiateRepair} className="space-y-2.5">
            <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
              <span className="font-mono text-xs font-semibold">{detail.damage_code}</span>
              <input
                type="text"
                value={initRepairNotes}
                onChange={(e) => setInitRepairNotes(e.target.value)}
                placeholder="Repair instructions / work order notes..."
                className="flex-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
              />
              <div className="flex items-center gap-2">
                <Button type="submit" size="sm" disabled={initiatingRepair}>
                  {initiatingRepair ? 'Initiating...' : 'Confirm Initiation'}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setShowInlineInitiate(false)}
                >
                  Cancel
                </Button>
              </div>
            </div>
            {canReview && (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <select
                  value={initAssigneeId}
                  onChange={(e) => setInitAssigneeId(e.target.value)}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
                >
                  <option value="">Assign maintenance team (optional)</option>
                  {assignees.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.name} ({u.role})
                    </option>
                  ))}
                </select>
                <select
                  value={initPriority}
                  onChange={(e) => setInitPriority(e.target.value)}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
                >
                  {['Low', 'Medium', 'High', 'Critical'].map((p) => (
                    <option key={p} value={p}>
                      Priority: {p}
                    </option>
                  ))}
                </select>
                <input
                  type="datetime-local"
                  value={initDueAt}
                  onChange={(e) => setInitDueAt(e.target.value)}
                  title="Due date & time"
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
                />
              </div>
            )}
          </form>
        </Card>
      )}

      {error && <AlertBanner type="error" message={error} onDismiss={() => setError(null)} />}
      {feedback && (
        <AlertBanner type="success" message={feedback} onDismiss={() => setFeedback(null)} />
      )}

      {/* Essential Summary + Latest Image */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <Card className="p-5 lg:col-span-5 space-y-3">
          <div className="text-xs font-semibold text-[var(--text-primary)]">Latest Image</div>
          {latestObsWithImg ? (
            <div className="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)]">
              <img
                src={latestObsWithImg.annotated_image_url || latestObsWithImg.image_url || ''}
                alt={detail.damage_code}
                className="h-56 w-full object-cover"
              />
            </div>
          ) : (
            <div className="flex h-56 items-center justify-center rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-secondary)] text-xs text-[var(--text-muted)]">
              No image recorded
            </div>
          )}
        </Card>

        <Card className="p-5 lg:col-span-7 flex flex-col justify-between space-y-4">
          <dl className="grid grid-cols-2 gap-4 text-xs sm:grid-cols-3">
            <div>
              <dt className="text-[var(--text-muted)]">Location</dt>
              <dd className="mt-1 font-medium text-[var(--text-primary)]">
                {detail.road_name || 'Unspecified'}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--text-muted)]">First Observed</dt>
              <dd className="mt-1 font-medium">
                {new Date(detail.first_observed_at).toLocaleDateString()}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--text-muted)]">Last Observed</dt>
              <dd className="mt-1 font-medium">
                {new Date(detail.last_observed_at).toLocaleDateString()}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--text-muted)]">Observations</dt>
              <dd className="mt-1 font-semibold tabular-nums">{detail.observations.length}</dd>
            </div>
            <div>
              <dt className="text-[var(--text-muted)]">Repairs</dt>
              <dd className="mt-1 font-semibold tabular-nums">{detail.repairs.length}</dd>
            </div>
            <div>
              <dt className="text-[var(--text-muted)]">Recurrences</dt>
              <dd
                className={`mt-1 font-semibold tabular-nums ${
                  detail.recurrence_count > 0 ? 'text-red-500' : ''
                }`}
              >
                {detail.recurrence_count}
              </dd>
            </div>
          </dl>

          {canReview && (
            <form
              onSubmit={handleSaveReview}
              className="grid grid-cols-1 gap-2.5 border-t border-[var(--border-subtle)] pt-4 sm:grid-cols-4"
            >
              <select
                value={reviewedSeverity}
                onChange={(e) => setReviewedSeverity(e.target.value as SeverityLevel)}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
              >
                {SEVERITY_OPTIONS.map((s) => (
                  <option key={s} value={s}>
                    Severity: {s}
                  </option>
                ))}
              </select>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value as DamageStatus)}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
              >
                {STATUS_OPTIONS.map((st) => (
                  <option key={st} value={st}>
                    Status: {st}
                  </option>
                ))}
              </select>
              <input
                type="text"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Review note..."
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
              />
              <Button type="submit" size="sm" disabled={savingReview}>
                {savingReview ? 'Saving...' : 'Update'}
              </Button>
            </form>
          )}
        </Card>
      </div>

      {/* Direct Affected Road Map & Inline Location Editor */}
      <LocationMapSection
        damage={detail}
        canEdit={Boolean(canReview)}
        onUpdated={(updated) => {
          setDetail((prev) => (prev ? { ...prev, ...updated } : prev));
        }}
      />

      {/* Observation History & Repair History */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card className="p-5 space-y-3">
          <h2 className="text-sm font-semibold text-[var(--text-primary)]">
            Observation History ({detail.observations.length})
          </h2>
          {detail.observations.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">No observations recorded.</p>
          ) : (
            <div className="space-y-2.5">
              {detail.observations.map((obs) => (
                <div
                  key={obs.id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3 text-xs space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{obs.damage_type}</span>
                      <SeverityBadge severity={obs.predicted_severity} />
                    </div>
                    <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                      {new Date(obs.observed_at).toLocaleDateString()}
                    </span>
                  </div>
                  {obs.notes && <p className="text-[var(--text-secondary)]">{obs.notes}</p>}
                  {(obs.image_url || obs.annotated_image_url) && (
                    <img
                      src={obs.annotated_image_url || obs.image_url || ''}
                      alt="Observation"
                      className="h-32 w-full rounded-lg border border-[var(--border-subtle)] object-cover"
                    />
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card className="p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Repair History ({detail.repairs.length})
            </h2>
            <Link
              to="/repairs"
              className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              Open Repairs
            </Link>
          </div>
          {detail.repairs.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">No repairs initiated yet.</p>
          ) : (
            <div className="space-y-3">
              {detail.repairs.map((rep) => (
                <div
                  key={rep.id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3 text-xs space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">Repair #{rep.id}</span>
                    <StatusBadge status={rep.verification_status} />
                  </div>
                  {(rep.before_image_url || rep.after_image_url) && (
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 pt-0.5">
                      <div>
                        <div className="mb-1 text-[11px] font-medium text-[var(--text-muted)]">
                          Before Repair
                        </div>
                        {rep.before_image_url ? (
                          <img
                            src={rep.before_image_url}
                            alt={`Repair #${rep.id} before repair`}
                            className="h-32 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] object-cover"
                          />
                        ) : (
                          <div className="flex h-32 items-center justify-center rounded-lg border border-dashed border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]">
                            No before photo
                          </div>
                        )}
                      </div>
                      <div>
                        <div className="mb-1 text-[11px] font-medium text-[var(--text-muted)]">
                          After Repair
                        </div>
                        {rep.after_image_url ? (
                          <img
                            src={rep.after_image_url}
                            alt={`Repair #${rep.id} after repair`}
                            className="h-32 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] object-cover"
                          />
                        ) : (
                          <div className="flex h-32 items-center justify-center rounded-lg border border-dashed border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]">
                            Awaiting repair photo
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                  {rep.comparison_metrics?.rationale && (
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      {rep.comparison_metrics.rationale}
                    </p>
                  )}
                  <div className="text-[11px] text-[var(--text-muted)] tabular-nums">
                    Created {new Date(rep.created_at).toLocaleDateString()}
                    {rep.reviewer_name ? ` · Reviewed by ${rep.reviewer_name}` : ''}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Collapsible Secondary Technical Details */}
      <Card className="p-4">
        <button
          type="button"
          onClick={() => setShowDetails((v) => !v)}
          className="flex w-full items-center justify-between text-xs font-semibold text-[var(--text-primary)] cursor-pointer"
        >
          <span>Details (Coordinates, Risk Breakdown & Lifecycle Audit)</span>
          {showDetails ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </button>

        {showDetails && (
          <div className="mt-4 grid grid-cols-1 gap-4 border-t border-[var(--border-subtle)] pt-4 lg:grid-cols-2 text-xs">
            <div className="space-y-3">
              <div>
                <div className="text-[11px] font-medium text-[var(--text-muted)]">
                  Coordinates & Address
                </div>
                <div className="mt-1 font-mono text-[11px] tabular-nums">
                  {detail.latitude.toFixed(6)}, {detail.longitude.toFixed(6)}
                  {detail.gps_accuracy_meters != null &&
                    ` (±${Math.round(detail.gps_accuracy_meters)}m)`}
                </div>
                {detail.address && (
                  <div className="mt-1 text-[var(--text-secondary)]">
                    {[
                      detail.address.house_number,
                      detail.address.road,
                      detail.address.neighbourhood,
                      detail.address.suburb,
                      detail.address.city,
                      detail.address.district,
                      detail.address.state,
                      detail.address.postcode,
                      detail.address.country,
                    ]
                      .filter(Boolean)
                      .join(', ') || detail.address.display_name}
                  </div>
                )}
              </div>

              <div>
                <div className="text-[11px] font-medium text-[var(--text-muted)]">
                  Risk Score: {detail.risk.risk_score} / 100 ({detail.risk.risk_category})
                </div>
                <div className="mt-1.5 space-y-1 text-[11px] text-[var(--text-secondary)]">
                  <div>
                    Severity ({detail.risk.factors.severity.label}): +
                    {detail.risk.factors.severity.contribution}
                  </div>
                  <div>
                    Recurrence ({detail.risk.factors.recurrence.count}x): +
                    {detail.risk.factors.recurrence.contribution}
                  </div>
                  <div>
                    Observations ({detail.risk.factors.observations.count}): +
                    {detail.risk.factors.observations.contribution}
                  </div>
                  <div>
                    Duration ({detail.risk.factors.unresolved_duration.days}d): +
                    {detail.risk.factors.unresolved_duration.contribution}
                  </div>
                </div>
              </div>
            </div>

            <div className="space-y-2">
              <div className="text-[11px] font-medium text-[var(--text-muted)]">
                Lifecycle History
              </div>
              <div className="max-h-56 overflow-y-auto space-y-2 pr-1">
                {detail.history.map((ev) => (
                  <div key={ev.id} className="border-l border-[var(--border-subtle)] pl-2.5">
                    <div className="flex items-center justify-between text-[10px] text-[var(--text-muted)]">
                      <span className="font-mono font-medium">{ev.event_type}</span>
                      <span>{new Date(ev.timestamp).toLocaleString()}</span>
                    </div>
                    <p className="text-[11px] text-[var(--text-secondary)]">{ev.description}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </Card>

      <ConfirmModal
        open={deleteOpen}
        title={`Delete ${detail.damage_code}?`}
        description="This permanently removes the damage record, observations, repairs, and history."
        confirmLabel="Delete Permanently"
        loading={deleting}
        onConfirm={handleDelete}
        onCancel={() => setDeleteOpen(false)}
      />
    </div>
  );
}
