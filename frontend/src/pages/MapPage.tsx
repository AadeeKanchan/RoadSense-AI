import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CircleMarker,
  MapContainer,
  Polyline,
  TileLayer,
  Tooltip as LeafletTooltip,
  useMap,
  useMapEvents,
} from 'react-leaflet';
import { ArrowUpRight, Filter, Layers, MapPin, Search, X } from 'lucide-react';
import { apiRequest, ApiError } from '../services/api';
import { roadSeverityColor } from '../components/RoadSegmentMap';
import {
  AlertBanner,
  Button,
  Card,
  EmptyState,
  LoadingState,
  SeverityBadge,
  StatusBadge,
} from '../components/ui/Primitives';
import type { DamageRecord, RoadSegment, RoadSegmentsResponse } from '../types';

const DEFAULT_CENTER: [number, number] = [23.2516, 77.465];

function MapViewportController({
  center,
  zoom,
  onZoomChange,
}: {
  center: [number, number] | null;
  zoom?: number;
  onZoomChange: (z: number) => void;
}) {
  const map = useMap();
  useMapEvents({
    zoomend: () => onZoomChange(map.getZoom()),
  });

  useEffect(() => {
    if (center) {
      map.flyTo(center, zoom ?? Math.max(map.getZoom(), 14), { duration: 0.4 });
    }
  }, [center, zoom, map]);

  return null;
}

