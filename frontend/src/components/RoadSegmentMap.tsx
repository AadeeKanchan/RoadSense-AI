import React, { useEffect, useState } from 'react';
import {
  CircleMarker,
  MapContainer,
  Polyline,
  TileLayer,
  Tooltip as LeafletTooltip,
  useMap,
  useMapEvents,
} from 'react-leaflet';
import {
  Check,
  ChevronDown,
  ChevronRight,
  Edit3,
  Loader2,
  Map as MapIcon,
  MapPin,
  Search,
  X,
} from 'lucide-react';
import { apiRequest, ApiError } from '../services/api';
import { AlertBanner, Button, StatusBadge } from './ui/Primitives';
import type {
  AddressSearchResult,
  DamageRecord,
  MatchCandidate,
  NearbyRoadWay,
  ReverseGeocodeAddress,
  RoadSegment,
} from '../types';

export function roadSeverityColor(severity: string): string {
  if (severity === 'Critical') return '#EF4444'; // Red
  if (severity === 'High') return '#F97316'; // Orange
  if (severity === 'Moderate') return '#EAB308'; // Yellow
  return '#71717A'; // Neutral grey (Low)
}

export function gpsAccuracySummary(meters: number | null | undefined): {
  label: string;
  toneClass: string;
  needsManualCheck: boolean;
} {
  if (meters === null || meters === undefined || Number.isNaN(meters)) {
    return {
      label: 'Accuracy unavailable',
      toneClass: 'text-[var(--text-muted)]',
      needsManualCheck: false,
    };
  }
  if (meters <= 25) {
    return {
      label: `Good accuracy (±${Math.round(meters)} m)`,
      toneClass: 'text-emerald-500',
      needsManualCheck: false,
    };
  }
  if (meters <= 80) {
    return {
      label: `Moderate accuracy (±${Math.round(meters)} m)`,
      toneClass: 'text-amber-500',
      needsManualCheck: false,
    };
  }
  return {
    label: `Low accuracy (±${Math.round(meters)} m) — verify on map`,
    toneClass: 'text-red-500',
    needsManualCheck: true,
  };
}

export function formatCompactAddress(damage: DamageRecord): string {
  const addr = damage.address;
  const parts: string[] = [];
  if (addr?.neighbourhood) parts.push(addr.neighbourhood);
  if (addr?.suburb && addr.suburb !== addr.neighbourhood) parts.push(addr.suburb);
  else if (damage.ward_or_zone) parts.push(damage.ward_or_zone);
  if (addr?.city) parts.push(addr.city);
  if (addr?.postcode) parts.push(addr.postcode);
  return parts.join(', ');
}

function RecenterMap({ center, zoom }: { center: [number, number]; zoom?: number }) {
  const map = useMap();
  useEffect(() => {
    map.setView(center, zoom ?? map.getZoom(), { animate: true });
  }, [center[0], center[1], zoom, map]);
  return null;
}

function MapClickHandler({
  enabled,
  onPick,
}: {
  enabled: boolean;
  onPick: (lat: number, lon: number) => void;
}) {
  useMapEvents({
    click: (e) => {
      if (enabled) {
        onPick(
          Number(e.latlng.lat.toFixed(6)),
          Number(e.latlng.lng.toFixed(6))
        );
      }
    },
  });
  return null;
}

