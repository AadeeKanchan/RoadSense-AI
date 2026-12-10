import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertCircle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Crosshair,
  Eye,
  Film,
  GitMerge,
  Layers,
  Loader2,
  MapPin,
  Play,
  PlusCircle,
  RefreshCw,
  SkipForward,
  Sparkles,
  Trash2,
  Upload,
  XCircle,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import {
  apiRequest,
  apiUploadWithProgress,
  ApiError,
  withMediaToken,
} from '../services/api';
import { ConfirmModal } from './ui/ConfirmModal';
import {
  AlertBanner,
  Button,
  Card,
  EmptyState,
  LoadingState,
  SeverityBadge,
  StatusBadge,
} from './ui/Primitives';
import type {
  MatchCandidate,
  ModelStatus,
  SeverityLevel,
  VideoConfig,
  VideoDamageCandidate,
  VideoInspection,
} from '../types';

const SEVERITIES: SeverityLevel[] = ['Low', 'Moderate', 'High', 'Critical'];
const BASE_CATEGORIES = [
  'Pothole',
  'Longitudinal Crack',
  'Transverse Crack',
  'Alligator Cracking',
  'Edge Cracking',
  'Surface Deterioration',
  'Rutting',
];

type QueueTab = 'pending' | 'auto_accepted' | 'reviewed';

function formatSec(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = (sec % 60).toFixed(1).padStart(4, '0');
  return `${String(m).padStart(2, '0')}:${s}`;
}

