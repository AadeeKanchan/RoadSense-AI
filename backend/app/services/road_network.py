"""OpenStreetMap Overpass road-network fetcher & map-matching service.

Fetches genuine OSM road way geometries, caches them locally in SQLite, snaps
damage coordinates onto nearby road centerlines within MAX_SNAP_METERS, and
clips only the supported affected sub-segment around each damage cluster.
Never invents synthetic road geometries when OSM data is unavailable.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone
import requests
from flask import current_app
from app.extensions import db
from app.models import Damage, OsmRoadCache

OVERPASS_ENDPOINTS = (
    [os.getenv("OVERPASS_API_URL")]
    if os.getenv("OVERPASS_API_URL")
    else [
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
        "https://overpass-api.de/api/interpreter",
    ]
)
OVERPASS_USER_AGENT = os.getenv(
    "NOMINATIM_USER_AGENT",
    "RoadSenseAI/1.0 (BTech Road Infrastructure Monitoring Project)",
)
CACHE_DAYS = 7
MAX_SNAP_METERS = 55.0
SEGMENT_BUFFER_METERS = 35.0
SAME_SEGMENT_GAP_METERS = 130.0
MIN_OVERPASS_INTERVAL = 1.1

DRIVABLE_HIGHWAYS = {
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "unclassified",
    "residential",
    "living_street",
    "service",
    "motorway_link",
    "trunk_link",
    "primary_link",
    "secondary_link",
    "tertiary_link",
    "road",
}

SEVERITY_ORDER = {"Low": 1, "Moderate": 2, "High": 3, "Critical": 4}

_overpass_lock = threading.Lock()
_last_overpass_ts = 0.0
_negative_cells: dict[str, float] = {}


def _cell_key(lat: float, lon: float) -> str:
    return f"{round(float(lat), 3):.3f}:{round(float(lon), 3):.3f}"


def _to_local_xy(lat: float, lon: float, ref_lat: float) -> tuple[float, float]:
    cos_lat = max(math.cos(math.radians(ref_lat)), 0.1)
    return lon * 111320.0 * cos_lat, lat * 110540.0


def _project_point_to_polyline(
    lat: float, lon: float, coords: list[list[float]]
) -> tuple[float, float, float]:
    """Return (perpendicular_distance_m, cumulative_s_m, total_length_m)."""
    if len(coords) < 2:
        return float("inf"), 0.0, 0.0

    px, py = _to_local_xy(lat, lon, lat)
    cum_len = 0.0
    best_dist = float("inf")
    best_s = 0.0

    for i in range(len(coords) - 1):
        lat1, lon1 = coords[i][0], coords[i][1]
        lat2, lon2 = coords[i + 1][0], coords[i + 1][1]
        x1, y1 = _to_local_xy(lat1, lon1, lat)
        x2, y2 = _to_local_xy(lat2, lon2, lat)
        dx, dy = x2 - x1, y2 - y1
        seg_len_sq = dx * dx + dy * dy
        seg_len = math.sqrt(seg_len_sq)

        if seg_len_sq <= 1e-9:
            t = 0.0
        else:
            t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg_len_sq))

        proj_x = x1 + t * dx
        proj_y = y1 + t * dy
        dist = math.hypot(px - proj_x, py - proj_y)
        if dist < best_dist:
            best_dist = dist
            best_s = cum_len + t * seg_len

        cum_len += seg_len

    return best_dist, best_s, cum_len


def _clip_polyline(
    coords: list[list[float]], s_start: float, s_end: float, ref_lat: float
) -> list[list[float]]:
    """Extract exact sub-polyline strictly between s_start and s_end meters along coords."""
    if len(coords) < 2:
        return coords

    clipped: list[list[float]] = []
    cum = 0.0

    for i in range(len(coords) - 1):
        lat1, lon1 = coords[i][0], coords[i][1]
        lat2, lon2 = coords[i + 1][0], coords[i + 1][1]
        x1, y1 = _to_local_xy(lat1, lon1, ref_lat)
        x2, y2 = _to_local_xy(lat2, lon2, ref_lat)
        seg_len = math.hypot(x2 - x1, y2 - y1)
        seg_start = cum
        seg_end = cum + seg_len

        if seg_end >= s_start and seg_start <= s_end and seg_len > 1e-6:
            t0 = max(0.0, min(1.0, (s_start - seg_start) / seg_len))
            t1 = max(0.0, min(1.0, (s_end - seg_start) / seg_len))
            p0 = [
                round(lat1 + t0 * (lat2 - lat1), 7),
                round(lon1 + t0 * (lon2 - lon1), 7),
            ]
            p1 = [
                round(lat1 + t1 * (lat2 - lat1), 7),
                round(lon1 + t1 * (lon2 - lon1), 7),
            ]
            if not clipped:
                clipped.append(p0)
            elif math.hypot(clipped[-1][0] - p0[0], clipped[-1][1] - p0[1]) > 1e-7:
                clipped.append(p0)
            if math.hypot(clipped[-1][0] - p1[0], clipped[-1][1] - p1[1]) > 1e-7:
                clipped.append(p1)

        cum = seg_end

    if len(clipped) < 2:
        return coords[:2]
    return clipped


def _query_overpass_batch(
    cells: list[tuple[str, float, float]], radius_m: int = 180
) -> dict[str, list[dict]]:
    """Query Overpass once using a spatial union across all uncached cells."""
    global _last_overpass_ts
    if not cells:
        return {}

    now = time.time()
    active_cells = [
        (ck, lat, lon)
        for ck, lat, lon in cells
        if not (ck in _negative_cells and (now - _negative_cells[ck]) < 600)
    ]
    if not active_cells:
        return {}

    with _overpass_lock:
        elapsed = time.time() - _last_overpass_ts
        if elapsed < MIN_OVERPASS_INTERVAL:
            time.sleep(MIN_OVERPASS_INTERVAL - elapsed)

        clauses = "".join(
            f'way(around:{int(radius_m)},{lat:.6f},{lon:.6f})["highway"];'
            for _, lat, lon in active_cells[:20]
        )
        query = f"[out:json][timeout:8];({clauses});out geom;"
        payload = None
        for ep in OVERPASS_ENDPOINTS:
            try:
                resp = requests.post(
                    ep,
                    data={"data": query},
                    headers={"User-Agent": OVERPASS_USER_AGENT},
                    timeout=10,
                )
                _last_overpass_ts = time.time()
                if not resp.ok:
                    continue
                data = resp.json()
                if isinstance(data, dict) and data.get("remark") and not data.get("elements"):
                    continue
                payload = data
                break
            except (requests.RequestException, ValueError):
                continue

        if payload is None:
            for ck, _, _ in active_cells:
                _negative_cells[ck] = time.time()
            return {}

    by_cell: dict[str, list[dict]] = {ck: [] for ck, _, _ in active_cells}
    for elem in payload.get("elements") or []:
        if elem.get("type") != "way":
            continue
        geom = elem.get("geometry") or []
        if len(geom) < 2:
            continue
        tags = elem.get("tags") or {}
        hw = str(tags.get("highway") or "").lower()
        if hw not in DRIVABLE_HIGHWAYS:
            continue
        coords = [[round(float(pt["lat"]), 7), round(float(pt["lon"]), 7)] for pt in geom]
        lats = [c[0] for c in coords]
        lons = [c[1] for c in coords]
        w_obj = {
            "osm_way_id": int(elem["id"]),
            "road_name": tags.get("name") or tags.get("ref") or None,
            "highway_type": hw,
            "coords": coords,
            "min_lat": min(lats),
            "max_lat": max(lats),
            "min_lon": min(lons),
            "max_lon": max(lons),
        }
        pad = 0.0022
        for ck, clat, clon in active_cells:
            if (
                clat >= w_obj["min_lat"] - pad
                and clat <= w_obj["max_lat"] + pad
                and clon >= w_obj["min_lon"] - pad
                and clon <= w_obj["max_lon"] + pad
            ):
                by_cell[ck].append(w_obj)

    for ck, w_list in by_cell.items():
        if not w_list:
            _negative_cells[ck] = time.time()
    return by_cell


def ensure_ways_cached_for_points(
    points: list[tuple[float, float]], radius_m: int = 180
) -> list[dict]:
    """Load cached OSM road ways around points, batching Overpass lookups cleanly."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=CACHE_DAYS)
    seen_cells: set[str] = set()
    all_ways: dict[int, dict] = {}
    uncached_cells: list[tuple[str, float, float]] = []

    for lat, lon in points:
        ck = _cell_key(lat, lon)
        if ck in seen_cells:
            continue
        seen_cells.add(ck)

        cached_rows = (
            OsmRoadCache.query.filter_by(cell_key=ck)
            .filter(OsmRoadCache.fetched_at >= cutoff)
            .all()
        )
        if cached_rows:
            for row in cached_rows:
                try:
                    coords = json.loads(row.geometry_json)
                except ValueError:
                    continue
                all_ways[row.osm_way_id] = {
                    "osm_way_id": row.osm_way_id,
                    "road_name": row.road_name,
                    "highway_type": row.highway_type,
                    "coords": coords,
                    "min_lat": row.min_lat,
                    "max_lat": row.max_lat,
                    "min_lon": row.min_lon,
                    "max_lon": row.max_lon,
                }
            continue

        pad = 0.0012
        nearby_cached = OsmRoadCache.query.filter(
            OsmRoadCache.max_lat >= lat - pad,
            OsmRoadCache.min_lat <= lat + pad,
            OsmRoadCache.max_lon >= lon - pad,
            OsmRoadCache.min_lon <= lon + pad,
            OsmRoadCache.fetched_at >= cutoff,
        ).all()
        if nearby_cached:
            for row in nearby_cached:
                try:
                    coords = json.loads(row.geometry_json)
                except ValueError:
                    continue
                all_ways[row.osm_way_id] = {
                    "osm_way_id": row.osm_way_id,
                    "road_name": row.road_name,
                    "highway_type": row.highway_type,
                    "coords": coords,
                    "min_lat": row.min_lat,
                    "max_lat": row.max_lat,
                    "min_lon": row.min_lon,
                    "max_lon": row.max_lon,
                }
            continue

        uncached_cells.append((ck, lat, lon))

    allow_network = current_app.config.get(
        "ENABLE_OVERPASS_LOOKUP", not current_app.config.get("TESTING", False)
    )
    if uncached_cells and allow_network:
        fetched_map = _query_overpass_batch(uncached_cells, radius_m=radius_m)
        now_dt = datetime.now(timezone.utc)
        added = False
        for ck, w_list in fetched_map.items():
            for w in w_list:
                all_ways[w["osm_way_id"]] = w
                existing_row = OsmRoadCache.query.filter_by(
                    cell_key=ck, osm_way_id=w["osm_way_id"]
                ).first()
                if not existing_row:
                    db.session.add(
                        OsmRoadCache(
                            cell_key=ck,
                            osm_way_id=w["osm_way_id"],
                            road_name=w["road_name"],
                            highway_type=w["highway_type"],
                            geometry_json=json.dumps(w["coords"]),
                            min_lat=w["min_lat"],
                            max_lat=w["max_lat"],
                            min_lon=w["min_lon"],
                            max_lon=w["max_lon"],
                            fetched_at=now_dt,
                        )
                    )
                    added = True
        if added:
            db.session.commit()

    return list(all_ways.values())