export function LocationMapSection({
  damage,
  canEdit,
  onUpdated,
}: {
  damage: DamageRecord;
  canEdit: boolean;
  onUpdated: (updated: DamageRecord) => void;
}) {
  const [mapOpen, setMapOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [segment, setSegment] = useState<RoadSegment | null>(null);
  const [nearbyRoads, setNearbyRoads] = useState<NearbyRoadWay[]>([]);
  const [geomChecked, setGeomChecked] = useState(false);

  // Edit state
  const [lat, setLat] = useState(String(damage.latitude));
  const [lon, setLon] = useState(String(damage.longitude));
  const [roadName, setRoadName] = useState(damage.road_name || '');
  const [zone, setZone] = useState(damage.ward_or_zone || '');
  const [postcode, setPostcode] = useState(damage.address?.postcode || '');
  const [city, setCity] = useState(damage.address?.city || '');
  const [editReason, setEditReason] = useState('');
  const [showExtraAddr, setShowExtraAddr] = useState(false);

  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<AddressSearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [okMsg, setOkMsg] = useState<string | null>(null);

  useEffect(() => {
    setLat(String(damage.latitude));
    setLon(String(damage.longitude));
    setRoadName(damage.road_name || '');
    setZone(damage.ward_or_zone || '');
    setPostcode(damage.address?.postcode || '');
    setCity(damage.address?.city || '');
    setSegment(null);
    setGeomChecked(false);
    setEditing(false);
    setErrMsg(null);
    setOkMsg(null);
  }, [damage.id, damage.latitude, damage.longitude]);

  const loadRoadGeometry = async () => {
    try {
      const res = await apiRequest<{
        segment: RoadSegment | null;
        nearby_roads: NearbyRoadWay[];
      }>(`/geo/road-segments/${damage.id}`);
      setSegment(res.segment);
      setNearbyRoads(res.nearby_roads || []);
    } catch {
      setSegment(null);
      setNearbyRoads([]);
    } finally {
      setGeomChecked(true);
    }
  };

  useEffect(() => {
    if ((mapOpen || editing) && !geomChecked) {
      void loadRoadGeometry();
    }
  }, [mapOpen, editing, geomChecked]);

  const handleAddressSearch = async () => {
    if (searchQuery.trim().length < 2) return;
    setSearching(true);
    setErrMsg(null);
    try {
      const res = await apiRequest<{ results: AddressSearchResult[] }>(
        `/geo/search?q=${encodeURIComponent(searchQuery.trim())}&limit=5`
      );
      setSearchResults(res.results);
    } catch (err) {
      setErrMsg(err instanceof ApiError ? err.message : 'Address search failed.');
    } finally {
      setSearching(false);
    }
  };

  const applySearchResult = (item: AddressSearchResult) => {
    setLat(String(item.latitude));
    setLon(String(item.longitude));
    if (item.address.road) setRoadName(item.address.road);
    const loc = item.address.suburb || item.address.neighbourhood || item.address.district;
    if (loc) setZone(loc);
    if (item.address.city) setCity(item.address.city);
    if (item.address.postcode) setPostcode(item.address.postcode);
    setSearchResults([]);
  };

  const handleSaveLocation = async (e: React.FormEvent) => {
    e.preventDefault();
    const latNum = Number(lat);
    const lonNum = Number(lon);
    if (Number.isNaN(latNum) || Number.isNaN(lonNum)) {
      setErrMsg('Valid numeric latitude and longitude are required.');
      return;
    }
    setSaving(true);
    setErrMsg(null);
    setOkMsg(null);
    try {
      const res = await apiRequest<{ damage: DamageRecord }>(`/damages/${damage.id}/location`, {
        method: 'PATCH',
        body: JSON.stringify({
          latitude: latNum,
          longitude: lonNum,
          road_name: roadName.trim() || null,
          ward_or_zone: zone.trim() || null,
          address: {
            ...(damage.address || {}),
            road: roadName.trim() || null,
            suburb: zone.trim() || null,
            city: city.trim() || null,
            postcode: postcode.trim() || null,
          },
          reason: editReason.trim() || 'Inspector location correction',
        }),
      });
      onUpdated(res.damage);
      setEditing(false);
      setGeomChecked(false);
      setOkMsg('Location updated; original GPS capture preserved.');
    } catch (err) {
      setErrMsg(err instanceof ApiError ? err.message : 'Failed to save location.');
    } finally {
      setSaving(false);
    }
  };

  const accInfo = gpsAccuracySummary(damage.gps_accuracy_meters);
  const localityText = formatCompactAddress(damage);
  const activeLat = Number(lat) || damage.latitude;
  const activeLon = Number(lon) || damage.longitude;

  return (
    <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3.5 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1 text-xs min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 font-medium text-[var(--text-primary)]">
              <MapPin className="h-3.5 w-3.5 text-[var(--text-secondary)]" />
              {damage.road_name || 'Unnamed road segment'}
            </span>
            <span className="font-mono text-[11px] text-[var(--text-muted)]">
              {damage.damage_code}
            </span>
            {damage.location_corrected && (
              <StatusBadge status="Location Corrected" />
            )}
          </div>
          {localityText && (
            <div className="text-[11px] text-[var(--text-secondary)]">{localityText}</div>
          )}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-[var(--text-muted)] tabular-nums">
            <span className="font-mono">
              {damage.latitude.toFixed(6)}, {damage.longitude.toFixed(6)}
            </span>
            {damage.gps_accuracy_meters != null && (
              <span className={accInfo.toneClass}>{accInfo.label}</span>
            )}
            {damage.location_corrected &&
              damage.original_latitude != null &&
              damage.original_longitude != null && (
                <span>
                  Original GPS: {damage.original_latitude.toFixed(5)},{' '}
                  {damage.original_longitude.toFixed(5)}
                </span>
              )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => setMapOpen((v) => !v)}
          >
            <MapIcon className="h-3.5 w-3.5" />
            {mapOpen ? 'Hide map' : 'View map'}
          </Button>
          {canEdit && (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => {
                setEditing((v) => !v);
                setMapOpen(true);
              }}
            >
              <Edit3 className="h-3.5 w-3.5" />
              {editing ? 'Close editor' : 'Edit location'}
            </Button>
          )}
        </div>
      </div>

      {errMsg && <AlertBanner type="error" message={errMsg} onDismiss={() => setErrMsg(null)} />}
      {okMsg && <AlertBanner type="success" message={okMsg} onDismiss={() => setOkMsg(null)} />}

      {(mapOpen || editing) && (
        <div className="space-y-3">
          <div className="roadsense-map-subdued relative h-52 w-full overflow-hidden rounded-xl border border-[var(--border-subtle)]">
            <MapContainer
              center={[activeLat, activeLon]}
              zoom={16}
              className="h-full w-full z-10"
              scrollWheelZoom={false}
            >
              <TileLayer
                attribution="&copy; OpenStreetMap contributors"
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              />
              <RecenterMap center={[activeLat, activeLon]} />
              <MapClickHandler
                enabled={editing}
                onPick={(pickedLat, pickedLon) => {
                  setLat(String(pickedLat));
                  setLon(String(pickedLon));
                }}
              />

              {nearbyRoads.map((way) => (
                <Polyline
                  key={`nearby-${way.osm_way_id}`}
                  positions={way.coordinates}
                  pathOptions={{ color: '#71717A', weight: 3, opacity: 0.4 }}
                />
              ))}

              {segment && (
                <Polyline
                  positions={segment.coordinates}
                  pathOptions={{
                    color: roadSeverityColor(segment.max_severity),
                    weight: 7,
                    opacity: 0.9,
                    lineCap: 'round',
                  }}
                />
              )}

              <CircleMarker
                center={[activeLat, activeLon]}
                radius={7}
                pathOptions={{
                  color: '#FAFAFA',
                  fillColor: roadSeverityColor(damage.effective_severity),
                  fillOpacity: 0.95,
                  weight: 2,
                }}
              >
                <LeafletTooltip direction="top">
                  <span className="text-[11px] font-mono">{damage.damage_code}</span>
                </LeafletTooltip>
              </CircleMarker>
            </MapContainer>
          </div>

          {geomChecked && !segment && (
            <div className="text-[11px] text-[var(--text-muted)]">
              Road-segment highlight unavailable from OpenStreetMap here; showing exact coordinate pin.
              {editing ? ' Click on the map to reposition the pin.' : ''}
            </div>
          )}

          {editing && canEdit && (
            <form
              onSubmit={handleSaveLocation}
              className="space-y-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-3 text-xs"
            >
              <div className="flex gap-2">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--text-muted)]" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search street or locality..."
                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] pl-8 pr-2.5 py-1.5 text-xs outline-none"
                  />
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={() => void handleAddressSearch()}
                  disabled={searching}
                >
                  {searching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Find'}
                </Button>
              </div>

              {searchResults.length > 0 && (
                <div className="rounded-lg border border-[var(--border-subtle)] divide-y divide-[var(--border-subtle)] max-h-36 overflow-y-auto">
                  {searchResults.map((res, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => applySearchResult(res)}
                      className="w-full px-2.5 py-1.5 text-left text-[11px] hover:bg-[var(--bg-elevated)] cursor-pointer"
                    >
                      {res.display_name}
                    </button>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  type="text"
                  value={roadName}
                  onChange={(e) => setRoadName(e.target.value)}
                  placeholder="Road / street name"
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-2.5 py-1.5 text-xs outline-none"
                />
                <input
                  type="text"
                  value={zone}
                  onChange={(e) => setZone(e.target.value)}
                  placeholder="Locality / ward / zone"
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-2.5 py-1.5 text-xs outline-none"
                />
              </div>

              <button
                type="button"
                onClick={() => setShowExtraAddr((v) => !v)}
                className="inline-flex items-center gap-1 text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
              >
                {showExtraAddr ? (
                  <ChevronDown className="h-3 w-3" />
                ) : (
                  <ChevronRight className="h-3 w-3" />
                )}
                Coordinates & postal details
              </button>

              {showExtraAddr && (
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="number"
                    step="any"
                    value={lat}
                    onChange={(e) => setLat(e.target.value)}
                    placeholder="Latitude"
                    className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-2.5 py-1.5 text-xs outline-none tabular-nums"
                  />
                  <input
                    type="number"
                    step="any"
                    value={lon}
                    onChange={(e) => setLon(e.target.value)}
                    placeholder="Longitude"
                    className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-2.5 py-1.5 text-xs outline-none tabular-nums"
                  />
                  <input
                    type="text"
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    placeholder="City / town"
                    className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-2.5 py-1.5 text-xs outline-none"
                  />
                  <input
                    type="text"
                    value={postcode}
                    onChange={(e) => setPostcode(e.target.value)}
                    placeholder="PIN / Postcode"
                    className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-2.5 py-1.5 text-xs outline-none"
                  />
                </div>
              )}

              <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <input
                  type="text"
                  value={editReason}
                  onChange={(e) => setEditReason(e.target.value)}
                  placeholder="Reason for correction (optional)..."
                  className="flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-2.5 py-1.5 text-xs outline-none"
                />
                <div className="flex items-center gap-1.5 justify-end">
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => setEditing(false)}
                  >
                    <X className="h-3.5 w-3.5" />
                    Cancel
                  </Button>
                  <Button type="submit" size="sm" disabled={saving}>
                    <Check className="h-3.5 w-3.5" />
                    {saving ? 'Saving...' : 'Save location'}
                  </Button>
                </div>
              </div>
            </form>
          )}
        </div>
      )}
    </div>
  );
}

export function WizardMapPreview({
  latitude,
  longitude,
  nearbyRoads,
  nearbyDamages,
  onSelectPoint,
}: {
  latitude: number | null;
  longitude: number | null;
  nearbyRoads: NearbyRoadWay[];
  nearbyDamages: MatchCandidate[];
  onSelectPoint: (lat: number, lon: number, reverseLookup?: ReverseGeocodeAddress) => void;
}) {
  const center: [number, number] =
    latitude !== null && longitude !== null ? [latitude, longitude] : [23.2599, 77.4126];

  return (
    <div className="roadsense-map-subdued relative h-52 sm:h-60 w-full overflow-hidden rounded-xl border border-[var(--border-subtle)]">
      <MapContainer
        center={center}
        zoom={latitude !== null ? 16 : 12}
        className="h-full w-full z-10"
        scrollWheelZoom={false}
      >
        <TileLayer
          attribution="&copy; OpenStreetMap contributors"
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <RecenterMap center={center} zoom={latitude !== null ? 16 : 12} />
        <MapClickHandler
          enabled
          onPick={(pickedLat, pickedLon) => onSelectPoint(pickedLat, pickedLon)}
        />

        {nearbyRoads.map((way) => (
          <Polyline
            key={way.osm_way_id}
            positions={way.coordinates}
            pathOptions={{ color: '#71717A', weight: 4, opacity: 0.45 }}
          />
        ))}

        {nearbyDamages.map((cand) => (
          <CircleMarker
            key={`cand-${cand.damage_id}`}
            center={[cand.latitude, cand.longitude]}
            radius={5}
            pathOptions={{
              color: '#F59E0B',
              fillColor: '#F59E0B',
              fillOpacity: 0.85,
              weight: 1.5,
            }}
          >
            <LeafletTooltip direction="top">
              <span className="text-[11px] font-mono">
                {cand.damage_code} ({cand.damage_type})
              </span>
            </LeafletTooltip>
          </CircleMarker>
        ))}

        {latitude !== null && longitude !== null && (
          <CircleMarker
            center={[latitude, longitude]}
            radius={8}
            pathOptions={{
              color: '#FAFAFA',
              fillColor: '#EF4444',
              fillOpacity: 0.95,
              weight: 2.5,
            }}
          >
            <LeafletTooltip direction="top">
              <span className="text-[11px]">Selected location (click map to adjust)</span>
            </LeafletTooltip>
          </CircleMarker>
        )}
      </MapContainer>
    </div>
  );
}
