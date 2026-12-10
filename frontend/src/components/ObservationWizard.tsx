import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Crosshair,
  Loader2,
  Search,
} from 'lucide-react';
import { apiRequest, ApiError } from '../services/api';
import { gpsAccuracySummary, WizardMapPreview } from './RoadSegmentMap';
import { AlertBanner, Button, Card, SeverityBadge, StatusBadge } from './ui/Primitives';
import type {
  AddressSearchResult,
  AnalyzeResult,
  MatchCandidate,
  NearbyRoadWay,
  ReverseGeocodeAddress,
  SeverityLevel,
} from '../types';

const PRIMARY_TYPES = [
  { value: 'Pothole', label: 'Pothole' },
  { value: 'Longitudinal Crack', label: 'Longitudinal crack' },
  { value: 'Transverse Crack', label: 'Transverse crack' },
  { value: 'Other', label: 'Other damage' },
];

const EXTRA_TYPES = [
  { value: 'Alligator Cracking', label: 'Alligator cracking' },
  { value: 'Edge Cracking', label: 'Edge cracking' },
  { value: 'Surface Rutting', label: 'Surface rutting' },
];

const SEVERITIES: SeverityLevel[] = ['Low', 'Moderate', 'High', 'Critical'];

type IdentityDecision = 'same_damage' | 'new_damage' | 'not_sure';