export function VideoInspectionSection({
  modelStatus,
  selectedModel,
  confidence,
}: {
  modelStatus: ModelStatus | null;
  selectedModel: string;
  confidence: number;
}) {
  const { user } = useAuth();
  const canConfirm = user?.role === 'ADMIN' || user?.role === 'INSPECTOR';

  const videoPlayerRef = useRef<HTMLVideoElement | null>(null);
  const videoContainerRef = useRef<HTMLDivElement | null>(null);

  const [config, setConfig] = useState<VideoConfig | null>(null);
  const [videos, setVideos] = useState<VideoInspection[]>([]);
  const [selectedVideo, setSelectedVideo] = useState<VideoInspection | null>(null);
  const [loadingList, setLoadingList] = useState(true);

  // Upload form state
  const [videoFile, setVideoFile] = useState<File | null>(null);
  const [gpxFile, setGpxFile] = useState<File | null>(null);
  const [sampleInterval, setSampleInterval] = useState<string>('1.0');
  const [autoInspectOnUpload, setAutoInspectOnUpload] = useState(false);
  const [recordingStartLocal, setRecordingStartLocal] = useState('');
  const [showGeoOptions, setShowGeoOptions] = useState(false);
  const [manualLat, setManualLat] = useState('');
  const [manualLon, setManualLon] = useState('');
  const [manualAcc, setManualAcc] = useState<number | null>(null);
  const [manualRoad, setManualRoad] = useState('');
  const [manualZone, setManualZone] = useState('');
  const [notes, setNotes] = useState('');
  const [locating, setLocating] = useState(false);

  const [uploading, setUploading] = useState(false);
  const [uploadPct, setUploadPct] = useState(0);
  const [autoInspectBusy, setAutoInspectBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Sequential candidate inspector state
  const [showTechEvidence, setShowTechEvidence] = useState(false);
  const [videoViewMode, setVideoViewMode] = useState<'annotated' | 'original'>('annotated');
  const [queueTab, setQueueTab] = useState<QueueTab>('pending');
  const [cursorIndex, setCursorIndex] = useState(0);
  const [frameViewMode, setFrameViewMode] = useState<'annotated' | 'original'>('annotated');
  const [selectedFrameCursor, setSelectedFrameCursor] = useState(0);

  // Editable candidate review fields
  const [candCategory, setCandCategory] = useState('Pothole');
  const [candSeverity, setCandSeverity] = useState<SeverityLevel>('Moderate');
  const [candNotes, setCandNotes] = useState('');
  const [candLat, setCandLat] = useState('');
  const [candLon, setCandLon] = useState('');
  const [candRoad, setCandRoad] = useState('');
  const [candZone, setCandZone] = useState('');
  const [matchList, setMatchList] = useState<MatchCandidate[] | null>(null);
  const [mergeId, setMergeId] = useState<number | null>(null);
  const [matchingBusy, setMatchingBusy] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

  const loadVideosAndConfig = useCallback(async (keepSelectedId?: number) => {
    try {
      const [cfgRes, listRes] = await Promise.all([
        apiRequest<VideoConfig>('/videos/config'),
        apiRequest<{ videos: VideoInspection[] }>('/videos'),
      ]);
      setConfig(cfgRes);
      setVideos(listRes.videos);
      const targetId = keepSelectedId ?? listRes.videos[0]?.id;
      if (targetId) {
        const detail = await apiRequest<{ video: VideoInspection }>(`/videos/${targetId}`);
        setSelectedVideo(detail.video);
      } else {
        setSelectedVideo(null);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load video inspections.');
    } finally {
      setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    void loadVideosAndConfig();
  }, [loadVideosAndConfig]);

  // Poll live status while selected video is Uploaded / Queued / Processing
  useEffect(() => {
    if (!selectedVideo) return;
    if (!['Uploaded', 'Queued', 'Processing'].includes(selectedVideo.status)) return;

    const timer = window.setInterval(async () => {
      try {
        const detail = await apiRequest<{ video: VideoInspection }>(`/videos/${selectedVideo.id}`);
        setSelectedVideo(detail.video);
        setVideos((prev) =>
          prev.map((v) => (v.id === detail.video.id ? detail.video : v))
        );
      } catch {
        // ignore transient poll hiccup
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [selectedVideo?.id, selectedVideo?.status]);

  const handleSelectVideo = async (id: number, resetQueue = true) => {
    setError(null);
    try {
      const detail = await apiRequest<{ video: VideoInspection }>(`/videos/${id}`);
      setSelectedVideo(detail.video);
      setVideoViewMode(detail.video.has_annotated_video ? 'annotated' : 'original');
      setShowTechEvidence(false);
      if (resetQueue) {
        setQueueTab('pending');
        setCursorIndex(0);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load video details.');
    }
  };

  // Bucket candidates cleanly into sequential review queues vs reviewed archive
  const { pendingCandidates, autoAcceptedCandidates, reviewedCandidates } = useMemo(() => {
    const all = selectedVideo?.candidates ?? [];
    const pending: VideoDamageCandidate[] = [];
    const autoAccepted: VideoDamageCandidate[] = [];
    const reviewed: VideoDamageCandidate[] = [];

    for (const c of all) {
      if (c.status === 'Pending Review' || c.status === 'Needs Manual Review') {
        pending.push(c);
      } else if (c.status === 'Automatically Accepted') {
        autoAccepted.push(c);
      } else {
        reviewed.push(c);
      }
    }
    return {
      pendingCandidates: pending,
      autoAcceptedCandidates: autoAccepted,
      reviewedCandidates: reviewed,
    };
  }, [selectedVideo?.candidates]);

  const activeQueue = useMemo(() => {
    if (queueTab === 'pending') return pendingCandidates;
    if (queueTab === 'auto_accepted') return autoAcceptedCandidates;
    return [];
  }, [queueTab, pendingCandidates, autoAcceptedCandidates]);

  const safeCursor = activeQueue.length > 0 ? Math.min(cursorIndex, activeQueue.length - 1) : 0;
  const activeCandidate = activeQueue[safeCursor] ?? null;

  // Populate editable review form whenever the active sequential candidate changes
  useEffect(() => {
    if (!activeCandidate) return;
    setCandCategory(activeCandidate.reviewed_damage_type || activeCandidate.damage_type);
    setCandSeverity(activeCandidate.reviewed_severity || activeCandidate.predicted_severity);
    setCandNotes(activeCandidate.review_notes || '');
    setCandLat(
      activeCandidate.latitude !== null ? String(activeCandidate.latitude) : manualLat
    );
    setCandLon(
      activeCandidate.longitude !== null ? String(activeCandidate.longitude) : manualLon
    );
    setCandRoad(selectedVideo?.manual_road_name || '');
    setCandZone(selectedVideo?.manual_ward_or_zone || '');
    setSelectedFrameCursor(0);
    setMatchList(null);
    setMergeId(null);
  }, [activeCandidate?.id, selectedVideo?.id]);

  const categoryOptions = useMemo(() => {
    const set = new Set(BASE_CATEGORIES);
    if (activeCandidate?.damage_type) set.add(activeCandidate.damage_type);
    return Array.from(set);
  }, [activeCandidate?.damage_type]);

  const handleVideoPick = (picked: File | null) => {
    setError(null);
    setSuccessMsg(null);
    if (!picked) {
      setVideoFile(null);
      return;
    }
    const ext = picked.name.split('.').pop()?.toLowerCase() || '';
    const allowed = config?.allowed_formats || ['mp4', 'mov', 'webm'];
    if (!allowed.includes(ext)) {
      setError(`Unsupported format '.${ext}'. Upload MP4, MOV, or WebM.`);
      return;
    }
    const maxMb = config?.max_upload_mb || 150;
    if (picked.size > maxMb * 1024 * 1024) {
      setError(`Video file exceeds the configured ${maxMb} MB maximum size.`);
      return;
    }
    if (picked.size === 0) {
      setError('Selected video file is empty.');
      return;
    }
    setVideoFile(picked);
  };

  const handleBrowserLocation = (forCandidate: boolean) => {
    if (!navigator.geolocation) {
      setError('Geolocation is not supported in this browser.');
      return;
    }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const lat = pos.coords.latitude.toFixed(6);
        const lon = pos.coords.longitude.toFixed(6);
        if (forCandidate) {
          setCandLat(lat);
          setCandLon(lon);
        } else {
          setManualLat(lat);
          setManualLon(lon);
          setManualAcc(Math.round(pos.coords.accuracy));
        }
        setLocating(false);
      },
      (geoErr) => {
        setError(`Could not retrieve GPS location: ${geoErr.message}`);
        setLocating(false);
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 0 }
    );
  };

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!videoFile) {
      setError('Select an MP4, MOV, or WebM road video first.');
      return;
    }
    setError(null);
    setSuccessMsg(null);
    setUploading(true);
    setUploadPct(0);

    try {
      const form = new FormData();
      form.append('video', videoFile);
      form.append('sample_interval_seconds', sampleInterval);
      if (autoInspectOnUpload) form.append('auto_inspect', '1');
      if (selectedModel) form.append('model_name', selectedModel);
      form.append('confidence', String(confidence));
      if (gpxFile) form.append('gpx', gpxFile);
      if (recordingStartLocal) {
        form.append('recording_start_time', new Date(recordingStartLocal).toISOString());
      }
      if (manualLat && manualLon) {
        form.append('latitude', manualLat);
        form.append('longitude', manualLon);
        if (manualAcc !== null) form.append('gps_accuracy_meters', String(manualAcc));
      }
      if (manualRoad.trim()) form.append('road_name', manualRoad.trim());
      if (manualZone.trim()) form.append('ward_or_zone', manualZone.trim());
      if (notes.trim()) form.append('notes', notes.trim());

      const res = await apiUploadWithProgress<{
        video: VideoInspection;
        gps_sync?: { status: string; message: string | null };
        duplicate_prevented?: boolean;
        message?: string;
      }>('/videos/upload', form, (pct) => setUploadPct(pct));

      setVideoFile(null);
      setGpxFile(null);
      if (res.duplicate_prevented && res.message) {
        setSuccessMsg(res.message);
      } else {
        const syncWarn =
          res.gps_sync?.status === 'timestamp_mismatch' && res.gps_sync.message
            ? ` (${res.gps_sync.message})`
            : '';
        setSuccessMsg(`Video ${res.video.video_code} uploaded and queued for processing.${syncWarn}`);
      }
      setQueueTab('pending');
      setCursorIndex(0);
      await loadVideosAndConfig(res.video.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Video upload failed.');
    } finally {
      setUploading(false);
    }
  };

  const handleRunAutomaticInspection = async () => {
    if (!selectedVideo) return;
    setError(null);
    setSuccessMsg(null);
    setAutoInspectBusy(true);
    try {
      const res = await apiRequest<{
        video: VideoInspection;
        auto_inspection_summary: {
          automatically_accepted: number;
          needs_manual_review: number;
          automatically_rejected: number;
        };
      }>(`/videos/${selectedVideo.id}/auto-inspect`, { method: 'POST' });
      setSelectedVideo(res.video);
      setVideos((prev) => prev.map((v) => (v.id === res.video.id ? res.video : v)));
      const s = res.auto_inspection_summary;
      setSuccessMsg(
        `Automatic inspection complete: ${s.automatically_accepted} auto-accepted, ${s.needs_manual_review} needing review, ${s.automatically_rejected} rejected.`
      );
      setQueueTab(s.needs_manual_review > 0 ? 'pending' : 'auto_accepted');
      setCursorIndex(0);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Automatic inspection failed.');
    } finally {
      setAutoInspectBusy(false);
    }
  };

  const handleRetry = async () => {
    if (!selectedVideo) return;
    setError(null);
    try {
      await apiRequest(`/videos/${selectedVideo.id}/retry`, { method: 'POST' });
      await handleSelectVideo(selectedVideo.id, false);
      setSuccessMsg(`Resumed processing for ${selectedVideo.video_code}.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not retry processing.');
    }
  };

  const handleDelete = async () => {
    if (!selectedVideo) return;
    setConfirmDeleteOpen(false);
    try {
      await apiRequest(`/videos/${selectedVideo.id}`, { method: 'DELETE' });
      setSuccessMsg(`Deleted ${selectedVideo.video_code} and its extracted frames.`);
      await loadVideosAndConfig();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to delete video.');
    }
  };

  const seekVideoTo = (timestampSeconds: number) => {
    const el = videoPlayerRef.current;
    if (!el) return;
    try {
      el.currentTime = Math.max(0, timestampSeconds);
      void el.play().catch(() => {});
      videoContainerRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } catch {
      // ignore seek errors before metadata loads
    }
  };

  const handleCheckCandidateMatches = async () => {
    if (!activeCandidate) return;
    const latNum = Number(candLat);
    const lonNum = Number(candLon);
    if (Number.isNaN(latNum) || Number.isNaN(lonNum) || !candLat || !candLon) {
      setError('Enter or detect coordinates before checking nearby damage records.');
      return;
    }
    setMatchingBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ candidates: MatchCandidate[] }>(
        `/videos/candidates/${activeCandidate.id}/match`,
        {
          method: 'POST',
          body: JSON.stringify({ latitude: latNum, longitude: lonNum }),
        }
      );
      setMatchList(res.candidates);
      const top = res.candidates.find((c) => c.recommended_match);
      setMergeId(top ? top.damage_id : null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to search nearby matches.');
    } finally {
      setMatchingBusy(false);
    }
  };

  const handleConfirmCandidate = async () => {
    if (!activeCandidate || !selectedVideo) return;
    const latNum = Number(candLat);
    const lonNum = Number(candLon);
    if (!candLat || !candLon || Number.isNaN(latNum) || Number.isNaN(lonNum)) {
      setError('Valid GPS coordinates are required before confirming a permanent damage record.');
      return;
    }
    setActionBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ damage: { damage_code: string } }>(
        `/videos/candidates/${activeCandidate.id}/confirm`,
        {
          method: 'POST',
          body: JSON.stringify({
            latitude: latNum,
            longitude: lonNum,
            road_name: candRoad,
            ward_or_zone: candZone,
            damage_type: candCategory,
            reviewed_severity: candSeverity,
            notes: candNotes,
            merge_damage_id: mergeId,
            allow_override: true,
          }),
        }
      );
      setSuccessMsg(
        `Saved: ${activeCandidate.candidate_code} confirmed as ${res.damage.damage_code}.`
      );
      await handleSelectVideo(selectedVideo.id, false);
      setCursorIndex((idx) => Math.max(0, Math.min(idx, activeQueue.length - 2)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not confirm candidate.');
    } finally {
      setActionBusy(false);
    }
  };

  const handleRejectCandidate = async () => {
    if (!activeCandidate || !selectedVideo) return;
    setActionBusy(true);
    setError(null);
    try {
      await apiRequest(`/videos/candidates/${activeCandidate.id}/reject`, {
        method: 'POST',
        body: JSON.stringify({
          review_notes: candNotes.trim() || 'Rejected as false detection by inspector.',
        }),
      });
      setSuccessMsg(`Saved: ${activeCandidate.candidate_code} marked as Rejected.`);
      await handleSelectVideo(selectedVideo.id, false);
      setCursorIndex((idx) => Math.max(0, Math.min(idx, activeQueue.length - 2)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not reject candidate.');
    } finally {
      setActionBusy(false);
    }
  };

  const handleSkipCandidate = () => {
    if (activeQueue.length <= 1) return;
    setError(null);
    setCursorIndex((idx) => (idx + 1) % activeQueue.length);
  };

  const handleOverrideReviewed = async (
    cand: VideoDamageCandidate,
    targetStatus: 'Needs Manual Review' | 'Rejected'
  ) => {
    if (!selectedVideo) return;
    setActionBusy(true);
    setError(null);
    try {
      await apiRequest(`/videos/candidates/${cand.id}/override`, {
        method: 'POST',
        body: JSON.stringify({ status: targetStatus }),
      });
      setSuccessMsg(`${cand.candidate_code} moved to ${targetStatus} by inspector override.`);
      await handleSelectVideo(selectedVideo.id, false);
      if (targetStatus === 'Needs Manual Review') {
        setQueueTab('pending');
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not override candidate status.');
    } finally {
      setActionBusy(false);
    }
  };

  const gpsSync = selectedVideo?.processing_stats?.gps_sync;
  const autoSummary = selectedVideo?.auto_inspection_summary ?? null;

  // Resolve active candidate's displayed frame image (from member_frames or representative frame)
  const activeMemberFrames = activeCandidate?.member_frames ?? [];
  const activeFrameObj =
    activeMemberFrames.length > 0
      ? activeMemberFrames[Math.min(selectedFrameCursor, activeMemberFrames.length - 1)]
      : null;

  const displayedOriginalUrl =
    activeFrameObj?.frame_url || activeCandidate?.representative_frame_url || null;
  const displayedAnnotatedUrl =
    activeFrameObj?.annotated_frame_url ||
    activeCandidate?.representative_annotated_frame_url ||
    displayedOriginalUrl;
  const displayedFrameUrl =
    frameViewMode === 'annotated' ? displayedAnnotatedUrl : displayedOriginalUrl;
  const displayedTimestamp =
    activeFrameObj?.timestamp_seconds ?? activeCandidate?.first_timestamp_seconds ?? 0;

  return (
    <div className="space-y-6">
      {error && <AlertBanner type="error" message={error} onDismiss={() => setError(null)} />}
      {successMsg && (
        <AlertBanner type="success" message={successMsg} onDismiss={() => setSuccessMsg(null)} />
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left: Upload Video & History */}
        <div className="space-y-4 lg:col-span-4">
          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                Upload Road Video
              </h2>
              <span className="text-[11px] text-[var(--text-muted)]">
                MP4, MOV, WebM · Max {config?.max_upload_mb ?? 150} MB
              </span>
            </div>

            <form onSubmit={handleUploadSubmit} className="space-y-3.5">
              <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-4 py-6 text-center hover:border-[var(--text-secondary)] transition-colors">
                <Film className="mb-2 h-5 w-5 text-[var(--text-secondary)]" strokeWidth={1.65} />
                <div className="text-xs font-medium text-[var(--text-primary)]">
                  {videoFile ? videoFile.name : 'Click to select road survey video'}
                </div>
                <div className="mt-1 text-[11px] text-[var(--text-muted)]">
                  {videoFile
                    ? `${(videoFile.size / (1024 * 1024)).toFixed(2)} MB selected`
                    : `Model: ${modelStatus?.active_model || 'None'} · Conf ${confidence.toFixed(2)}`}
                </div>
                <input
                  type="file"
                  accept=".mp4,.mov,.webm"
                  className="hidden"
                  onChange={(e) => handleVideoPick(e.target.files?.[0] || null)}
                />
              </label>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="block text-[11px] font-medium text-[var(--text-secondary)]">
                    Sampling Interval
                  </label>
                  <select
                    value={sampleInterval}
                    onChange={(e) => setSampleInterval(e.target.value)}
                    className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none"
                  >
                    <option value="0.5">Every 0.5 sec</option>
                    <option value="1.0">Every 1.0 sec (Default)</option>
                    <option value="2.0">Every 2.0 sec</option>
                    <option value="5.0">Every 5.0 sec</option>
                  </select>
                </div>

                <div className="space-y-1">
                  <label className="block text-[11px] font-medium text-[var(--text-secondary)]">
                    Road / Corridor
                  </label>
                  <input
                    type="text"
                    value={manualRoad}
                    onChange={(e) => setManualRoad(e.target.value)}
                    placeholder="Optional road name"
                    className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none"
                  />
                </div>
              </div>

              <label className="flex items-start gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2.5 text-xs cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoInspectOnUpload}
                  onChange={(e) => setAutoInspectOnUpload(e.target.checked)}
                  className="mt-0.5 cursor-pointer"
                />
                <span>
                  <span className="font-medium text-[var(--text-primary)]">
                    Enable Automatic Inspection
                  </span>
                  <span className="block text-[11px] text-[var(--text-muted)]">
                    Pre-classify candidates by multi-frame consistency, mask quality, and sharpness.
                  </span>
                </span>
              </label>

              <button
                type="button"
                onClick={() => setShowGeoOptions((v) => !v)}
                className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
              >
                {showGeoOptions ? (
                  <ChevronDown className="h-3.5 w-3.5" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5" />
                )}
                Optional GPX Track & Fallback Location
              </button>

              {showGeoOptions && (
                <div className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3">
                  <div className="space-y-1">
                    <label className="block text-[11px] font-medium text-[var(--text-secondary)]">
                      Synchronized GPX Track (.gpx)
                    </label>
                    <input
                      type="file"
                      accept=".gpx"
                      onChange={(e) => setGpxFile(e.target.files?.[0] || null)}
                      className="w-full text-[11px] text-[var(--text-secondary)]"
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="block text-[11px] font-medium text-[var(--text-secondary)]">
                      Recording Start Time
                    </label>
                    <input
                      type="datetime-local"
                      value={recordingStartLocal}
                      onChange={(e) => setRecordingStartLocal(e.target.value)}
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] outline-none"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-medium text-[var(--text-secondary)]">
                        Manual GPS Fallback
                      </span>
                      <button
                        type="button"
                        onClick={() => handleBrowserLocation(false)}
                        disabled={locating}
                        className="inline-flex items-center gap-1 text-[11px] text-[var(--text-primary)] hover:underline cursor-pointer"
                      >
                        <Crosshair className="h-3 w-3" />
                        {locating ? 'Locating...' : 'Use my location'}
                      </button>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="number"
                        step="any"
                        value={manualLat}
                        onChange={(e) => setManualLat(e.target.value)}
                        placeholder="Latitude"
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs outline-none tabular-nums"
                      />
                      <input
                        type="number"
                        step="any"
                        value={manualLon}
                        onChange={(e) => setManualLon(e.target.value)}
                        placeholder="Longitude"
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs outline-none tabular-nums"
                      />
                    </div>
                    <input
                      type="text"
                      value={manualZone}
                      onChange={(e) => setManualZone(e.target.value)}
                      placeholder="Ward / Zone (optional)"
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs outline-none"
                    />
                    <input
                      type="text"
                      value={notes}
                      onChange={(e) => setNotes(e.target.value)}
                      placeholder="Survey notes (optional)"
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs outline-none"
                    />
                  </div>
                </div>
              )}

              {uploading && (
                <div className="space-y-1">
                  <div className="flex justify-between text-[11px] text-[var(--text-secondary)] tabular-nums">
                    <span>Uploading video...</span>
                    <span>{uploadPct}%</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-secondary)]">
                    <div
                      className="h-full bg-[var(--accent-bg)] transition-all duration-150"
                      style={{ width: `${uploadPct}%` }}
                    />
                  </div>
                </div>
              )}

              <Button type="submit" disabled={!videoFile || uploading} className="w-full">
                {uploading ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Upload className="h-4 w-4" strokeWidth={1.75} />
                )}
                {uploading ? `Uploading (${uploadPct}%)...` : 'Upload & Process Video'}
              </Button>
            </form>
          </Card>

          {/* Video Jobs List */}
          <Card className="p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold text-[var(--text-primary)]">
                Video Inspections ({videos.length})
              </h3>
              <button
                type="button"
                onClick={() => void loadVideosAndConfig(selectedVideo?.id)}
                className="text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer inline-flex items-center gap-1"
              >
                <RefreshCw className="h-3 w-3" />
                Refresh
              </button>
            </div>

            {loadingList ? (
              <LoadingState label="Loading video jobs..." />
            ) : videos.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)] py-4 text-center">
                No road survey videos uploaded yet.
              </p>
            ) : (
              <div className="space-y-1.5 max-h-[320px] overflow-y-auto">
                {videos.map((v) => (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => void handleSelectVideo(v.id)}
                    className={`w-full rounded-xl border p-3 text-left transition-colors cursor-pointer ${
                      selectedVideo?.id === v.id
                        ? 'border-[var(--text-primary)] bg-[var(--bg-elevated)]'
                        : 'border-[var(--border-subtle)] bg-[var(--bg-secondary)] hover:bg-[var(--bg-elevated)]/60'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-semibold">{v.video_code}</span>
                      <StatusBadge status={v.status} />
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                      <span className="truncate max-w-[160px]">{v.original_filename}</span>
                      <span className="tabular-nums">
                        {v.candidate_count} candidate{v.candidate_count === 1 ? '' : 's'}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </Card>
        </div>

        {/* Right: Video Preview, Auto Inspection Summary & Sequential One-by-One Inspector */}
        <div className="lg:col-span-8 space-y-4">
          {!selectedVideo ? (
            <EmptyState
              icon={Film}
              title="No video selected"
              description="Upload an MP4, MOV, or WebM road survey video or select a job from the list to inspect tracked damage candidates one by one."
            />
          ) : (
            <Card className="p-5 space-y-5">
              {/* Header */}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2.5">
                    <h2 className="font-mono text-base font-semibold text-[var(--text-primary)]">
                      {selectedVideo.video_code}
                    </h2>
                    <StatusBadge status={selectedVideo.status} />
                  </div>
                  <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
                    {selectedVideo.original_filename} · {selectedVideo.duration_seconds}s ·{' '}
                    {selectedVideo.width}×{selectedVideo.height} ·{' '}
                    {selectedVideo.frames_processed} frames processed ·{' '}
                    {selectedVideo.candidate_count} unique candidate
                    {selectedVideo.candidate_count === 1 ? '' : 's'}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {canConfirm && selectedVideo.status === 'Completed' && (
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={autoInspectBusy || (selectedVideo.candidates?.length ?? 0) === 0}
                      onClick={() => void handleRunAutomaticInspection()}
                    >
                      {autoInspectBusy ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="h-3.5 w-3.5" />
                      )}
                      {autoSummary ? 'Re-run Auto Inspection' : 'Run Automatic Inspection'}
                    </Button>
                  )}
                  {selectedVideo.status === 'Failed' && (
                    <Button variant="secondary" size="sm" onClick={handleRetry}>
                      <RefreshCw className="h-3.5 w-3.5" />
                      Retry
                    </Button>
                  )}
                  {canConfirm && selectedVideo.status !== 'Processing' && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setConfirmDeleteOpen(true)}
                    >
                      <Trash2 className="h-3.5 w-3.5 text-red-500" />
                    </Button>
                  )}
                </div>
              </div>

              {/* Processing Progress */}
              {['Uploaded', 'Queued', 'Processing'].includes(selectedVideo.status) && (
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3.5 space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="inline-flex items-center gap-2 text-[var(--text-primary)]">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      {selectedVideo.status === 'Queued'
                        ? 'Queued for frame extraction & YOLOv8 segmentation...'
                        : `Processing sampled frames (${selectedVideo.frames_processed} processed)...`}
                    </span>
                    <span className="font-mono tabular-nums text-[var(--text-secondary)]">
                      {selectedVideo.progress_percent}%
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-elevated)]">
                    <div
                      className="h-full bg-amber-500 transition-all duration-300"
                      style={{ width: `${Math.max(selectedVideo.progress_percent, 4)}%` }}
                    />
                  </div>
                </div>
              )}

              {selectedVideo.status === 'Failed' && selectedVideo.error_message && (
                <AlertBanner type="error" message={selectedVideo.error_message} />
              )}

              {gpsSync?.status === 'timestamp_mismatch' && gpsSync.message && (
                <AlertBanner
                  type="warning"
                  title="GPX Timestamp Mismatch"
                  message={gpsSync.message}
                />
              )}

              {/* Automatic Inspection Summary */}
              {autoSummary && (
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Bot className="h-4 w-4 text-[var(--text-secondary)]" />
                      <span className="text-xs font-semibold text-[var(--text-primary)]">
                        Automatic Inspection Summary
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        size="sm"
                        variant={queueTab === 'pending' ? 'primary' : 'secondary'}
                        onClick={() => {
                          setQueueTab('pending');
                          setCursorIndex(0);
                        }}
                      >
                        Review Needing Attention ({pendingCandidates.length})
                      </Button>
                      {autoAcceptedCandidates.length > 0 && (
                        <Button
                          size="sm"
                          variant={queueTab === 'auto_accepted' ? 'primary' : 'secondary'}
                          onClick={() => {
                            setQueueTab('auto_accepted');
                            setCursorIndex(0);
                          }}
                        >
                          Inspect Auto-Accepted ({autoAcceptedCandidates.length})
                        </Button>
                      )}
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-6 text-xs">
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2">
                      <div className="text-[11px] text-[var(--text-muted)]">Unique</div>
                      <div className="mt-0.5 text-sm font-semibold tabular-nums">
                        {autoSummary.total_candidates}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2">
                      <div className="text-[11px] text-[var(--text-muted)]">Auto Accepted</div>
                      <div className="mt-0.5 text-sm font-semibold tabular-nums text-emerald-500">
                        {autoSummary.automatically_accepted}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2">
                      <div className="text-[11px] text-[var(--text-muted)]">Needs Review</div>
                      <div className="mt-0.5 text-sm font-semibold tabular-nums text-amber-500">
                        {autoSummary.needs_manual_review}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2">
                      <div className="text-[11px] text-[var(--text-muted)]">Auto Rejected</div>
                      <div className="mt-0.5 text-sm font-semibold tabular-nums text-red-500">
                        {autoSummary.automatically_rejected}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2">
                      <div className="text-[11px] text-[var(--text-muted)]">Duration</div>
                      <div className="mt-0.5 text-sm font-semibold tabular-nums">
                        {autoSummary.duration_seconds}s
                      </div>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2">
                      <div className="text-[11px] text-[var(--text-muted)]">Status</div>
                      <div className="mt-0.5 text-xs font-semibold truncate">
                        {autoSummary.processing_status}
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* Video Player */}
              <div ref={videoContainerRef} className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-[var(--text-secondary)]">
                    Video Player
                  </span>
                  {selectedVideo.has_annotated_video && (
                    <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-0.5 text-[11px]">
                      <button
                        type="button"
                        onClick={() => setVideoViewMode('annotated')}
                        className={`rounded-md px-2.5 py-1 cursor-pointer ${
                          videoViewMode === 'annotated'
                            ? 'bg-[var(--bg-card)] text-[var(--text-primary)] font-medium'
                            : 'text-[var(--text-muted)]'
                        }`}
                      >
                        Annotated
                      </button>
                      <button
                        type="button"
                        onClick={() => setVideoViewMode('original')}
                        className={`rounded-md px-2.5 py-1 cursor-pointer ${
                          videoViewMode === 'original'
                            ? 'bg-[var(--bg-card)] text-[var(--text-primary)] font-medium'
                            : 'text-[var(--text-muted)]'
                        }`}
                      >
                        Original
                      </button>
                    </div>
                  )}
                </div>
                <video
                  ref={videoPlayerRef}
                  key={`${selectedVideo.id}-${videoViewMode}-${selectedVideo.annotated_video_url || ''}`}
                  controls
                  className="max-h-64 w-full rounded-xl border border-[var(--border-subtle)] bg-black"
                  src={withMediaToken(
                    videoViewMode === 'annotated' && selectedVideo.annotated_video_url
                      ? selectedVideo.annotated_video_url
                      : selectedVideo.video_url
                  )}
                />
              </div>

              {/* Queue Tabs + Sequential One-Candidate-at-a-Time Inspector */}
              <div className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-1 text-xs">
                    <button
                      type="button"
                      onClick={() => {
                        setQueueTab('pending');
                        setCursorIndex(0);
                      }}
                      className={`rounded-lg px-3 py-1.5 font-medium transition-colors cursor-pointer ${
                        queueTab === 'pending'
                          ? 'bg-[var(--bg-card)] text-[var(--text-primary)]'
                          : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                      }`}
                    >
                      Pending ({pendingCandidates.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setQueueTab('auto_accepted');
                        setCursorIndex(0);
                      }}
                      className={`rounded-lg px-3 py-1.5 font-medium transition-colors cursor-pointer ${
                        queueTab === 'auto_accepted'
                          ? 'bg-[var(--bg-card)] text-[var(--text-primary)]'
                          : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                      }`}
                    >
                      Auto-Accepted ({autoAcceptedCandidates.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setQueueTab('reviewed')}
                      className={`rounded-lg px-3 py-1.5 font-medium transition-colors cursor-pointer ${
                        queueTab === 'reviewed'
                          ? 'bg-[var(--bg-card)] text-[var(--text-primary)]'
                          : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                      }`}
                    >
                      Reviewed ({reviewedCandidates.length})
                    </button>
                  </div>

                  {queueTab !== 'reviewed' && activeQueue.length > 0 && (
                    <div className="flex items-center gap-2 text-xs">
                      <span className="text-[var(--text-secondary)] tabular-nums">
                        Candidate {safeCursor + 1} of {activeQueue.length} ·{' '}
                        {pendingCandidates.length} pending
                      </span>
                      <div className="inline-flex items-center gap-1">
                        <Button
                          size="sm"
                          variant="secondary"
                          disabled={safeCursor === 0 || actionBusy}
                          onClick={() => setCursorIndex((i) => Math.max(0, i - 1))}
                          aria-label="Previous candidate"
                        >
                          <ChevronLeft className="h-3.5 w-3.5" />
                          Previous
                        </Button>
                        <Button
                          size="sm"
                          variant="secondary"
                          disabled={safeCursor >= activeQueue.length - 1 || actionBusy}
                          onClick={() =>
                            setCursorIndex((i) => Math.min(activeQueue.length - 1, i + 1))
                          }
                          aria-label="Next candidate"
                        >
                          Next
                          <ChevronRight className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>
                  )}
                </div>

                {/* Queue Content */}
                {queueTab === 'reviewed' ? (
                  reviewedCandidates.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-4 py-8 text-center text-xs text-[var(--text-muted)]">
                      No candidates have been confirmed or rejected yet.
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {reviewedCandidates.map((cand) => (
                        <div
                          key={cand.id}
                          className="flex flex-col gap-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3.5 sm:flex-row sm:items-center sm:justify-between"
                        >
                          <div className="space-y-1 min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono text-xs font-semibold">
                                {cand.candidate_code}
                              </span>
                              <span className="text-xs font-medium">
                                {cand.reviewed_damage_type || cand.damage_type}
                              </span>
                              <SeverityBadge
                                severity={cand.reviewed_severity || cand.predicted_severity}
                              />
                              <StatusBadge status={cand.status} />
                              {cand.decision_source && (
                                <span className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-card)] px-1.5 py-0.5 text-[10px] text-[var(--text-secondary)]">
                                  {cand.decision_source}
                                </span>
                              )}
                            </div>
                            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-[var(--text-secondary)] tabular-nums">
                              <span>
                                t={formatSec(cand.first_timestamp_seconds)} ({cand.detection_count}{' '}
                                frame{cand.detection_count === 1 ? '' : 's'})
                              </span>
                              <span>Max {(cand.max_confidence * 100).toFixed(0)}%</span>
                              {cand.linked_damage_code && (
                                <Link
                                  to={`/damages/${cand.linked_damage_id}`}
                                  className="font-mono font-medium text-[var(--text-primary)] underline"
                                >
                                  {cand.linked_damage_code}
                                </Link>
                              )}
                              {cand.auto_decision_reason && (
                                <span className="truncate max-w-md text-[var(--text-muted)]">
                                  {cand.auto_decision_reason}
                                </span>
                              )}
                            </div>
                          </div>

                          {canConfirm && cand.status !== 'Confirmed' && (
                            <div className="flex items-center gap-2 shrink-0">
                              <Button
                                size="sm"
                                variant="secondary"
                                disabled={actionBusy}
                                onClick={() =>
                                  void handleOverrideReviewed(cand, 'Needs Manual Review')
                                }
                              >
                                Reopen for Review
                              </Button>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )
                ) : !activeCandidate ? (
                  <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-4 py-8 text-center space-y-2">
                    <CheckCircle2 className="mx-auto h-6 w-6 text-emerald-500" />
                    <div className="text-xs font-medium text-[var(--text-primary)]">
                      {selectedVideo.status !== 'Completed'
                        ? 'Candidates will appear once video segmentation finishes.'
                        : queueTab === 'pending'
                          ? 'No pending candidates remaining in this video.'
                          : 'No automatically accepted candidates awaiting review.'}
                    </div>
                    {autoAcceptedCandidates.length > 0 && queueTab === 'pending' && (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          setQueueTab('auto_accepted');
                          setCursorIndex(0);
                        }}
                      >
                        Inspect Auto-Accepted ({autoAcceptedCandidates.length})
                      </Button>
                    )}
                  </div>
                ) : (
                  /* Focused One-Candidate-at-a-Time Inspector */
                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-4 space-y-4">
                    {/* Candidate Top Summary Bar */}
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-sm font-semibold text-[var(--text-primary)]">
                            {activeCandidate.candidate_code}
                          </span>
                          <span className="text-sm font-medium text-[var(--text-primary)]">
                            {candCategory}
                          </span>
                          <SeverityBadge severity={candSeverity} />
                          <StatusBadge status={activeCandidate.status} />
                          {activeCandidate.decision_source && (
                            <span className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]">
                              Source: {activeCandidate.decision_source}
                            </span>
                          )}
                          {activeCandidate.tracking_confidence === 'Uncertain' && (
                            <StatusBadge status="Uncertain" />
                          )}
                        </div>

                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[var(--text-secondary)] tabular-nums">
                          <span>
                            Timestamp: {formatSec(displayedTimestamp)} (span{' '}
                            {formatSec(activeCandidate.first_timestamp_seconds)}–
                            {formatSec(activeCandidate.last_timestamp_seconds)})
                          </span>
                          <span>{activeCandidate.detection_count} frame(s)</span>
                          <span>
                            Confidence: {(activeCandidate.max_confidence * 100).toFixed(0)}%
                          </span>
                          {activeCandidate.latitude !== null &&
                          activeCandidate.longitude !== null ? (
                            <span className="inline-flex items-center gap-1">
                              <MapPin className="h-3 w-3" />
                              {activeCandidate.latitude.toFixed(5)},{' '}
                              {activeCandidate.longitude.toFixed(5)}
                            </span>
                          ) : (
                            <span className="text-[var(--text-muted)]">
                              No GPS metadata attached
                            </span>
                          )}
                        </div>
                      </div>

                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => seekVideoTo(displayedTimestamp)}
                      >
                        <Play className="h-3.5 w-3.5" />
                        View in Video
                      </Button>
                    </div>

                    {/* Large Candidate Image with Overlay Toggle */}
                    <div className="space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-medium text-[var(--text-secondary)]">
                          Frame Evidence (t={formatSec(displayedTimestamp)})
                        </span>
                        <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] p-0.5 text-[11px]">
                          <button
                            type="button"
                            onClick={() => setFrameViewMode('annotated')}
                            className={`rounded-md px-2.5 py-1 inline-flex items-center gap-1 cursor-pointer ${
                              frameViewMode === 'annotated'
                                ? 'bg-[var(--bg-elevated)] text-[var(--text-primary)] font-medium'
                                : 'text-[var(--text-muted)]'
                            }`}
                          >
                            <Layers className="h-3 w-3" />
                            Segmentation Overlay
                          </button>
                          <button
                            type="button"
                            onClick={() => setFrameViewMode('original')}
                            className={`rounded-md px-2.5 py-1 inline-flex items-center gap-1 cursor-pointer ${
                              frameViewMode === 'original'
                                ? 'bg-[var(--bg-elevated)] text-[var(--text-primary)] font-medium'
                                : 'text-[var(--text-muted)]'
                            }`}
                          >
                            <Eye className="h-3 w-3" />
                            Original Frame
                          </button>
                        </div>
                      </div>

                      {displayedFrameUrl ? (
                        <img
                          src={withMediaToken(displayedFrameUrl)}
                          alt={`${activeCandidate.candidate_code} frame evidence`}
                          className="h-72 w-full rounded-xl border border-[var(--border-subtle)] bg-black object-contain"
                        />
                      ) : (
                        <div className="flex h-72 items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs text-[var(--text-muted)]">
                          Candidate frame image unavailable
                        </div>
                      )}

                      {/* Associated Frames Switcher */}
                      {activeMemberFrames.length > 1 && (
                        <div className="flex items-center gap-2 overflow-x-auto pb-1">
                          {activeMemberFrames.map((mf, idx) => (
                            <button
                              key={mf.detection_id}
                              type="button"
                              onClick={() => setSelectedFrameCursor(idx)}
                              className={`shrink-0 rounded-lg border px-2.5 py-1 text-[11px] tabular-nums cursor-pointer transition-colors ${
                                idx === selectedFrameCursor
                                  ? 'border-[var(--text-primary)] bg-[var(--bg-card)] text-[var(--text-primary)] font-medium'
                                  : 'border-[var(--border-subtle)] bg-[var(--bg-card)]/60 text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                              }`}
                            >
                              #{mf.frame_index} · {formatSec(mf.timestamp_seconds)} ·{' '}
                              {(mf.confidence * 100).toFixed(0)}%
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    {/* Automatic Inspection / Tracking Reasoning */}
                    {(activeCandidate.auto_decision_reason || activeCandidate.tracking_notes) && (
                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3.5 py-2.5 text-xs text-[var(--text-secondary)] space-y-1">
                        {activeCandidate.auto_decision_reason && (
                          <div>
                            <span className="font-medium text-[var(--text-primary)]">
                              Automatic evaluation ({activeCandidate.auto_decision}):{' '}
                            </span>
                            {activeCandidate.auto_decision_reason}
                          </div>
                        )}
                        {activeCandidate.tracking_notes && (
                          <div className="text-[11px] text-[var(--text-muted)]">
                            Tracking ({activeCandidate.tracking_confidence}):{' '}
                            {activeCandidate.tracking_notes}
                          </div>
                        )}
                      </div>
                    )}

                    {/* Editable Classification, Severity, Location & Notes */}
                    {canConfirm && (
                      <div className="space-y-3 border-t border-[var(--border-subtle)] pt-3">
                        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                          <div className="space-y-1">
                            <label className="block text-[11px] font-medium text-[var(--text-secondary)]">
                              Damage Category (AI: {activeCandidate.damage_type})
                            </label>
                            <select
                              value={candCategory}
                              onChange={(e) => setCandCategory(e.target.value)}
                              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none"
                            >
                              {categoryOptions.map((cat) => (
                                <option key={cat} value={cat}>
                                  {cat}
                                </option>
                              ))}
                            </select>
                          </div>
                          <div className="space-y-1">
                            <label className="block text-[11px] font-medium text-[var(--text-secondary)]">
                              Severity (AI suggests: {activeCandidate.predicted_severity})
                            </label>
                            <select
                              value={candSeverity}
                              onChange={(e) => setCandSeverity(e.target.value as SeverityLevel)}
                              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none"
                            >
                              {SEVERITIES.map((s) => (
                                <option key={s} value={s}>
                                  {s}
                                </option>
                              ))}
                            </select>
                          </div>
                        </div>

                        <div className="space-y-2">
                          <div className="flex items-center justify-between">
                            <span className="text-[11px] font-medium text-[var(--text-secondary)]">
                              Location Coordinates (required to confirm permanent Damage ID)
                            </span>
                            <button
                              type="button"
                              onClick={() => handleBrowserLocation(true)}
                              className="inline-flex items-center gap-1 text-[11px] text-[var(--text-primary)] hover:underline cursor-pointer"
                            >
                              <Crosshair className="h-3 w-3" />
                              Use my location
                            </button>
                          </div>
                          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-4">
                            <input
                              type="number"
                              step="any"
                              value={candLat}
                              onChange={(e) => setCandLat(e.target.value)}
                              placeholder="Latitude"
                              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none tabular-nums"
                            />
                            <input
                              type="number"
                              step="any"
                              value={candLon}
                              onChange={(e) => setCandLon(e.target.value)}
                              placeholder="Longitude"
                              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none tabular-nums"
                            />
                            <input
                              type="text"
                              value={candRoad}
                              onChange={(e) => setCandRoad(e.target.value)}
                              placeholder="Road / Street Name"
                              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none"
                            />
                            <input
                              type="text"
                              value={candZone}
                              onChange={(e) => setCandZone(e.target.value)}
                              placeholder="Ward / Zone"
                              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none"
                            />
                          </div>
                        </div>

                        <input
                          type="text"
                          value={candNotes}
                          onChange={(e) => setCandNotes(e.target.value)}
                          placeholder="Inspection notes or rejection reason (optional)..."
                          className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-2 text-xs outline-none"
                        />

                        {/* Existing Record Duplicate Check */}
                        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-3 space-y-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-medium">
                              Have we recorded this damage before?
                            </span>
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={handleCheckCandidateMatches}
                              disabled={matchingBusy}
                            >
                              {matchingBusy ? 'Checking...' : 'Check Nearby Matches'}
                            </Button>
                          </div>
                          {matchList !== null && (
                            <div className="space-y-1.5">
                              <label className="flex items-center gap-2 text-xs cursor-pointer">
                                <input
                                  type="radio"
                                  name="candMerge"
                                  checked={mergeId === null}
                                  onChange={() => setMergeId(null)}
                                />
                                <PlusCircle className="h-3.5 w-3.5" />
                                <span>Create New Permanent Damage ID</span>
                              </label>
                              {matchList.length === 0 ? (
                                <div className="flex items-center gap-1.5 text-[11px] text-[var(--text-muted)]">
                                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                                  No nearby matching damage records found.
                                </div>
                              ) : (
                                matchList.map((m) => (
                                  <label
                                    key={m.damage_id}
                                    className="flex items-start gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-2.5 py-2 text-xs cursor-pointer"
                                  >
                                    <input
                                      type="radio"
                                      name="candMerge"
                                      checked={mergeId === m.damage_id}
                                      onChange={() => setMergeId(m.damage_id)}
                                    />
                                    <div className="min-w-0 flex-1">
                                      <div className="flex items-center justify-between gap-2">
                                        <span className="font-mono font-semibold flex items-center gap-1">
                                          <GitMerge className="h-3 w-3" />
                                          {m.damage_code}
                                        </span>
                                        <span className="tabular-nums font-medium">
                                          {m.total_score}% match
                                        </span>
                                      </div>
                                      <div className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                                        {m.explanation}
                                      </div>
                                      {m.will_trigger_recurrence && (
                                        <div className="mt-0.5 inline-flex items-center gap-1 text-[11px] text-red-500">
                                          <AlertCircle className="h-3 w-3" />
                                          Flags previously repaired damage as Recurring
                                        </div>
                                      )}
                                    </div>
                                  </label>
                                ))
                              )}
                            </div>
                          )}
                        </div>

                        {/* Primary Sequential Actions */}
                        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={actionBusy || activeQueue.length <= 1}
                            onClick={handleSkipCandidate}
                          >
                            <SkipForward className="h-3.5 w-3.5" />
                            Skip
                          </Button>

                          <div className="flex flex-wrap items-center gap-2">
                            <Button
                              size="sm"
                              variant="danger"
                              disabled={actionBusy}
                              onClick={() => void handleRejectCandidate()}
                            >
                              <XCircle className="h-3.5 w-3.5" />
                              Reject
                            </Button>
                            <Button
                              size="sm"
                              disabled={actionBusy}
                              onClick={() => void handleConfirmCandidate()}
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              {actionBusy
                                ? 'Saving...'
                                : mergeId
                                  ? 'Confirm & Link Damage'
                                  : 'Confirm Damage'}
                            </Button>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Collapsed Technical Evidence Section */}
              <div className="border-t border-[var(--border-subtle)] pt-3">
                <button
                  type="button"
                  onClick={() => setShowTechEvidence((v) => !v)}
                  className="flex items-center gap-1.5 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                >
                  {showTechEvidence ? (
                    <ChevronDown className="h-4 w-4" />
                  ) : (
                    <ChevronRight className="h-4 w-4" />
                  )}
                  Technical Evidence
                </button>

                {showTechEvidence && (
                  <div className="mt-3 space-y-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-4 text-xs">
                    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                      <div>
                        <div className="text-[11px] text-[var(--text-muted)]">Codec / FPS</div>
                        <div className="mt-0.5 font-mono">
                          {selectedVideo.codec || 'n/a'} · {selectedVideo.fps} fps
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-[var(--text-muted)]">Sampling Interval</div>
                        <div className="mt-0.5 tabular-nums">
                          Every {selectedVideo.sample_interval_seconds}s
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-[var(--text-muted)]">
                          Duplicate Frames Skipped
                        </div>
                        <div className="mt-0.5 tabular-nums">
                          {selectedVideo.frames_skipped_duplicate} of{' '}
                          {selectedVideo.frames_extracted} sampled
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-[var(--text-muted)]">Model</div>
                        <div className="mt-0.5 truncate">
                          {selectedVideo.model_version || 'unavailable'} (conf{' '}
                          {selectedVideo.confidence_threshold})
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-[var(--text-muted)]">Location Source</div>
                        <div className="mt-0.5 capitalize">
                          {selectedVideo.location_source.replace('_', ' ')}
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-[var(--text-muted)]">Total Detections</div>
                        <div className="mt-0.5 tabular-nums">
                          {selectedVideo.total_detections} (retries: {selectedVideo.retry_count})
                        </div>
                      </div>
                    </div>

                    {activeCandidate?.auto_quality && (
                      <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] p-3 space-y-1">
                        <div className="text-[11px] font-medium text-[var(--text-primary)]">
                          {activeCandidate.candidate_code} Quality & Rule Signals
                        </div>
                        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 text-[11px] text-[var(--text-secondary)] tabular-nums">
                          <span>Mask: {activeCandidate.auto_quality.has_mask ? 'Yes' : 'No'}</span>
                          <span>Polygon pts: {activeCandidate.auto_quality.polygon_points}</span>
                          <span>
                            Mask ratio:{' '}
                            {(activeCandidate.auto_quality.mask_area_ratio * 100).toFixed(2)}%
                          </span>
                          <span>
                            Dup risk:{' '}
                            {(activeCandidate.auto_quality.duplicate_probability * 100).toFixed(0)}%
                          </span>
                          {activeCandidate.auto_quality.image_quality?.available && (
                            <>
                              <span>
                                Sharpness: {activeCandidate.auto_quality.image_quality.sharpness}
                              </span>
                              <span>
                                Mean luma: {activeCandidate.auto_quality.image_quality.mean_luma}
                              </span>
                            </>
                          )}
                        </div>
                      </div>
                    )}

                    {selectedVideo.frames && selectedVideo.frames.length > 0 && (
                      <div className="overflow-x-auto">
                        <table className="w-full text-left text-[11px]">
                          <thead>
                            <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                              <th className="pb-2 font-medium">Frame #</th>
                              <th className="pb-2 font-medium">Timestamp</th>
                              <th className="pb-2 font-medium">Detections</th>
                              <th className="pb-2 font-medium">Coordinates</th>
                              <th className="pb-2 font-medium">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-[var(--border-subtle)]">
                            {selectedVideo.frames.map((fr) => (
                              <tr key={fr.id}>
                                <td className="py-1.5 font-mono tabular-nums">{fr.frame_index}</td>
                                <td className="py-1.5 tabular-nums">
                                  {formatSec(fr.timestamp_seconds)}
                                </td>
                                <td className="py-1.5 tabular-nums">{fr.detection_count}</td>
                                <td className="py-1.5 font-mono tabular-nums text-[var(--text-secondary)]">
                                  {fr.latitude !== null && fr.longitude !== null
                                    ? `${fr.latitude.toFixed(5)}, ${fr.longitude.toFixed(5)}`
                                    : '—'}
                                </td>
                                <td className="py-1.5 text-[var(--text-secondary)]">
                                  {fr.is_duplicate_skipped ? 'Skipped duplicate' : 'Processed'}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </Card>
          )}
        </div>
      </div>

      <ConfirmModal
        open={confirmDeleteOpen}
        title="Delete Video Inspection?"
        description="This permanently removes the uploaded video, extracted frames, and unconfirmed candidates. Already-confirmed Damage records remain preserved."
        confirmLabel="Delete Video"
        danger
        onConfirm={() => void handleDelete()}
        onCancel={() => setConfirmDeleteOpen(false)}
      />
    </div>
  );
}
