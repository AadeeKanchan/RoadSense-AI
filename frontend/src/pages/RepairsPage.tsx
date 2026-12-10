import React, { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Clock,
  Play,
  RefreshCw,
  SkipForward,
  Upload,
  Wrench,
  XCircle,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiRequest, ApiError } from '../services/api';
import { LocationMapSection } from '../components/RoadSegmentMap';
import {
  AlertBanner,
  Button,
  Card,
  LoadingState,
  SeverityBadge,
  StatusBadge,
} from '../components/ui/Primitives';
import type {
  RepairRecord,
  ReviewQueueItem,
  ReviewQueueResponse,
  ReviewStage,
  User,
} from '../types';

type QueueScope = 'pending' | 'completed' | 'all';

function formatDeadlineDelta(seconds: number | null | undefined, deadlineStatus?: string): string | null {
  if (seconds === null || seconds === undefined) return null;
  if (deadlineStatus === 'Verified' || deadlineStatus === 'Awaiting Verification') return null;
  const absSec = Math.abs(seconds);
  const days = Math.floor(absSec / 86400);
  const hours = Math.floor((absSec % 86400) / 3600);
  const mins = Math.max(1, Math.floor((absSec % 3600) / 60));
  const span = days > 0 ? `${days}d ${hours}h` : hours > 0 ? `${hours}h ${mins}m` : `${mins}m`;
  return seconds < 0 ? `Overdue by ${span}` : `Due in ${span}`;
}