def get_nearby_roads(lat: float, lon: float, radius_m: int = 160) -> dict:
    """Return real nearby OSM road polylines for map previews (never fabricated)."""
    ways = ensure_ways_cached_for_points([(lat, lon)], radius_m=radius_m)
    roads = [
        {
            "osm_way_id": w["osm_way_id"],
            "road_name": w["road_name"],
            "highway_type": w["highway_type"],
            "coordinates": w["coords"],
        }
        for w in ways
    ]
    return {
        "available": len(roads) > 0,
        "roads": roads,
        "attribution": "Road geometry © OpenStreetMap contributors",
    }


def _name_tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    return {
        tok
        for tok in "".join(ch.lower() if ch.isalnum() else " " for ch in text).split()
        if len(tok) >= 3
    }


def build_affected_road_segments(damages: list[Damage], risk_fn=None) -> dict:
    """Match damages onto real OSM ways and clip only supported affected road stretches."""
    if not damages:
        return {
            "segments": [],
            "unmatched_damages": [],
            "geometry_available": True,
            "attribution": "Road geometry © OpenStreetMap contributors",
        }

    points = [(d.latitude, d.longitude) for d in damages]
    ways = ensure_ways_cached_for_points(points)

    by_way: dict[int, list[tuple[float, float, Damage, dict]]] = {}
    unmatched: list[dict] = []

    for d in damages:
        best_way = None
        best_score = float("inf")
        best_s = 0.0
        best_total_len = 0.0
        dmg_tokens = _name_tokens(d.road_name)

        for w in ways:
            # Quick bbox filter (~0.001 deg ~110m)
            if (
                d.latitude < w["min_lat"] - 0.001
                or d.latitude > w["max_lat"] + 0.001
                or d.longitude < w["min_lon"] - 0.001
                or d.longitude > w["max_lon"] + 0.001
            ):
                continue
            dist_m, s_proj, total_len = _project_point_to_polyline(
                d.latitude, d.longitude, w["coords"]
            )
            if dist_m > MAX_SNAP_METERS:
                continue

            # Prefer named road matches when multiple adjacent streets exist within 55m
            way_tokens = _name_tokens(w.get("road_name"))
            overlap = len(dmg_tokens.intersection(way_tokens))
            score = dist_m - (12.0 if overlap > 0 else 0.0)
            if score < best_score:
                best_score = score
                best_way = w
                best_s = s_proj
                best_total_len = total_len

        d_dict = d.to_dict()
        if risk_fn:
            r = risk_fn(d)
            d_dict["risk_score"] = r["risk_score"]
            d_dict["risk_category"] = r["risk_category"]
        latest_obs = d.observations.first()
        d_dict["latest_image_url"] = (
            f"/api/uploads/observations/{latest_obs.image_path}"
            if latest_obs and latest_obs.image_path
            else None
        )

        if best_way is None:
            d_dict["road_geometry_available"] = False
            unmatched.append(d_dict)
        else:
            by_way.setdefault(best_way["osm_way_id"], []).append(
                (best_s, best_total_len, d, {"way": best_way, "damage": d_dict})
            )

    segments: list[dict] = []
    seg_counter = 0

    for way_id, matches in by_way.items():
        matches.sort(key=lambda m: m[0])
        way = matches[0][3]["way"]
        total_len = matches[0][1]

        # Split damages along the same OSM way into separate affected stretches if >130m apart
        clusters: list[list[tuple[float, float, Damage, dict]]] = []
        for m in matches:
            if not clusters or (m[0] - clusters[-1][-1][0]) > SAME_SEGMENT_GAP_METERS:
                clusters.append([m])
            else:
                clusters[-1].append(m)

        for cl in clusters:
            seg_counter += 1
            s_min = max(0.0, cl[0][0] - SEGMENT_BUFFER_METERS)
            s_max = min(total_len, cl[-1][0] + SEGMENT_BUFFER_METERS)
            if s_max - s_min < 25.0 and total_len >= 25.0:
                mid = (s_min + s_max) * 0.5
                s_min = max(0.0, mid - 18.0)
                s_max = min(total_len, mid + 18.0)

            clipped_coords = _clip_polyline(way["coords"], s_min, s_max, ref_lat=cl[0][2].latitude)
            cl_damages = [item[3]["damage"] for item in cl]

            sev_counts = {"Critical": 0, "High": 0, "Moderate": 0, "Low": 0}
            status_counts: dict[str, int] = {}
            max_sev_rank = 0
            max_sev = "Low"
            unresolved_max_rank = 0
            unresolved_max_sev = None

            fallback_road_name = None
            for dd in cl_damages:
                sev = dd["effective_severity"]
                if sev in sev_counts:
                    sev_counts[sev] += 1
                st = dd["status"]
                status_counts[st] = status_counts.get(st, 0) + 1
                rank = SEVERITY_ORDER.get(sev, 1)
                if rank > max_sev_rank:
                    max_sev_rank = rank
                    max_sev = sev
                if st not in ("Repaired", "Monitoring") and rank > unresolved_max_rank:
                    unresolved_max_rank = rank
                    unresolved_max_sev = sev
                if not fallback_road_name and dd.get("road_name"):
                    fallback_road_name = dd["road_name"]

            display_sev = unresolved_max_sev or max_sev
            resolved_count = status_counts.get("Repaired", 0) + status_counts.get("Monitoring", 0)
            active_count = len(cl_damages) - resolved_count
            if active_count == 0:
                repair_summary = "All defects repaired / monitoring"
            elif resolved_count == 0:
                repair_summary = f"{active_count} active defect(s) pending repair"
            else:
                repair_summary = f"{active_count} active · {resolved_count} repaired/monitoring"

            road_title = way.get("road_name") or fallback_road_name or "Unnamed Road Segment"
            segments.append(
                {
                    "segment_id": f"SEG-{way_id}-{seg_counter}",
                    "osm_way_id": way_id,
                    "road_name": road_title,
                    "highway_type": way.get("highway_type"),
                    "coordinates": clipped_coords,
                    "length_meters": round(max(s_max - s_min, 1.0), 1),
                    "max_severity": display_sev,
                    "damage_count": len(cl_damages),
                    "severity_counts": sev_counts,
                    "status_counts": status_counts,
                    "repair_status_summary": repair_summary,
                    "all_repaired": active_count == 0,
                    "damages": cl_damages,
                }
            )

    return {
        "segments": segments,
        "unmatched_damages": unmatched,
        "geometry_available": len(segments) > 0,
        "unmatched_count": len(unmatched),
        "attribution": "Road geometry © OpenStreetMap contributors",
    }