export function MapPage() {
  const [segments, setSegments] = useState<RoadSegment[]>([]);
  const [unmatchedDamages, setUnmatchedDamages] = useState<DamageRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [severity, setSeverity] = useState('');
  const [damageType, setDamageType] = useState('');
  const [status, setStatus] = useState('');
  const [search, setSearch] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [showPinsAlways, setShowPinsAlways] = useState(false);

  const [zoom, setZoom] = useState(13);
  const [flyTarget, setFlyTarget] = useState<{ center: [number, number]; zoom?: number } | null>(
    null
  );
  const [selectedSegment, setSelectedSegment] = useState<RoadSegment | null>(null);
  const [selectedDamage, setSelectedDamage] = useState<DamageRecord | null>(null);

  const fetchRoadMap = async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (severity) params.set('severity', severity);
      if (damageType) params.set('damage_type', damageType);
      if (status) params.set('status', status);
      if (search.trim()) params.set('search', search.trim());
      if (dateFrom) params.set('date_from', dateFrom);
      if (dateTo) params.set('date_to', dateTo);

      const res = await apiRequest<RoadSegmentsResponse>(
        `/geo/road-segments?${params.toString()}`
      );
      setSegments(res.segments);
      setUnmatchedDamages(res.unmatched_damages);

      if (!flyTarget) {
        if (res.segments.length > 0 && res.segments[0].coordinates.length > 0) {
          setFlyTarget({ center: res.segments[0].coordinates[0], zoom: 13 });
        } else if (res.unmatched_damages.length > 0) {
          setFlyTarget({
            center: [res.unmatched_damages[0].latitude, res.unmatched_damages[0].longitude],
            zoom: 13,
          });
        }
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load affected road segments.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchRoadMap();
  }, [severity, damageType, status, dateFrom, dateTo]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void fetchRoadMap();
  };

  const clearFilters = () => {
    setSeverity('');
    setDamageType('');
    setStatus('');
    setSearch('');
    setDateFrom('');
    setDateTo('');
  };

  const allSegmentDamages = segments.flatMap((s) => s.damages);
  const showDetailPins = zoom >= 15 || showPinsAlways;
  const totalDisplayed = allSegmentDamages.length + unmatchedDamages.length;
  const sidePanelOpen = Boolean(selectedSegment || selectedDamage);

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
            Road Condition Map
          </h1>
          <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
            Highlighted affected road segments matched to OpenStreetMap geometry. Click a road to inspect damages.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--text-secondary)]">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-4 rounded-sm bg-red-500" /> Critical
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-4 rounded-sm bg-orange-500" /> High
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-4 rounded-sm bg-yellow-500" /> Moderate
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-4 rounded-sm bg-zinc-500" /> Low
          </span>
          <button
            type="button"
            onClick={() => setShowPinsAlways((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-medium cursor-pointer transition-colors ${
              showPinsAlways
                ? 'border-[var(--text-primary)] bg-[var(--bg-elevated)] text-[var(--text-primary)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]'
            }`}
          >
            <Layers className="h-3 w-3" />
            {showPinsAlways ? 'Pins visible' : 'Show pins'}
          </button>
        </div>
      </div>

      {error && <AlertBanner type="error" message={error} />}

      {/* Filter Bar */}
      <Card className="p-3.5">
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-6">
          <form onSubmit={handleSearchSubmit} className="relative lg:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-[var(--text-muted)]" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search road, zone, or RS-ID..."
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
            value={damageType}
            onChange={(e) => setDamageType(e.target.value)}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
          >
            <option value="">All Defect Types</option>
            <option value="Pothole">Pothole</option>
            <option value="Longitudinal Crack">Longitudinal Crack</option>
            <option value="Transverse Crack">Transverse Crack</option>
            <option value="Alligator Cracking">Alligator Cracking</option>
            <option value="Edge Cracking">Edge Cracking</option>
            <option value="Surface Rutting">Surface Rutting</option>
          </select>

          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-1.5 text-xs text-[var(--text-primary)] outline-none"
          >
            <option value="">All Repair Statuses</option>
            <option value="Reported">Reported</option>
            <option value="Verified">Verified</option>
            <option value="Repair Initiated">Repair Initiated</option>
            <option value="Repaired">Repaired</option>
            <option value="Monitoring">Monitoring</option>
            <option value="Recurring">Recurring</option>
          </select>

          <div className="flex items-center gap-1.5">
            <input
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-2 py-1.5 text-xs text-[var(--text-primary)] outline-none"
              title="From date"
            />
            <Button variant="ghost" size="sm" onClick={clearFilters} title="Clear filters">
              <Filter className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      </Card>

      {!loading && unmatchedDamages.length > 0 && (
        <div className="text-[11px] text-[var(--text-muted)]">
          Road-segment geometry is unavailable from OpenStreetMap for {unmatchedDamages.length}{' '}
          location(s); those defects are displayed as individual point markers instead of fabricated road lines.
        </div>
      )}

      {loading ? (
        <LoadingState label="Matching affected road segments..." />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <Card className={`overflow-hidden ${sidePanelOpen ? 'lg:col-span-8' : 'lg:col-span-12'}`}>
            <div className="roadsense-map-subdued relative h-[520px] w-full">
              <MapContainer
                center={DEFAULT_CENTER}
                zoom={13}
                className="h-full w-full z-10"
              >
                <TileLayer
                  attribution="&copy; OpenStreetMap contributors"
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />
                <MapViewportController
                  center={flyTarget?.center || null}
                  zoom={flyTarget?.zoom}
                  onZoomChange={setZoom}
                />

                {/* Highlighted Affected Road Segments */}
                {segments.map((seg) => {
                  const color = roadSeverityColor(seg.max_severity);
                  const isSel = selectedSegment?.segment_id === seg.segment_id;
                  return (
                    <Polyline
                      key={seg.segment_id}
                      positions={seg.coordinates}
                      pathOptions={{
                        color,
                        weight: isSel ? 10 : 7,
                        opacity: isSel ? 1 : 0.88,
                        lineCap: 'round',
                        lineJoin: 'round',
                      }}
                      eventHandlers={{
                        click: () => {
                          setSelectedSegment(seg);
                          setSelectedDamage(null);
                        },
                      }}
                    >
                      <LeafletTooltip sticky>
                        <div className="text-xs">
                          <div className="font-semibold">{seg.road_name}</div>
                          <div>
                            {seg.damage_count} defect{seg.damage_count === 1 ? '' : 's'} ·{' '}
                            {seg.max_severity} · {seg.length_meters}m stretch
                          </div>
                        </div>
                      </LeafletTooltip>
                    </Polyline>
                  );
                })}

                {/* Individual Damage Markers (when zoomed in / toggled / or road geometry unavailable) */}
                {(showDetailPins ? allSegmentDamages : []).map((d) => {
                  const color = roadSeverityColor(d.effective_severity);
                  return (
                    <CircleMarker
                      key={`pin-${d.id}`}
                      center={[d.latitude, d.longitude]}
                      radius={selectedDamage?.id === d.id ? 8 : 5}
                      pathOptions={{
                        color: '#FAFAFA',
                        fillColor: color,
                        fillOpacity: 0.95,
                        weight: 1.8,
                      }}
                      eventHandlers={{
                        click: () => setSelectedDamage(d),
                      }}
                    >
                      <LeafletTooltip direction="top">
                        <span className="text-[11px] font-mono">
                          {d.damage_code} · {d.damage_type}
                        </span>
                      </LeafletTooltip>
                    </CircleMarker>
                  );
                })}

                {/* Unmatched Damages where OSM road geometry is unavailable */}
                {unmatchedDamages.map((d) => {
                  const color = roadSeverityColor(d.effective_severity);
                  return (
                    <CircleMarker
                      key={`unmatched-${d.id}`}
                      center={[d.latitude, d.longitude]}
                      radius={selectedDamage?.id === d.id ? 9 : 7}
                      pathOptions={{
                        color: '#FAFAFA',
                        fillColor: color,
                        fillOpacity: 0.9,
                        weight: 2,
                        dashArray: '3 3',
                      }}
                      eventHandlers={{
                        click: () => {
                          setSelectedDamage(d);
                          setSelectedSegment(null);
                        },
                      }}
                    >
                      <LeafletTooltip direction="top">
                        <div className="text-xs">
                          <div className="font-mono font-semibold">{d.damage_code}</div>
                          <div>{d.road_name || 'Road geometry unavailable'}</div>
                        </div>
                      </LeafletTooltip>
                    </CircleMarker>
                  );
                })}
              </MapContainer>

              {totalDisplayed === 0 && (
                <div className="pointer-events-none absolute inset-x-4 bottom-4 z-20 flex justify-center">
                  <div className="pointer-events-auto max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)]/95 p-4 text-center shadow-lg backdrop-blur-sm">
                    <EmptyState
                      icon={MapPin}
                      title="No affected roads match this filter"
                      description="Clear filters or record a new geocoded road observation."
                    />
                  </div>
                </div>
              )}
            </div>
          </Card>

          {/* Compact Road Summary or Selected Damage Side Panel */}
          {sidePanelOpen && (
            <Card className="p-5 lg:col-span-4 space-y-4 max-h-[520px] overflow-y-auto">
              {selectedSegment && !selectedDamage && (
                <>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                          {selectedSegment.road_name}
                        </h2>
                        <SeverityBadge severity={selectedSegment.max_severity} />
                      </div>
                      <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                        {selectedSegment.length_meters}m affected stretch ·{' '}
                        {selectedSegment.repair_status_summary}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedSegment(null)}
                      className="rounded-lg p-1 text-[var(--text-muted)] hover:bg-[var(--bg-elevated)] cursor-pointer"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>

                  {/* Compact Severity Distribution */}
                  <div className="grid grid-cols-4 gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-2.5 text-center text-[11px]">
                    {(['Critical', 'High', 'Moderate', 'Low'] as const).map((sev) => (
                      <div key={sev}>
                        <div className="text-[var(--text-muted)]">{sev}</div>
                        <div className="font-semibold tabular-nums">
                          {selectedSegment.severity_counts[sev] || 0}
                        </div>
                      </div>
                    ))}
                  </div>

                  <div className="space-y-2">
                    <div className="text-xs font-medium text-[var(--text-secondary)]">
                      Recorded Damages ({selectedSegment.damage_count})
                    </div>
                    {selectedSegment.damages.map((d) => (
                      <div
                        key={d.id}
                        className="flex items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs"
                      >
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedDamage(d);
                            setFlyTarget({ center: [d.latitude, d.longitude], zoom: 17 });
                          }}
                          className="text-left min-w-0 flex-1 cursor-pointer"
                        >
                          <div className="flex items-center gap-2">
                            <span className="font-mono font-semibold">{d.damage_code}</span>
                            <SeverityBadge severity={d.effective_severity} />
                          </div>
                          <div className="mt-0.5 text-[11px] text-[var(--text-secondary)] truncate">
                            {d.damage_type} · {d.status}
                          </div>
                        </button>
                        <Link
                          to={`/damages/${d.id}`}
                          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2 py-1 text-[11px] hover:bg-[var(--bg-elevated)]"
                        >
                          Open
                        </Link>
                      </div>
                    ))}
                  </div>
                </>
              )}

              {selectedDamage && (
                <>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-sm font-semibold">
                          {selectedDamage.damage_code}
                        </span>
                        {selectedDamage.is_sample_data && (
                          <span className="rounded border border-[var(--border-subtle)] px-1.5 py-0.5 text-[10px] text-[var(--text-muted)]">
                            Sample Data
                          </span>
                        )}
                      </div>
                      <div className="mt-1 text-xs text-[var(--text-secondary)]">
                        {selectedDamage.road_name || 'Unnamed road section'}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedDamage(null)}
                      className="rounded-lg p-1 text-[var(--text-muted)] hover:bg-[var(--bg-elevated)] cursor-pointer"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>

                  {selectedDamage.latest_image_url && (
                    <div className="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)]">
                      <img
                        src={selectedDamage.latest_image_url}
                        alt={selectedDamage.damage_code}
                        className="h-40 w-full object-cover"
                      />
                    </div>
                  )}

                  <div className="flex flex-wrap gap-2">
                    <SeverityBadge severity={selectedDamage.effective_severity} />
                    <StatusBadge status={selectedDamage.status} />
                  </div>

                  <dl className="grid grid-cols-2 gap-3 border-t border-[var(--border-subtle)] pt-3 text-xs">
                    <div>
                      <dt className="text-[var(--text-muted)]">Defect Type</dt>
                      <dd className="mt-0.5 font-medium">{selectedDamage.damage_type}</dd>
                    </div>
                    <div>
                      <dt className="text-[var(--text-muted)]">Risk Score</dt>
                      <dd className="mt-0.5 font-semibold tabular-nums">
                        {selectedDamage.risk_score ?? '-'} / 100
                      </dd>
                    </div>
                    <div className="col-span-2">
                      <dt className="text-[var(--text-muted)]">Coordinates</dt>
                      <dd className="mt-0.5 font-mono text-[11px] tabular-nums">
                        {selectedDamage.latitude.toFixed(6)}, {selectedDamage.longitude.toFixed(6)}
                      </dd>
                    </div>
                  </dl>

                  <div className="flex flex-wrap gap-2 pt-1">
                    <Link to={`/damages/${selectedDamage.id}`} className="flex-1">
                      <Button className="w-full" size="sm">
                        Open Record
                        <ArrowUpRight className="h-3.5 w-3.5" />
                      </Button>
                    </Link>
                    <Link to={`/repairs?damage_id=${selectedDamage.id}`}>
                      <Button variant="secondary" size="sm">
                        Inspect
                      </Button>
                    </Link>
                  </div>
                </>
              )}
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