export function ObservationWizard({
  analysis,
  extraModelClasses = [],
  onSaved,
  onResetAll,
}: {
  analysis: AnalyzeResult | null;
  extraModelClasses?: string[];
  onSaved: () => void;
  onResetAll: () => void;
}) {
  const [step, setStep] = useState<1 | 2 | 3 | 4 | 5>(1);

  // Step 1
  const [damageType, setDamageType] = useState<string>('Pothole');
  const [showMoreTypes, setShowMoreTypes] = useState(false);

  // Step 2
  const [reviewedSeverity, setReviewedSeverity] = useState<SeverityLevel>('Moderate');
  const [severityReason, setSeverityReason] = useState('');

  // Step 3 (Location & Address)
  const [latitude, setLatitude] = useState('');
  const [longitude, setLongitude] = useState('');
  const [gpsAccuracy, setGpsAccuracy] = useState<number | null>(null);
  const [gpsTimestamp, setGpsTimestamp] = useState<string | null>(null);
  const [locationSource, setLocationSource] = useState<string>('manual');
  const [locating, setLocating] = useState(false);
  const [locationNotice, setLocationNotice] = useState<{
    type: 'success' | 'warning' | 'error' | 'info';
    text: string;
    attribution?: string;
  } | null>(null);

  const [addressQuery, setAddressQuery] = useState('');
  const [searchResults, setSearchResults] = useState<AddressSearchResult[]>([]);
  const [searchingAddr, setSearchingAddr] = useState(false);

  const [roadName, setRoadName] = useState('');
  const [zone, setZone] = useState('');
  const [showAdditionalAddr, setShowAdditionalAddr] = useState(false);
  const [addressFields, setAddressFields] = useState({
    house_number: '',
    neighbourhood: '',
    suburb: '',
    city: '',
    district: '',
    state: '',
    postcode: '',
    country: '',
  });
  const [manualEditedFields, setManualEditedFields] = useState<Set<string>>(new Set());
  const [pendingDetectedAddress, setPendingDetectedAddress] =
    useState<ReverseGeocodeAddress | null>(null);

  const [nearbyRoads, setNearbyRoads] = useState<NearbyRoadWay[]>([]);

  // Phase 5: Automatic Identity Check
  const [matchingBusy, setMatchingBusy] = useState(false);
  const [matches, setMatches] = useState<MatchCandidate[] | null>(null);
  const [identityDecision, setIdentityDecision] = useState<IdentityDecision>('new_damage');
  const [selectedMergeId, setSelectedMergeId] = useState<number | null>(null);

  // Step 4
  const [notes, setNotes] = useState('');

  // Step 5
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedOutcome, setSavedOutcome] = useState<{
    damageId: number;
    damageCode: string;
    merged: boolean;
    recurrenceTriggered: boolean;
    identityUncertain: boolean;
  } | null>(null);

  // Sync AI suggestion cleanly when new analysis completes
  useEffect(() => {
    if (!analysis) return;
    if (analysis.detections.length > 0) {
      setDamageType(analysis.detections[0].class_name);
    }
    if (analysis.severity_assessment?.predicted_severity) {
      setReviewedSeverity(analysis.severity_assessment.predicted_severity);
    }
    setSavedOutcome(null);
  }, [analysis]);

  const markManual = (key: string) => {
    setManualEditedFields((prev) => new Set(prev).add(key));
  };

  const applyResolvedAddress = (addr: ReverseGeocodeAddress, forceOverwrite: boolean) => {
    const preserved: string[] = [];
    const nextRoad = addr.road || '';
    const nextZone = addr.suburb || addr.neighbourhood || addr.district || '';

    if (forceOverwrite || (!manualEditedFields.has('roadName') && !roadName.trim())) {
      setRoadName(nextRoad);
    } else if (nextRoad && roadName.trim() !== nextRoad) {
      preserved.push('road');
    }

    if (forceOverwrite || (!manualEditedFields.has('zone') && !zone.trim())) {
      setZone(nextZone);
    } else if (nextZone && zone.trim() !== nextZone) {
      preserved.push('zone');
    }

    const mapped: Record<keyof typeof addressFields, string> = {
      house_number: addr.house_number || '',
      neighbourhood: addr.neighbourhood || '',
      suburb: addr.suburb || '',
      city: addr.city || '',
      district: addr.district || '',
      state: addr.state || '',
      postcode: addr.postcode || '',
      country: addr.country || '',
    };

    setAddressFields((prev) => {
      const updated = { ...prev };
      (Object.keys(mapped) as Array<keyof typeof addressFields>).forEach((k) => {
        const val = mapped[k];
        if (forceOverwrite || (!manualEditedFields.has(k) && !prev[k].trim())) {
          updated[k] = val;
        } else if (val && prev[k].trim() !== val) {
          preserved.push(k);
        }
      });
      return updated;
    });
    return preserved;
  };

  // Fetch nearby OSM roads & run automatic identity matching when coordinates change
  useEffect(() => {
    const latNum = Number(latitude);
    const lonNum = Number(longitude);
    if (!latitude.trim() || !longitude.trim() || Number.isNaN(latNum) || Number.isNaN(lonNum)) {
      setMatches(null);
      setNearbyRoads([]);
      return;
    }

    const timer = window.setTimeout(async () => {
      setMatchingBusy(true);
      try {
        const [matchRes, roadsRes] = await Promise.allSettled([
          apiRequest<{ candidates: MatchCandidate[] }>('/damages/match-candidates', {
            method: 'POST',
            body: JSON.stringify({
              latitude: latNum,
              longitude: lonNum,
              damage_type: damageType,
              image_path: analysis?.image_path || null,
            }),
          }),
          apiRequest<{ roads: NearbyRoadWay[] }>(
            `/geo/roads?lat=${latNum}&lon=${lonNum}&radius=160`
          ),
        ]);

        if (matchRes.status === 'fulfilled') {
          const top3 = matchRes.value.candidates.slice(0, 3);
          setMatches(top3);
          if (top3.length === 0) {
            setIdentityDecision('new_damage');
            setSelectedMergeId(null);
          } else {
            const strong = top3.find((c) => c.recommended_match);
            if (strong && selectedMergeId === null && identityDecision !== 'not_sure') {
              // Suggest without auto-forcing silently; inspector chooses explicitly
              setSelectedMergeId(strong.damage_id);
            }
          }
        }
        if (roadsRes.status === 'fulfilled') {
          setNearbyRoads(roadsRes.value.roads || []);
        }
      } finally {
        setMatchingBusy(false);
      }
    }, 350);

    return () => window.clearTimeout(timer);
  }, [latitude, longitude, damageType, analysis?.image_path]);

  const handleUseMyLocation = () => {
    if (!navigator.geolocation) {
      setLocationNotice({
        type: 'error',
        text: 'Browser geolocation is unavailable. Search for a road or pick a point on the map.',
      });
      return;
    }
    setLocating(true);
    setError(null);
    setLocationNotice({ type: 'info', text: 'Requesting high-accuracy device GPS...' });

    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = pos.coords.latitude;
        const lon = pos.coords.longitude;
        const acc = Number.isFinite(pos.coords.accuracy)
          ? Math.round(pos.coords.accuracy)
          : null;
        const tsIso = new Date(pos.timestamp || Date.now()).toISOString();

        setLatitude(lat.toFixed(6));
        setLongitude(lon.toFixed(6));
        setGpsAccuracy(acc);
        setGpsTimestamp(tsIso);
        setLocationSource('device_gps');
        setPendingDetectedAddress(null);

        const isPoor = acc !== null && acc > 80;
        setLocationNotice({
          type: 'info',
          text: `Coordinates captured${acc !== null ? ` (±${acc} m)` : ''}. Looking up address...`,
        });

        try {
          const geoRes = await apiRequest<{ address: ReverseGeocodeAddress }>(
            `/geo/reverse-geocode?lat=${lat}&lon=${lon}`
          );
          const preserved = applyResolvedAddress(geoRes.address, false);
          if (preserved.length > 0) setPendingDetectedAddress(geoRes.address);
          const missing = geoRes.address.missing_fields || [];

          setLocationNotice({
            type: isPoor || missing.length > 0 ? 'warning' : 'success',
            text: isPoor
              ? `Low GPS accuracy (±${acc} m). Please verify the pin on the map.`
              : missing.length > 0
                ? `Address resolved (missing ${missing.join(' & ')}). You may correct fields manually.`
                : 'Address resolved from your current location.',
            attribution: geoRes.address.attribution,
          });
        } catch (err) {
          setLocationNotice({
            type: 'warning',
            text: `Coordinates captured, but address lookup failed (${err instanceof ApiError ? err.message : 'network error'}). Enter the road name or search manually.`,
          });
        } finally {
          setLocating(false);
        }
      },
      (geoErr) => {
        setLocating(false);
        const msg =
          geoErr.code === geoErr.PERMISSION_DENIED
            ? 'Location permission denied. Search for an address or select the location on the map.'
            : geoErr.code === geoErr.POSITION_UNAVAILABLE
              ? 'Device location unavailable. Search for an address or adjust the map pin.'
              : geoErr.code === geoErr.TIMEOUT
                ? 'GPS request timed out. Try again or pick the location on the map.'
                : 'Could not read device location.';
        setLocationNotice({ type: 'error', text: msg });
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 0 }
    );
  };

  const handleAddressSearch = async () => {
    if (addressQuery.trim().length < 2) return;
    setSearchingAddr(true);
    setError(null);
    try {
      const res = await apiRequest<{ results: AddressSearchResult[] }>(
        `/geo/search?q=${encodeURIComponent(addressQuery.trim())}&limit=5`
      );
      setSearchResults(res.results);
      if (res.results.length === 0) {
        setLocationNotice({
          type: 'info',
          text: 'No address matches found. Try a broader street name or pick on the map.',
        });
      }
    } catch (err) {
      setLocationNotice({
        type: 'warning',
        text: err instanceof ApiError ? err.message : 'Address search unavailable; adjust map pin manually.',
      });
    } finally {
      setSearchingAddr(false);
    }
  };

  const handlePickSearchResult = (item: AddressSearchResult) => {
    setLatitude(String(item.latitude));
    setLongitude(String(item.longitude));
    setGpsAccuracy(null);
    setLocationSource('address_search');
    applyResolvedAddress(item.address, true);
    setSearchResults([]);
    setLocationNotice({
      type: 'success',
      text: 'Location set from selected address.',
      attribution: item.address.attribution,
    });
  };

  const handleMapPinAdjust = async (pickedLat: number, pickedLon: number) => {
    setLatitude(String(pickedLat));
    setLongitude(String(pickedLon));
    setLocationSource(gpsAccuracy !== null ? 'map_adjusted_gps' : 'map_pin');
    try {
      const res = await apiRequest<{ address: ReverseGeocodeAddress }>(
        `/geo/reverse-geocode?lat=${pickedLat}&lon=${pickedLon}`
      );
      applyResolvedAddress(res.address, false);
    } catch {
      // Keep manual fields if reverse-geocode is unavailable offline
    }
  };

  const canAdvance = (): string | null => {
    if (step === 1 && !damageType.trim()) return 'Select a damage category to continue.';
    if (step === 2 && !reviewedSeverity) return 'Select severity to continue.';
    if (step === 3) {
      const latNum = Number(latitude);
      const lonNum = Number(longitude);
      if (!latitude.trim() || !longitude.trim() || Number.isNaN(latNum) || Number.isNaN(lonNum)) {
        return 'Set a valid location (Use my location, search address, or click the map).';
      }
      if (identityDecision === 'same_damage' && !selectedMergeId) {
        return 'Select which existing damage record matches, or choose New damage.';
      }
    }
    return null;
  };

  const handleContinue = () => {
    const issue = canAdvance();
    if (issue) {
      setError(issue);
      return;
    }
    setError(null);
    setStep((s) => (s < 5 ? ((s + 1) as 1 | 2 | 3 | 4 | 5) : s));
  };

  const handleBack = () => {
    setError(null);
    setStep((s) => (s > 1 ? ((s - 1) as 1 | 2 | 3 | 4 | 5) : s));
  };

  const handleSave = async () => {
    if (saving || savedOutcome) return;
    if (!analysis) {
      setError('Upload and process the road image before saving.');
      return;
    }
    const latNum = Number(latitude);
    const lonNum = Number(longitude);
    if (!latitude.trim() || !longitude.trim() || Number.isNaN(latNum) || Number.isNaN(lonNum)) {
      setError('Valid coordinates are required.');
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const topConf = analysis.detections.length > 0 ? analysis.detections[0].confidence : null;
      const predictedSev = analysis.severity_assessment?.predicted_severity || 'Moderate';
      const hasAddressData =
        roadName.trim() || Object.values(addressFields).some((v) => v.trim().length > 0);
      const addressPayload = hasAddressData
        ? {
            house_number: addressFields.house_number.trim() || null,
            road: roadName.trim() || null,
            neighbourhood: addressFields.neighbourhood.trim() || null,
            suburb: addressFields.suburb.trim() || null,
            city: addressFields.city.trim() || null,
            district: addressFields.district.trim() || null,
            state: addressFields.state.trim() || null,
            postcode: addressFields.postcode.trim() || null,
            country: addressFields.country.trim() || null,
          }
        : null;

      const res = await apiRequest<{
        damage: { id: number; damage_code: string; identity_status?: string };
        merged: boolean;
        recurrence_triggered: boolean;
      }>('/damages', {
        method: 'POST',
        body: JSON.stringify({
          latitude: latNum,
          longitude: lonNum,
          gps_accuracy_meters: gpsAccuracy,
          gps_timestamp: gpsTimestamp,
          location_source: locationSource,
          address: addressPayload,
          damage_type: damageType,
          predicted_severity: predictedSev,
          reviewed_severity: reviewedSeverity,
          severity_change_reason:
            reviewedSeverity !== predictedSev ? severityReason.trim() || 'Inspector review override' : null,
          image_path: analysis.image_path,
          annotated_image_path: analysis.annotated_image_path,
          confidence: topConf,
          detection_model: analysis.model_version || 'manual_inspection',
          inference_time_ms: analysis.inference_time_ms,
          detections: analysis.detections,
          road_name: roadName.trim() || null,
          ward_or_zone: zone.trim() || null,
          notes: notes.trim() || null,
          identity_decision: identityDecision,
          merge_damage_id: identityDecision === 'same_damage' ? selectedMergeId : null,
          possible_match_ids: (matches || []).map((m) => m.damage_id),
        }),
      });

      setSavedOutcome({
        damageId: res.damage.id,
        damageCode: res.damage.damage_code,
        merged: res.merged,
        recurrenceTriggered: res.recurrence_triggered,
        identityUncertain: identityDecision === 'not_sure',
      });
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to save observation.');
    } finally {
      setSaving(false);
    }
  };

  const resetWizard = () => {
    setStep(1);
    setDamageType('Pothole');
    setShowMoreTypes(false);
    setReviewedSeverity('Moderate');
    setSeverityReason('');
    setLatitude('');
    setLongitude('');
    setGpsAccuracy(null);
    setGpsTimestamp(null);
    setLocationNotice(null);
    setAddressQuery('');
    setSearchResults([]);
    setRoadName('');
    setZone('');
    setShowAdditionalAddr(false);
    setAddressFields({
      house_number: '',
      neighbourhood: '',
      suburb: '',
      city: '',
      district: '',
      state: '',
      postcode: '',
      country: '',
    });
    setManualEditedFields(new Set());
    setPendingDetectedAddress(null);
    setMatches(null);
    setIdentityDecision('new_damage');
    setSelectedMergeId(null);
    setNotes('');
    setSavedOutcome(null);
    setError(null);
    onResetAll();
  };

  const knownExtraValues = new Set([
    ...PRIMARY_TYPES.map((t) => t.value.toLowerCase()),
    ...EXTRA_TYPES.map((t) => t.value.toLowerCase()),
  ]);
  const modelExtraTypes = extraModelClasses
    .filter((c) => !knownExtraValues.has(c.toLowerCase()))
    .map((c) => ({ value: c, label: c }));

  const latNum = latitude.trim() ? Number(latitude) : null;
  const lonNum = longitude.trim() ? Number(longitude) : null;
  const validCoords =
    latNum !== null && lonNum !== null && !Number.isNaN(latNum) && !Number.isNaN(lonNum);
  const accInfo = gpsAccuracySummary(gpsAccuracy);
  const aiSeverity = analysis?.severity_assessment?.predicted_severity;

  if (savedOutcome) {
    return (
      <Card className="p-6 space-y-4">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-emerald-500">
            <CheckCircle2 className="h-5 w-5" />
          </div>
          <div className="space-y-1">
            <h2 className="text-base font-semibold text-[var(--text-primary)]">
              Observation Saved · <span className="font-mono">{savedOutcome.damageCode}</span>
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              {savedOutcome.merged
                ? `Linked to existing record ${savedOutcome.damageCode}.${savedOutcome.recurrenceTriggered ? ' Marked as Recurring.' : ''}`
                : savedOutcome.identityUncertain
                  ? `Created ${savedOutcome.damageCode} with identity resolution flagged for inspector review.`
                  : `Created new permanent road damage record ${savedOutcome.damageCode}.`}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <Link to={`/damages/${savedOutcome.damageId}`}>
            <Button size="sm">View Damage Record</Button>
          </Link>
          <Link to={`/repairs?damage_id=${savedOutcome.damageId}`}>
            <Button variant="secondary" size="sm">
              Continue in Sequential Review
            </Button>
          </Link>
          <Button variant="ghost" size="sm" onClick={resetWizard}>
            Start Next Observation
          </Button>
        </div>
      </Card>
    );
  }

  return (
    <Card className="p-5 space-y-5">
      {/* Progress Header */}
      <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-3">
        <div>
          <div className="text-[11px] font-medium text-[var(--text-muted)] tabular-nums">
            Step {step} of 5
          </div>
          <h2 className="text-sm font-semibold text-[var(--text-primary)]">
            {step === 1 && 'What did you find?'}
            {step === 2 && 'How severe is it?'}
            {step === 3 && 'Where did you find it?'}
            {step === 4 && 'Anything else we should know?'}
            {step === 5 && 'Ready to save?'}
          </h2>
        </div>

        <div className="flex items-center gap-1.5">
          {[1, 2, 3, 4, 5].map((n) => (
            <span
              key={n}
              className={`h-1.5 w-6 rounded-full transition-colors ${
                n <= step ? 'bg-[var(--accent-bg)]' : 'bg-[var(--border-subtle)]'
              }`}
            />
          ))}
        </div>
      </div>

      {error && <AlertBanner type="error" message={error} onDismiss={() => setError(null)} />}

      {!analysis && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-500">
          Upload and analyze/register the road photo first before final save.
        </div>
      )}

      {/* STEP 1 — Damage Classification */}
      {step === 1 && (
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {PRIMARY_TYPES.map((t) => (
              <button
                key={t.value}
                type="button"
                onClick={() => setDamageType(t.value)}
                className={`rounded-xl border px-4 py-3 text-left text-xs font-medium transition-colors cursor-pointer ${
                  damageType === t.value
                    ? 'border-[var(--text-primary)] bg-[var(--bg-elevated)] text-[var(--text-primary)]'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-secondary)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setShowMoreTypes((v) => !v)}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            {showMoreTypes ? (
              <ChevronDown className="h-3.5 w-3.5" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" />
            )}
            More types
          </button>

          {showMoreTypes && (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {[...EXTRA_TYPES, ...modelExtraTypes].map((t) => (
                <button
                  key={t.value}
                  type="button"
                  onClick={() => setDamageType(t.value)}
                  className={`rounded-xl border px-3 py-2.5 text-left text-xs transition-colors cursor-pointer ${
                    damageType === t.value
                      ? 'border-[var(--text-primary)] bg-[var(--bg-elevated)] font-medium text-[var(--text-primary)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-secondary)] text-[var(--text-secondary)]'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* STEP 2 — Severity */}
      {step === 2 && (
        <div className="space-y-3">
          {aiSeverity && (
            <div className="flex items-center justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3.5 py-2.5 text-xs">
              <span className="text-[var(--text-secondary)]">AI suggested severity</span>
              <SeverityBadge severity={aiSeverity} />
            </div>
          )}

          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            {SEVERITIES.map((sev) => (
              <button
                key={sev}
                type="button"
                onClick={() => setReviewedSeverity(sev)}
                className={`rounded-xl border px-3 py-3 text-center text-xs font-medium transition-colors cursor-pointer ${
                  reviewedSeverity === sev
                    ? 'border-[var(--text-primary)] bg-[var(--bg-elevated)] text-[var(--text-primary)]'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-secondary)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {sev}
              </button>
            ))}
          </div>

          {aiSeverity && reviewedSeverity !== aiSeverity && (
            <div className="space-y-1">
              <label className="block text-[11px] font-medium text-[var(--text-secondary)]">
                Reason for overriding AI estimate (optional)
              </label>
              <input
                type="text"
                value={severityReason}
                onChange={(e) => setSeverityReason(e.target.value)}
                placeholder="e.g. Deep tire-drop depression at junction"
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
              />
            </div>
          )}
        </div>
      )}

      {/* STEP 3 — Location & Identity Matching */}
      {step === 3 && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={handleUseMyLocation}
              disabled={locating}
            >
              {locating ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Crosshair className="h-3.5 w-3.5" />
              )}
              {locating ? 'Detecting location...' : 'Use my location'}
            </Button>

            {validCoords && (
              <span className={`text-[11px] font-medium tabular-nums ${accInfo.toneClass}`}>
                {gpsAccuracy !== null
                  ? accInfo.label
                  : `Pin: ${latNum!.toFixed(5)}, ${lonNum!.toFixed(5)}`}
              </span>
            )}
          </div>

          {locationNotice && (
            <div
              className={`rounded-xl border px-3 py-2 text-[11px] ${
                locationNotice.type === 'error'
                  ? 'border-red-500/30 bg-red-500/10 text-red-500'
                  : locationNotice.type === 'warning'
                    ? 'border-amber-500/30 bg-amber-500/10 text-amber-500'
                    : locationNotice.type === 'success'
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-500'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-secondary)] text-[var(--text-secondary)]'
              }`}
            >
              <div>{locationNotice.text}</div>
              {locationNotice.attribution && (
                <div className="mt-0.5 text-[10px] opacity-75">{locationNotice.attribution}</div>
              )}
              {pendingDetectedAddress && (
                <button
                  type="button"
                  onClick={() => {
                    applyResolvedAddress(pendingDetectedAddress, true);
                    setPendingDetectedAddress(null);
                  }}
                  className="mt-1 underline font-medium cursor-pointer"
                >
                  Apply detected address over edited fields
                </button>
              )}
            </div>
          )}

          {/* Address Search */}
          <div className="space-y-1.5">
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-[var(--text-muted)]" />
                <input
                  type="text"
                  value={addressQuery}
                  onChange={(e) => setAddressQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      void handleAddressSearch();
                    }
                  }}
                  placeholder="Search road or address..."
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] pl-8 pr-3 py-2 text-xs outline-none"
                />
              </div>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => void handleAddressSearch()}
                disabled={searchingAddr}
              >
                {searchingAddr ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Search'}
              </Button>
            </div>

            {searchResults.length > 0 && (
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] divide-y divide-[var(--border-subtle)] max-h-40 overflow-y-auto">
                {searchResults.map((res, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => handlePickSearchResult(res)}
                    className="w-full px-3 py-2 text-left text-xs hover:bg-[var(--bg-elevated)] cursor-pointer"
                  >
                    {res.display_name}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <input
              type="text"
              value={roadName}
              onChange={(e) => {
                markManual('roadName');
                setRoadName(e.target.value);
              }}
              placeholder="Road / street name"
              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
            />
            <input
              type="text"
              value={zone}
              onChange={(e) => {
                markManual('zone');
                setZone(e.target.value);
              }}
              placeholder="Locality / ward (optional)"
              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs outline-none"
            />
          </div>

          {/* Interactive Map Preview */}
          <div className="space-y-1">
            <WizardMapPreview
              latitude={validCoords ? latNum : null}
              longitude={validCoords ? lonNum : null}
              nearbyRoads={nearbyRoads}
              nearbyDamages={matches || []}
              onSelectPoint={(pLat, pLon) => void handleMapPinAdjust(pLat, pLon)}
            />
            <div className="text-[11px] text-[var(--text-muted)]">
              Click anywhere on the map to set or refine the exact defect position.
            </div>
          </div>

          {/* Collapsed Additional Address Details */}
          <div>
            <button
              type="button"
              onClick={() => setShowAdditionalAddr((v) => !v)}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              {showAdditionalAddr ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
              Additional address details
            </button>

            {showAdditionalAddr && (
              <div className="mt-2.5 grid grid-cols-2 gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3">
                <input
                  type="number"
                  step="any"
                  value={latitude}
                  onChange={(e) => {
                    setLatitude(e.target.value);
                    setLocationSource('manual');
                  }}
                  placeholder="Latitude"
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs outline-none tabular-nums"
                />
                <input
                  type="number"
                  step="any"
                  value={longitude}
                  onChange={(e) => {
                    setLongitude(e.target.value);
                    setLocationSource('manual');
                  }}
                  placeholder="Longitude"
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs outline-none tabular-nums"
                />
                {(
                  [
                    ['house_number', 'House / building no.'],
                    ['neighbourhood', 'Neighbourhood'],
                    ['suburb', 'Suburb'],
                    ['city', 'Village / town / city'],
                    ['district', 'District'],
                    ['state', 'State'],
                    ['postcode', 'Postcode / PIN'],
                    ['country', 'Country'],
                  ] as const
                ).map(([key, label]) => (
                  <input
                    key={key}
                    type="text"
                    value={addressFields[key]}
                    onChange={(e) => {
                      markManual(key);
                      const v = e.target.value;
                      setAddressFields((p) => ({ ...p, [key]: v }));
                    }}
                    placeholder={label}
                    className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs outline-none"
                  />
                ))}
              </div>
            )}
          </div>

          {/* Phase 5: Simple Identity Resolution */}
          {validCoords && (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3.5 space-y-3">
              <div className="flex items-center justify-between">
                <div className="text-xs font-semibold text-[var(--text-primary)]">
                  Have we recorded this damage before?
                </div>
                {matchingBusy && (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--text-muted)]" />
                )}
              </div>

              {matches !== null && matches.length === 0 ? (
                <div className="text-xs text-[var(--text-secondary)]">
                  No similar recorded damage found nearby. A new damage record will be created.
                </div>
              ) : (
                matches &&
                matches.length > 0 && (
                  <div className="space-y-2.5">
                    <div className="space-y-2">
                      {matches.map((m) => (
                        <div
                          key={m.damage_id}
                          onClick={() => {
                            setIdentityDecision('same_damage');
                            setSelectedMergeId(m.damage_id);
                          }}
                          className={`flex items-center gap-3 rounded-xl border p-2.5 text-xs cursor-pointer transition-colors ${
                            identityDecision === 'same_damage' && selectedMergeId === m.damage_id
                              ? 'border-[var(--text-primary)] bg-[var(--bg-card)]'
                              : 'border-[var(--border-subtle)] bg-[var(--bg-card)]/60'
                          }`}
                        >
                          {m.latest_image_url ? (
                            <img
                              src={m.latest_image_url}
                              alt={m.damage_code}
                              className="h-12 w-12 shrink-0 rounded-lg object-cover border border-[var(--border-subtle)]"
                            />
                          ) : (
                            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] font-mono text-[10px] text-[var(--text-muted)]">
                              No img
                            </div>
                          )}
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono font-semibold">{m.damage_code}</span>
                              <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                                {m.distance_meters.toFixed(0)} m away
                              </span>
                            </div>
                            <div className="text-[11px] text-[var(--text-secondary)] truncate">
                              {m.damage_type} · {m.road_name || 'Unspecified road'}
                            </div>
                            {m.will_trigger_recurrence && (
                              <div className="mt-0.5 inline-flex items-center gap-1 text-[10px] text-amber-500">
                                <AlertCircle className="h-3 w-3" />
                                Previously repaired — selecting marks as recurring
                              </div>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                      <button
                        type="button"
                        onClick={() => {
                          setIdentityDecision('same_damage');
                          if (!selectedMergeId && matches[0]) {
                            setSelectedMergeId(matches[0].damage_id);
                          }
                        }}
                        className={`rounded-xl border px-3 py-2 text-xs font-medium cursor-pointer ${
                          identityDecision === 'same_damage'
                            ? 'border-[var(--text-primary)] bg-[var(--accent-bg)] text-[var(--accent-fg)]'
                            : 'border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-primary)]'
                        }`}
                      >
                        This is the same damage
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setIdentityDecision('new_damage');
                          setSelectedMergeId(null);
                        }}
                        className={`rounded-xl border px-3 py-2 text-xs font-medium cursor-pointer ${
                          identityDecision === 'new_damage'
                            ? 'border-[var(--text-primary)] bg-[var(--accent-bg)] text-[var(--accent-fg)]'
                            : 'border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-primary)]'
                        }`}
                      >
                        This is new damage
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setIdentityDecision('not_sure');
                          setSelectedMergeId(null);
                        }}
                        className={`rounded-xl border px-3 py-2 text-xs font-medium cursor-pointer ${
                          identityDecision === 'not_sure'
                            ? 'border-amber-500 bg-amber-500/15 text-amber-500'
                            : 'border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]'
                        }`}
                      >
                        I'm not sure
                      </button>
                    </div>
                  </div>
                )
              )}
            </div>
          )}
        </div>
      )}

      {/* STEP 4 — Additional Notes */}
      {step === 4 && (
        <div className="space-y-2">
          <textarea
            rows={4}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Optional field notes (lane impact, water logging, safety hazards)..."
            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2.5 text-xs text-[var(--text-primary)] outline-none resize-none"
          />
          <div className="text-[11px] text-[var(--text-muted)]">
            Notes are optional. Continue when ready to review.
          </div>
        </div>
      )}

      {/* STEP 5 — Review and Save */}
      {step === 5 && (
        <div className="space-y-4">
          <dl className="grid grid-cols-1 gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-4 text-xs sm:grid-cols-2">
            <div>
              <dt className="text-[var(--text-muted)]">Damage Type</dt>
              <dd className="mt-0.5 font-medium text-[var(--text-primary)]">{damageType}</dd>
            </div>
            <div>
              <dt className="text-[var(--text-muted)]">Severity (Inspector Reviewed)</dt>
              <dd className="mt-0.5 flex items-center gap-2">
                <SeverityBadge severity={reviewedSeverity} />
                {aiSeverity && aiSeverity !== reviewedSeverity && (
                  <span className="text-[11px] text-[var(--text-muted)]">
                    (AI: {aiSeverity})
                  </span>
                )}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--text-muted)]">Road / Address</dt>
              <dd className="mt-0.5 font-medium text-[var(--text-primary)]">
                {roadName.trim() || addressFields.city || 'Coordinate pin only'}
                {zone.trim() ? ` · ${zone.trim()}` : ''}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--text-muted)]">GPS Location & Accuracy</dt>
              <dd className="mt-0.5 font-mono text-[11px] tabular-nums">
                {validCoords ? `${latNum!.toFixed(6)}, ${lonNum!.toFixed(6)}` : 'Missing'}{' '}
                {gpsAccuracy !== null && (
                  <span className={`font-sans ${accInfo.toneClass}`}>· {accInfo.label}</span>
                )}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--text-muted)]">Damage Identity</dt>
              <dd className="mt-0.5">
                {identityDecision === 'same_damage' && selectedMergeId ? (
                  <StatusBadge
                    status={`Link to ${
                      matches?.find((m) => m.damage_id === selectedMergeId)?.damage_code ||
                      `#${selectedMergeId}`
                    }`}
                  />
                ) : identityDecision === 'not_sure' ? (
                  <StatusBadge status="Uncertain (Flagged for review)" />
                ) : (
                  <StatusBadge status="New permanent record" />
                )}
              </dd>
            </div>
            {notes.trim() && (
              <div className="sm:col-span-2">
                <dt className="text-[var(--text-muted)]">Notes</dt>
                <dd className="mt-0.5 text-[var(--text-secondary)]">{notes.trim()}</dd>
              </div>
            )}
          </dl>
        </div>
      )}

      {/* Wizard Navigation Footer */}
      <div className="flex items-center justify-between border-t border-[var(--border-subtle)] pt-3">
        <Button type="button" variant="ghost" size="sm" onClick={handleBack} disabled={step === 1}>
          <ArrowLeft className="h-3.5 w-3.5" />
          Back
        </Button>

        {step < 5 ? (
          <Button type="button" size="sm" onClick={handleContinue}>
            Continue
            <ArrowRight className="h-3.5 w-3.5" />
          </Button>
        ) : (
          <Button type="button" size="sm" onClick={() => void handleSave()} disabled={!analysis || saving}>
            {saving ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Saving...
              </>
            ) : (
              'Save observation'
            )}
          </Button>
        )}
      </div>
    </Card>
  );
}