function toDatetimeLocalValue(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function computeItemStage(
  damageStatus: string,
  repair: RepairRecord | null
): { stage: ReviewStage; isPending: boolean } {
  const hasActiveRepair =
    repair &&
    repair.verification_status !== 'Verified by Inspector' &&
    repair.verification_status !== 'Rejected by Inspector';

  if (hasActiveRepair) {
    return {
      stage:
        repair.repair_status === 'Completed'
          ? 'verify_repair'
          : 'awaiting_repair_evidence',
      isPending: true,
    };
  }
  if (damageStatus === 'Reported') {
    return { stage: 'confirm_damage', isPending: true };
  }
  if (damageStatus === 'Verified' || damageStatus === 'Recurring') {
    return { stage: 'initiate_repair', isPending: true };
  }
  return { stage: 'completed', isPending: false };
}

export function RepairsPage() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const initialScope = (searchParams.get('scope') as QueueScope) || 'pending';
  const [scope, setScope] = useState<QueueScope>(
    ['pending', 'completed', 'all'].includes(initialScope) ? initialScope : 'pending'
  );
  const [queue, setQueue] = useState<ReviewQueueItem[]>([]);
  const [currentIdx, setCurrentIdx] = useState<number>(0);
  const [sessionDecidedCount, setSessionDecidedCount] = useState(0);

  // Compact collapsible panels
  const [showInitiateForm, setShowInitiateForm] = useState(false);
  const [showUploadForm, setShowUploadForm] = useState(false);
  const [showTechnical, setShowTechnical] = useState(false);

  // Action states
  const [assignees, setAssignees] = useState<User[]>([]);
  const [confirmingDamage, setConfirmingDamage] = useState(false);
  const [initNotes, setInitNotes] = useState('');
  const [initAssigneeId, setInitAssigneeId] = useState('');
  const [initPriority, setInitPriority] = useState('Medium');
  const [initDueAt, setInitDueAt] = useState('');
  const [initBeforeFile, setInitBeforeFile] = useState<File | null>(null);
  const [initiating, setInitiating] = useState(false);

  const [showScheduleEditor, setShowScheduleEditor] = useState(false);
  const [schedAssigneeId, setSchedAssigneeId] = useState('');
  const [schedPriority, setSchedPriority] = useState('Medium');
  const [schedDueAt, setSchedDueAt] = useState('');
  const [schedReason, setSchedReason] = useState('');
  const [savingSchedule, setSavingSchedule] = useState(false);
  const [startingWork, setStartingWork] = useState(false);

  const [afterFile, setAfterFile] = useState<File | null>(null);
  const [beforeOverrideFile, setBeforeOverrideFile] = useState<File | null>(null);
  const [submitNotes, setSubmitNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const [verifyNotes, setVerifyNotes] = useState('');
  const [verifying, setVerifying] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const syncQueryParam = useCallback(
    (dmgId: number | null, nextScope: QueueScope) => {
      const next = new URLSearchParams();
      if (nextScope !== 'pending') next.set('scope', nextScope);
      if (dmgId !== null) next.set('damage_id', String(dmgId));
      setSearchParams(next, { replace: true });
    },
    [setSearchParams]
  );

  const loadQueue = useCallback(
    async (targetScope: QueueScope = scope, preferredDamageId?: number | null) => {
      setLoading(true);
      setError(null);
      try {
        const paramDmg =
          preferredDamageId !== undefined
            ? preferredDamageId
            : searchParams.get('damage_id')
              ? Number(searchParams.get('damage_id'))
              : null;

        const qs = new URLSearchParams({ scope: targetScope });
        if (paramDmg && !Number.isNaN(paramDmg)) {
          qs.set('include_damage_id', String(paramDmg));
        }

        const res = await apiRequest<ReviewQueueResponse>(`/repairs/queue?${qs.toString()}`);
        setQueue(res.items);

        let idx = 0;
        if (paramDmg && !Number.isNaN(paramDmg)) {
          const found = res.items.findIndex((i) => i.queue_id === paramDmg);
          if (found >= 0) idx = found;
        }
        setCurrentIdx(idx);
        setShowInitiateForm(false);
        setShowTechnical(false);
        setShowUploadForm(false);

        const active = res.items[idx] || null;
        if (active) {
          syncQueryParam(active.queue_id, targetScope);
        }
      } catch (err) {
        setError(err instanceof ApiError ? err.message : 'Failed to load inspection queue.');
      } finally {
        setLoading(false);
      }
    },
    [scope, searchParams, syncQueryParam]
  );

  useEffect(() => {
    void loadQueue(scope);
    // Intentionally triggered on scope change only to keep session queue stable across saves
  }, [scope]);

  useEffect(() => {
    apiRequest<{ users: User[] }>('/users/assignees')
      .then((res) => setAssignees(res.users))
      .catch(() => {});
  }, []);

  const currentItem = queue[currentIdx] || null;
  const remainingPending = queue.filter((q) => q.is_pending).length;

  const moveToIndex = (nextIdx: number) => {
    if (nextIdx < 0 || nextIdx >= queue.length) return;
    setCurrentIdx(nextIdx);
    setShowInitiateForm(false);
    setShowUploadForm(false);
    setShowTechnical(false);
    setVerifyNotes('');
    setInitNotes('');
    setInitBeforeFile(null);
    setAfterFile(null);
    setBeforeOverrideFile(null);
    setSubmitNotes('');
    setError(null);
    syncQueryParam(queue[nextIdx].queue_id, scope);
  };

  const findNextPendingIndex = (fromIdx: number, list: ReviewQueueItem[]): number => {
    for (let i = fromIdx + 1; i < list.length; i += 1) {
      if (list[i].is_pending) return i;
    }
    for (let i = 0; i < fromIdx; i += 1) {
      if (list[i].is_pending) return i;
    }
    return -1;
  };

  const handlePrevious = () => {
    if (currentIdx > 0) moveToIndex(currentIdx - 1);
  };

  const handleNext = () => {
    if (scope === 'pending') {
      const nextP = findNextPendingIndex(currentIdx, queue);
      if (nextP >= 0 && nextP !== currentIdx) {
        moveToIndex(nextP);
        return;
      }
    }
    if (currentIdx + 1 < queue.length) {
      moveToIndex(currentIdx + 1);
    }
  };

  const handleSkip = () => {
    setSuccess(null);
    const nextIdx =
      scope === 'pending'
        ? findNextPendingIndex(currentIdx, queue)
        : currentIdx + 1 < queue.length
          ? currentIdx + 1
          : -1;
    if (nextIdx >= 0) {
      moveToIndex(nextIdx);
    } else if (queue.length > 1) {
      moveToIndex((currentIdx + 1) % queue.length);
    }
  };

  const handleConfirmDamage = async () => {
    if (!currentItem) return;
    setConfirmingDamage(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<{ damage: ReviewQueueItem['damage'] }>(
        `/damages/${currentItem.damage.id}`,
        {
          method: 'PATCH',
          body: JSON.stringify({ status: 'Verified' }),
        }
      );
      setQueue((prev) =>
        prev.map((item, idx) => {
          if (idx !== currentIdx) return item;
          const updatedDamage = { ...item.damage, ...res.damage };
          const nextState = computeItemStage(updatedDamage.status, item.repair);
          return {
            ...item,
            damage: updatedDamage,
            stage: nextState.stage,
            is_pending: nextState.isPending,
          };
        })
      );
      setSuccess(`${currentItem.damage.damage_code} confirmed as Verified. Ready to initiate repair.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to confirm damage record.');
    } finally {
      setConfirmingDamage(false);
    }
  };

  const handleInitiateRepair = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentItem) return;
    setInitiating(true);
    setError(null);
    setSuccess(null);
    try {
      const form = new FormData();
      form.append('damage_id', String(currentItem.damage.id));
      if (initNotes.trim()) form.append('notes', initNotes.trim());
      if (initAssigneeId) form.append('assigned_to_id', initAssigneeId);
      if (initPriority) form.append('priority', initPriority);
      if (initDueAt) form.append('due_at', new Date(initDueAt).toISOString());
      if (initBeforeFile) form.append('before_image', initBeforeFile);

      const res = await apiRequest<{ repair: RepairRecord; damage: ReviewQueueItem['damage'] }>(
        '/repairs/initiate',
        { method: 'POST', body: form }
      );

      setQueue((prev) =>
        prev.map((item, idx) => {
          if (idx !== currentIdx) return item;
          const updatedDamage = { ...item.damage, ...res.damage };
          const nextState = computeItemStage(updatedDamage.status, res.repair);
          return {
            ...item,
            damage: updatedDamage,
            repair: res.repair,
            stage: nextState.stage,
            is_pending: nextState.isPending,
          };
        })
      );
      setShowInitiateForm(false);
      setShowUploadForm(true);
      setInitNotes('');
      setInitAssigneeId('');
      setInitPriority('Medium');
      setInitDueAt('');
      setInitBeforeFile(null);
      setSuccess(`Repair #${res.repair.id} initiated for ${currentItem.damage.damage_code}.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to initiate repair.');
    } finally {
      setInitiating(false);
    }
  };

  const handleStartWork = async () => {
    if (!currentItem?.repair) return;
    setStartingWork(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<{ repair: RepairRecord; damage: ReviewQueueItem['damage'] }>(
        `/repairs/${currentItem.repair.id}/start`,
        { method: 'POST' }
      );
      setQueue((prev) =>
        prev.map((item, idx) =>
          idx === currentIdx ? { ...item, repair: res.repair, damage: { ...item.damage, ...res.damage } } : item
        )
      );
      setSuccess(`Started maintenance work on ${currentItem.damage.damage_code}.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not mark work in progress.');
    } finally {
      setStartingWork(false);
    }
  };

  const openScheduleEditor = (rep: RepairRecord) => {
    setSchedAssigneeId(rep.assigned_to_id ? String(rep.assigned_to_id) : '');
    setSchedPriority(rep.priority || 'Medium');
    setSchedDueAt(toDatetimeLocalValue(rep.due_at));
    setSchedReason('');
    setShowScheduleEditor(true);
  };

  const handleSaveSchedule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentItem?.repair) return;
    setSavingSchedule(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<{ repair: RepairRecord }>(
        `/repairs/${currentItem.repair.id}/assignment`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            assigned_to_id: schedAssigneeId ? Number(schedAssigneeId) : null,
            priority: schedPriority,
            due_at: schedDueAt ? new Date(schedDueAt).toISOString() : null,
            reason: schedReason.trim() || null,
          }),
        }
      );
      setQueue((prev) =>
        prev.map((item, idx) => (idx === currentIdx ? { ...item, repair: res.repair } : item))
      );
      setShowScheduleEditor(false);
      setSuccess('Task assignment and deadline updated.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to update assignment/deadline.');
    } finally {
      setSavingSchedule(false);
    }
  };

  const handleSubmitCompletion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentItem?.repair || !afterFile) {
      setError('Select an after-repair image.');
      return;
    }
    setSubmitting(true);
    setError(null);
    setSuccess(null);
    try {
      const form = new FormData();
      form.append('after_image', afterFile);
      if (beforeOverrideFile) form.append('before_image', beforeOverrideFile);
      if (submitNotes.trim()) form.append('notes', submitNotes.trim());

      const res = await apiRequest<{ repair: RepairRecord }>(
        `/repairs/${currentItem.repair.id}/submit`,
        { method: 'POST', body: form }
      );

      setQueue((prev) =>
        prev.map((item, idx) => {
          if (idx !== currentIdx) return item;
          const nextState = computeItemStage(item.damage.status, res.repair);
          return {
            ...item,
            repair: res.repair,
            stage: nextState.stage,
            is_pending: nextState.isPending,
          };
        })
      );
      setAfterFile(null);
      setBeforeOverrideFile(null);
      setSubmitNotes('');
      setShowUploadForm(false);
      setSuccess(`Comparison complete: ${res.repair.system_recommendation}.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Repair submission failed.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleVerifyDecision = async (
    decision: 'approve' | 'reject' | 're_inspect',
    allowReopen = false
  ) => {
    if (!currentItem?.repair) return;
    setVerifying(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<{
        repair: RepairRecord;
        damage: ReviewQueueItem['damage'];
      }>(`/repairs/${currentItem.repair.id}/verify`, {
        method: 'POST',
        body: JSON.stringify({
          decision,
          verification_notes: verifyNotes.trim() || null,
          damage_status: decision === 'approve' ? 'Monitoring' : undefined,
          expected_updated_at: currentItem.repair.updated_at,
          allow_reopen: allowReopen,
        }),
      });

      const updatedQueue = queue.map((item, idx) => {
        if (idx !== currentIdx) return item;
        const updatedDamage = { ...item.damage, ...res.damage };
        const nextState = computeItemStage(updatedDamage.status, res.repair);
        return {
          ...item,
          damage: updatedDamage,
          repair: res.repair,
          stage: nextState.stage,
          is_pending: nextState.isPending,
        };
      });

      setQueue(updatedQueue);
      setVerifyNotes('');
      if (decision === 'approve' || decision === 'reject') {
        setSessionDecidedCount((c) => c + 1);
      }

      const actionLabel =
        decision === 'approve'
          ? `${currentItem.damage.damage_code} verified by inspector.`
          : decision === 'reject'
            ? `${currentItem.damage.damage_code} repair rejected.`
            : `${currentItem.damage.damage_code} marked for another inspection.`;
      setSuccess(actionLabel);

      // Automatically advance to next pending record after Verify or Reject
      if (decision === 'approve' || decision === 'reject') {
        const nextPendingIdx = findNextPendingIndex(currentIdx, updatedQueue);
        if (nextPendingIdx >= 0) {
          setCurrentIdx(nextPendingIdx);
          setShowInitiateForm(false);
          setShowUploadForm(false);
          setShowTechnical(false);
          syncQueryParam(updatedQueue[nextPendingIdx].queue_id, scope);
        }
      }
    } catch (err) {
      // Remain on current item on failure and surface exact error
      setError(err instanceof ApiError ? err.message : 'Decision failed to save.');
    } finally {
      setVerifying(false);
    }
  };

  const canInspectorAct = user && ['ADMIN', 'INSPECTOR'].includes(user.role);
  const canInitiateRole = user && ['ADMIN', 'INSPECTOR', 'MAINTENANCE'].includes(user.role);

  const repair = currentItem?.repair || null;
  const damage = currentItem?.damage || null;
  const metrics = repair?.comparison_metrics || null;

  const hasActiveRepair =
    repair !== null &&
    repair.verification_status !== 'Verified by Inspector' &&
    repair.verification_status !== 'Rejected by Inspector';

  const canShowInitiateRepair =
    Boolean(damage) &&
    Boolean(canInitiateRole) &&
    !hasActiveRepair &&
    damage !== null &&
    !['Repaired', 'Monitoring'].includes(damage.status);

  const isCompletedRepair =
    repair !== null &&
    (repair.verification_status === 'Verified by Inspector' ||
      repair.verification_status === 'Rejected by Inspector');

  const queueAllFinished =
    scope === 'pending' && !loading && queue.length > 0 && remainingPending === 0 && !currentItem?.is_pending;

  const beforeImg =
    repair?.before_image_url || damage?.latest_image_url || damage?.latest_annotated_url || null;
  const afterImg = repair?.after_image_url || null;

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      {/* Header + Queue Scope */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
            Sequential Inspection & Verification
          </h1>
          <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
            Review damages, initiate repairs, and verify before/after evidence in one continuous queue.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            aria-label="Queue scope"
            value={scope}
            onChange={(e) => {
              const nextScope = e.target.value as QueueScope;
              setScope(nextScope);
              setSuccess(null);
              syncQueryParam(null, nextScope);
            }}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
          >
            <option value="pending">Pending Reviews</option>
            <option value="completed">Completed Records</option>
            <option value="all">All Records</option>
          </select>

          <Button
            variant="secondary"
            size="sm"
            onClick={() => void loadQueue(scope, null)}
            disabled={loading}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
        </div>
      </div>

      {error && <AlertBanner type="error" message={error} onDismiss={() => setError(null)} />}
      {success && (
        <AlertBanner type="success" message={success} onDismiss={() => setSuccess(null)} />
      )}

      {loading ? (
        <LoadingState label="Loading inspection queue..." />
      ) : queue.length === 0 || queueAllFinished ? (
        <Card className="p-8 text-center space-y-4">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-emerald-500">
            <CheckCircle2 className="h-5 w-5" />
          </div>
          <div className="space-y-1">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              {scope === 'pending'
                ? 'No pending inspector reviews remaining'
                : 'No records match this view'}
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              {sessionDecidedCount > 0
                ? `${sessionDecidedCount} repair decision(s) saved in this session.`
                : 'All active repair verifications and damage confirmations are up to date.'}
            </p>
          </div>
          <div className="flex flex-wrap justify-center gap-2 pt-1">
            {currentIdx > 0 && queue.length > 0 && (
              <Button variant="secondary" size="sm" onClick={handlePrevious}>
                <ChevronLeft className="h-3.5 w-3.5" />
                Review Previous Item
              </Button>
            )}
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setScope('completed');
                syncQueryParam(null, 'completed');
              }}
            >
              View Completed Records
            </Button>
            <Button size="sm" onClick={() => void loadQueue('pending', null)}>
              Check for New Pending Items
            </Button>
          </div>
        </Card>
      ) : (
        currentItem &&
        damage && (
          <div className="space-y-4">
            {/* Sequential Queue Navigation Bar */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-4 py-2.5 text-xs">
              <div className="flex items-center gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handlePrevious}
                  disabled={currentIdx === 0 || verifying || initiating || submitting}
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Previous
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handleNext}
                  disabled={
                    (scope === 'pending'
                      ? findNextPendingIndex(currentIdx, queue) === -1 ||
                        findNextPendingIndex(currentIdx, queue) === currentIdx
                      : currentIdx >= queue.length - 1) ||
                    verifying ||
                    initiating ||
                    submitting
                  }
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" />
                </Button>
              </div>

              <div className="flex items-center gap-4 text-[var(--text-secondary)] tabular-nums">
                <span className="font-medium text-[var(--text-primary)]">
                  {currentIdx + 1} of {queue.length}
                </span>
                <span>Remaining pending: {remainingPending}</span>
              </div>
            </div>

            {/* Minimal Focused Review Card */}
            <Card className="p-5 space-y-5">
              {/* 1. Damage ID, Type, Location & Status */}
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      to={`/damages/${damage.id}`}
                      className="font-mono text-base font-semibold hover:underline"
                    >
                      {damage.damage_code}
                    </Link>
                    <span className="text-sm text-[var(--text-secondary)]">
                      · {damage.damage_type}
                    </span>
                    <SeverityBadge severity={damage.effective_severity} />
                  </div>
                  <div className="mt-1 text-xs text-[var(--text-secondary)]">
                    {damage.road_name || `${damage.latitude.toFixed(5)}, ${damage.longitude.toFixed(5)}`}
                    {damage.ward_or_zone ? ` · ${damage.ward_or_zone}` : ''}
                    {repair ? ` · Repair #${repair.id}` : ''}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <StatusBadge status={repair ? repair.verification_status : damage.status} />
                </div>
              </div>

              {/* Direct Location, Affected Road Map & Inline Editor */}
              <LocationMapSection
                damage={damage}
                canEdit={Boolean(canInspectorAct)}
                onUpdated={(updatedDmg) => {
                  setQueue((prev) =>
                    prev.map((item, idx) =>
                      idx === currentIdx
                        ? { ...item, damage: { ...item.damage, ...updatedDmg } }
                        : item
                    )
                  );
                }}
              />

              {/* Task Assignment & Deadline Strip */}
              {repair && (
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3.5 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex flex-wrap items-center gap-2">
                      <Clock className="h-3.5 w-3.5 text-[var(--text-secondary)]" />
                      <StatusBadge status={repair.deadline_status || repair.repair_status} />
                      <span className="text-[var(--text-secondary)]">
                        Priority: <strong className="text-[var(--text-primary)]">{repair.priority || 'Medium'}</strong>
                      </span>
                      <span className="text-[var(--text-secondary)]">
                        Assignee: <strong className="text-[var(--text-primary)]">{repair.assigned_to_name || 'Unassigned'}</strong>
                      </span>
                      {repair.due_at && (
                        <span className="text-[var(--text-muted)] tabular-nums">
                          Due {new Date(repair.due_at).toLocaleString()}
                        </span>
                      )}
                      {(() => {
                        const delta = formatDeadlineDelta(repair.remaining_seconds, repair.deadline_status);
                        if (!delta) return null;
                        return (
                          <span
                            className={`font-medium tabular-nums ${
                              repair.is_overdue
                                ? 'text-red-500'
                                : repair.deadline_status === 'Due Soon'
                                  ? 'text-amber-500'
                                  : 'text-[var(--text-secondary)]'
                            }`}
                          >
                            · {delta}
                          </span>
                        );
                      })()}
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      {canInitiateRole && repair.repair_status === 'Initiated' && (
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          onClick={() => void handleStartWork()}
                          disabled={startingWork}
                        >
                          <Play className="h-3 w-3" />
                          {startingWork ? 'Starting...' : 'Start Work'}
                        </Button>
                      )}
                      {canInspectorAct && !isCompletedRepair && (
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          onClick={() =>
                            showScheduleEditor
                              ? setShowScheduleEditor(false)
                              : openScheduleEditor(repair)
                          }
                        >
                          {showScheduleEditor ? 'Close schedule' : 'Assign / Deadline'}
                        </Button>
                      )}
                    </div>
                  </div>

                  {showScheduleEditor && canInspectorAct && (
                    <form
                      onSubmit={handleSaveSchedule}
                      className="grid grid-cols-1 gap-2 border-t border-[var(--border-subtle)] pt-3 text-xs sm:grid-cols-4"
                    >
                      <select
                        value={schedAssigneeId}
                        onChange={(e) => setSchedAssigneeId(e.target.value)}
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 outline-none"
                      >
                        <option value="">Unassigned</option>
                        {assignees.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.name} ({u.role})
                          </option>
                        ))}
                      </select>
                      <select
                        value={schedPriority}
                        onChange={(e) => setSchedPriority(e.target.value)}
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 outline-none"
                      >
                        {['Low', 'Medium', 'High', 'Critical'].map((p) => (
                          <option key={p} value={p}>
                            Priority: {p}
                          </option>
                        ))}
                      </select>
                      <input
                        type="datetime-local"
                        value={schedDueAt}
                        onChange={(e) => setSchedDueAt(e.target.value)}
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 outline-none"
                      />
                      <div className="flex gap-1.5">
                        <input
                          type="text"
                          value={schedReason}
                          onChange={(e) => setSchedReason(e.target.value)}
                          placeholder="Reason (required if revising due date)"
                          className="flex-1 min-w-0 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 outline-none"
                        />
                        <Button type="submit" size="sm" disabled={savingSchedule}>
                          {savingSchedule ? '...' : 'Save'}
                        </Button>
                      </div>
                    </form>
                  )}
                </div>
              )}

              {/* 2. Before / After Images */}
              {(beforeImg || afterImg) && (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <div className="text-[11px] font-medium text-[var(--text-secondary)]">
                      {repair ? 'Before Repair' : 'Observed Defect'}
                    </div>
                    <div className="flex h-56 items-center justify-center overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)]">
                      {beforeImg ? (
                        <img
                          src={beforeImg}
                          alt="Before repair"
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <span className="text-xs text-[var(--text-muted)]">No baseline image</span>
                      )}
                    </div>
                  </div>

                  <div className="space-y-1">
                    <div className="text-[11px] font-medium text-[var(--text-secondary)]">
                      After Repair
                    </div>
                    <div className="flex h-56 items-center justify-center overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)]">
                      {afterImg ? (
                        <img
                          src={afterImg}
                          alt="After repair"
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <span className="text-xs text-[var(--text-muted)]">
                          {repair ? 'Awaiting after-repair image' : 'Repair not yet initiated'}
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* 3. Automated Assessment (only when repair comparison exists) */}
              {metrics && (
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-4 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-[var(--text-secondary)]">
                      Automated Assessment
                    </span>
                    <StatusBadge status={metrics.system_recommendation} />
                  </div>
                  <p className="text-xs leading-relaxed text-[var(--text-primary)]">
                    {metrics.rationale}
                  </p>
                  {(metrics.patch_warning ||
                    (metrics.suitability_warnings && metrics.suitability_warnings.length > 0)) && (
                    <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-500">
                      {metrics.patch_warning || metrics.suitability_warnings?.join(' ')}
                    </div>
                  )}
                </div>
              )}

              {/* 4A. Damage Confirmation + Inline Initiate Repair */}
              {!hasActiveRepair && (
                <div className="border-t border-[var(--border-subtle)] pt-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs text-[var(--text-secondary)]">
                      {damage.status === 'Reported'
                        ? 'This reported defect is awaiting inspector confirmation.'
                        : damage.status === 'Verified' || damage.status === 'Recurring'
                          ? 'Defect confirmed and eligible for repair initiation.'
                          : `Current status: ${damage.status}`}
                    </span>

                    <div className="flex flex-wrap items-center gap-2">
                      {canInspectorAct && damage.status === 'Reported' && (
                        <Button
                          size="sm"
                          onClick={handleConfirmDamage}
                          disabled={confirmingDamage}
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          {confirmingDamage ? 'Confirming...' : 'Confirm Damage'}
                        </Button>
                      )}
                      {canShowInitiateRepair && (
                        <Button
                          variant={damage.status === 'Reported' ? 'secondary' : 'primary'}
                          size="sm"
                          onClick={() => setShowInitiateForm((v) => !v)}
                        >
                          <Wrench className="h-3.5 w-3.5" />
                          Initiate Repair
                        </Button>
                      )}
                      <Button variant="ghost" size="sm" onClick={handleSkip}>
                        <SkipForward className="h-3.5 w-3.5" />
                        Skip for now
                      </Button>
                    </div>
                  </div>

                  {showInitiateForm && canShowInitiateRepair && (
                    <form
                      onSubmit={handleInitiateRepair}
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3.5 space-y-3"
                    >
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-[var(--text-primary)]">
                          Initiate Repair for <span className="font-mono">{damage.damage_code}</span>
                        </span>
                        <button
                          type="button"
                          onClick={() => setShowInitiateForm(false)}
                          className="text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
                        >
                          Cancel
                        </button>
                      </div>
                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                        <input
                          type="text"
                          value={initNotes}
                          onChange={(e) => setInitNotes(e.target.value)}
                          placeholder="Repair work order / instructions..."
                          className="sm:col-span-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none"
                        />
                        <label className="flex items-center gap-2 rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs cursor-pointer truncate">
                          <Upload className="h-3.5 w-3.5 shrink-0" />
                          <span className="truncate">
                            {initBeforeFile ? initBeforeFile.name : 'Before image (optional)'}
                          </span>
                          <input
                            type="file"
                            accept=".jpg,.jpeg,.png,.webp"
                            className="hidden"
                            onChange={(e) => setInitBeforeFile(e.target.files?.[0] || null)}
                          />
                        </label>
                      </div>
                      {canInspectorAct && (
                        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                          <select
                            value={initAssigneeId}
                            onChange={(e) => setInitAssigneeId(e.target.value)}
                            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none"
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
                            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none"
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
                            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none"
                          />
                        </div>
                      )}
                      <div className="flex justify-end">
                        <Button type="submit" size="sm" disabled={initiating}>
                          {initiating ? 'Saving Repair...' : 'Save & Start Repair'}
                        </Button>
                      </div>
                    </form>
                  )}
                </div>
              )}

              {/* 4B. Record Repair Completion (when initiated/in-progress OR re-upload) */}
              {repair && (repair.repair_status !== 'Completed' || showUploadForm) && (
                <form
                  onSubmit={handleSubmitCompletion}
                  className="border-t border-[var(--border-subtle)] pt-4 space-y-3"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-[var(--text-primary)]">
                      Record Repair Completion
                    </span>
                    <div className="flex items-center gap-2">
                      {repair.repair_status === 'Completed' ? (
                        <button
                          type="button"
                          onClick={() => setShowUploadForm(false)}
                          className="text-xs text-[var(--text-muted)] cursor-pointer"
                        >
                          Cancel
                        </button>
                      ) : (
                        <Button type="button" variant="ghost" size="sm" onClick={handleSkip}>
                          <SkipForward className="h-3.5 w-3.5" />
                          Skip for now
                        </Button>
                      )}
                    </div>
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <label className="flex items-center gap-2 rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs cursor-pointer">
                      <Upload className="h-3.5 w-3.5 shrink-0" />
                      <span className="truncate">
                        {afterFile ? afterFile.name : 'Select after-repair image *'}
                      </span>
                      <input
                        type="file"
                        accept=".jpg,.jpeg,.png,.webp"
                        className="hidden"
                        onChange={(e) => setAfterFile(e.target.files?.[0] || null)}
                      />
                    </label>
                    <label className="flex items-center gap-2 rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs cursor-pointer">
                      <Upload className="h-3.5 w-3.5 shrink-0" />
                      <span className="truncate">
                        {beforeOverrideFile ? beforeOverrideFile.name : 'Replace before (optional)'}
                      </span>
                      <input
                        type="file"
                        accept=".jpg,.jpeg,.png,.webp"
                        className="hidden"
                        onChange={(e) => setBeforeOverrideFile(e.target.files?.[0] || null)}
                      />
                    </label>
                  </div>
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <input
                      type="text"
                      value={submitNotes}
                      onChange={(e) => setSubmitNotes(e.target.value)}
                      placeholder="Repair completion notes (optional)..."
                      className="flex-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
                    />
                    <Button type="submit" size="sm" disabled={submitting || !afterFile}>
                      {submitting ? 'Comparing...' : 'Submit & Compare'}
                    </Button>
                  </div>
                </form>
              )}

              {/* 4C. One-Click Inspector Decisions */}
              {repair && repair.repair_status === 'Completed' && (
                <div className="border-t border-[var(--border-subtle)] pt-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-[var(--text-primary)]">
                      Inspector Decision
                    </span>
                    <div className="flex items-center gap-3 text-[11px] text-[var(--text-muted)]">
                      {repair.reviewer_name && (
                        <span>
                          Reviewed by {repair.reviewer_name}
                        </span>
                      )}
                      {!showUploadForm && (
                        <button
                          type="button"
                          onClick={() => setShowUploadForm(true)}
                          className="hover:text-[var(--text-primary)] cursor-pointer underline"
                        >
                          Re-upload images
                        </button>
                      )}
                    </div>
                  </div>

                  {canInspectorAct && !isCompletedRepair && (
                    <>
                      <input
                        type="text"
                        value={verifyNotes}
                        onChange={(e) => setVerifyNotes(e.target.value)}
                        placeholder="Optional inspection remarks..."
                        className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
                      />
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          size="sm"
                          onClick={() => void handleVerifyDecision('approve')}
                          disabled={verifying}
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Verify repair
                        </Button>
                        <Button
                          variant="danger"
                          size="sm"
                          onClick={() => void handleVerifyDecision('reject')}
                          disabled={verifying}
                        >
                          <XCircle className="h-3.5 w-3.5" />
                          Reject repair
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={handleSkip}
                          disabled={verifying}
                        >
                          <SkipForward className="h-3.5 w-3.5" />
                          Skip for now
                        </Button>
                      </div>
                    </>
                  )}

                  {isCompletedRepair && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3.5 py-2.5 text-xs">
                      <span>
                        Saved decision: <strong>{repair.verification_status}</strong>
                        {repair.verification_notes ? ` — "${repair.verification_notes}"` : ''}
                      </span>
                      {canInspectorAct && (
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => void handleVerifyDecision('re_inspect', true)}
                          disabled={verifying}
                        >
                          <RefreshCw className="h-3 w-3" />
                          Reopen Review
                        </Button>
                      )}
                    </div>
                  )}
                </div>
              )}

              {/* 5. Collapsed Technical Evidence Section */}
              {metrics && (
                <div className="border-t border-[var(--border-subtle)] pt-3">
                  <button
                    type="button"
                    onClick={() => setShowTechnical((v) => !v)}
                    className="flex w-full items-center justify-between text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                  >
                    <span>Technical Evidence</span>
                    {showTechnical ? (
                      <ChevronUp className="h-4 w-4" />
                    ) : (
                      <ChevronDown className="h-4 w-4" />
                    )}
                  </button>

                  {showTechnical && (
                    <div className="mt-4 space-y-4">
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                        {repair?.before_annotated_url && (
                          <div className="space-y-1">
                            <div className="text-[11px] text-[var(--text-muted)]">Before Mask</div>
                            <img
                              src={repair.before_annotated_url}
                              alt="Before mask"
                              className="h-36 w-full rounded-lg border border-[var(--border-subtle)] object-cover"
                            />
                          </div>
                        )}
                        {repair?.after_annotated_url && (
                          <div className="space-y-1">
                            <div className="text-[11px] text-[var(--text-muted)]">After Masks</div>
                            <img
                              src={repair.after_annotated_url}
                              alt="After masks"
                              className="h-36 w-full rounded-lg border border-[var(--border-subtle)] object-cover"
                            />
                          </div>
                        )}
                        {repair?.diff_image_url && (
                          <div className="space-y-1">
                            <div className="text-[11px] text-[var(--text-muted)]">
                              Difference Map
                            </div>
                            <img
                              src={repair.diff_image_url}
                              alt="Difference map"
                              className="h-36 w-full rounded-lg border border-[var(--border-subtle)] object-cover"
                            />
                          </div>
                        )}
                      </div>

                      {metrics.target_mask_metrics && (
                        <div className="grid grid-cols-2 gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3 text-xs sm:grid-cols-4">
                          <div>
                            <div className="text-[10px] text-[var(--text-muted)]">
                              Before Mask ({metrics.normalization_resolution || 'norm'})
                            </div>
                            <div className="font-semibold tabular-nums">
                              {metrics.target_mask_metrics.before_mask_area_px.toLocaleString()} px
                            </div>
                          </div>
                          <div>
                            <div className="text-[10px] text-[var(--text-muted)]">
                              Matched After Mask
                            </div>
                            <div className="font-semibold tabular-nums">
                              {metrics.target_mask_metrics.after_mask_area_px.toLocaleString()} px
                            </div>
                          </div>
                          <div>
                            <div className="text-[10px] text-[var(--text-muted)]">Confidence</div>
                            <div className="font-semibold tabular-nums">
                              {metrics.target_mask_metrics.before_confidence !== null
                                ? `${Math.round(metrics.target_mask_metrics.before_confidence * 100)}%`
                                : 'N/A'}
                              {' → '}
                              {metrics.target_mask_metrics.after_confidence !== null
                                ? `${Math.round(metrics.target_mask_metrics.after_confidence * 100)}%`
                                : 'N/A'}
                            </div>
                          </div>
                          <div>
                            <div className="text-[10px] text-[var(--text-muted)]">Alignment</div>
                            <div className="font-medium">
                              {metrics.alignment_quality} ({metrics.alignment_inliers ?? 0} inliers)
                            </div>
                          </div>
                          <div>
                            <div className="text-[10px] text-[var(--text-muted)]">ROI SSIM</div>
                            <div className="font-semibold tabular-nums">
                              {metrics.roi_ssim_score ?? metrics.ssim_score}
                            </div>
                          </div>
                          <div>
                            <div className="text-[10px] text-[var(--text-muted)]">
                              Histogram Corr
                            </div>
                            <div className="font-semibold tabular-nums">
                              {metrics.histogram_correlation}
                            </div>
                          </div>
                          <div>
                            <div className="text-[10px] text-[var(--text-muted)]">
                              Cavity Visual Change
                            </div>
                            <div className="font-semibold tabular-nums">
                              {metrics.cavity_changed_percent ?? metrics.roi_changed_area_percent}%
                            </div>
                          </div>
                          <div>
                            <div className="text-[10px] text-[var(--text-muted)]">
                              Unrelated Ignored
                            </div>
                            <div className="font-semibold tabular-nums">
                              {metrics.target_mask_metrics.unrelated_before_ignored} /{' '}
                              {metrics.target_mask_metrics.unrelated_after_ignored}
                            </div>
                          </div>
                        </div>
                      )}

                      {metrics.candidate_detections && metrics.candidate_detections.length > 0 && (
                        <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)] p-3">
                          <table className="w-full text-left text-[11px]">
                            <thead>
                              <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                                <th className="pb-1.5 font-medium">Candidate</th>
                                <th className="pb-1.5 font-medium">Role</th>
                                <th className="pb-1.5 font-medium">Area</th>
                                <th className="pb-1.5 font-medium">IoU</th>
                                <th className="pb-1.5 font-medium">Note</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[var(--border-subtle)]">
                              {metrics.candidate_detections.map((c) => (
                                <tr key={c.index}>
                                  <td className="py-1.5 font-medium">
                                    #{c.index + 1} ({Math.round((c.confidence || 0) * 100)}%)
                                  </td>
                                  <td className="py-1.5 capitalize">
                                    {c.role.replace(/_/g, ' ')}
                                  </td>
                                  <td className="py-1.5 tabular-nums">
                                    {c.area_px.toLocaleString()} px
                                  </td>
                                  <td className="py-1.5 tabular-nums">{c.mask_iou.toFixed(2)}</td>
                                  <td className="py-1.5 text-[var(--text-secondary)]">{c.note}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}

                      {metrics.evidence_summary && metrics.evidence_summary.length > 0 && (
                        <ul className="list-disc pl-4 space-y-1 text-[11px] text-[var(--text-secondary)]">
                          {metrics.evidence_summary.map((item, idx) => (
                            <li key={idx}>{item}</li>
                          ))}
                        </ul>
                      )}

                      {repair?.deadline_history && repair.deadline_history.length > 0 && (
                        <div className="space-y-1.5 border-t border-[var(--border-subtle)] pt-3">
                          <div className="text-[11px] font-medium text-[var(--text-secondary)]">
                            Deadline & Assignment Audit History
                          </div>
                          {repair.deadline_history.map((dh) => (
                            <div
                              key={dh.id}
                              className="text-[11px] text-[var(--text-muted)] flex flex-wrap justify-between gap-2"
                            >
                              <span>
                                {dh.changed_by_name}: Priority {dh.new_priority || 'Medium'}
                                {dh.new_assigned_to_name ? ` → ${dh.new_assigned_to_name}` : ''}
                                {dh.new_due_at
                                  ? ` (Due ${new Date(dh.new_due_at).toLocaleString()})`
                                  : ''}
                                {dh.reason ? ` · ${dh.reason}` : ''}
                              </span>
                              {dh.changed_at && (
                                <span>{new Date(dh.changed_at).toLocaleString()}</span>
                              )}
                            </div>
                          ))}
                        </div>
                      )}

                      <p className="text-[11px] text-[var(--text-muted)]">
                        {metrics.verification_disclaimer}
                      </p>
                    </div>
                  )}
                </div>
              )}
            </Card>
          </div>
        )
      )}
    </div>
  );
}
