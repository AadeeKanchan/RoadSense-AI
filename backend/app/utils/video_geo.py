"""Genuine embedded MP4/MOV GPS metadata and GPX track synchronization utilities.

Never infers or fabricates coordinates from video pixels. Associates timestamps
with GPS coordinates only when a verified time relationship exists.
"""

import re
import struct
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from app.utils.geo import validate_coordinates

MAC_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)
ISO6709_RE = re.compile(
    r"([+-]\d{1,3}(?:\.\d+)?)([+-]\d{1,3}(?:\.\d+)?)([+-]\d+(?:\.\d+)?)?"
)


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_iso_datetime(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _iter_iso_boxes(data: bytes, start: int = 0, end: int | None = None):
    limit = len(data) if end is None else min(end, len(data))
    pos = start
    while pos + 8 <= limit:
        size = int.from_bytes(data[pos : pos + 4], "big")
        box_type = data[pos + 4 : pos + 8]
        header_len = 8
        if size == 1:
            if pos + 16 > limit:
                break
            size = int.from_bytes(data[pos + 8 : pos + 16], "big")
            header_len = 16
        elif size == 0:
            size = limit - pos
        if size < header_len or pos + size > limit:
            break
        yield box_type, pos + header_len, pos + size
        pos += size


def _extract_mvhd_creation_time(payload: bytes) -> datetime | None:
    if len(payload) < 8:
        return None
    version = payload[0]
    if version == 0 and len(payload) >= 8:
        secs = struct.unpack(">I", payload[4:8])[0]
    elif version == 1 and len(payload) >= 12:
        secs = struct.unpack(">Q", payload[4:12])[0]
    else:
        return None
    if secs <= 0:
        return None
    # Sanity range: 1990-01-01 to 2100-01-01
    dt = MAC_EPOCH + timedelta(seconds=int(secs))
    if not (1990 <= dt.year <= 2100):
        return None
    return dt


def extract_embedded_video_metadata(video_path: Path) -> dict:
    """Inspect MP4/MOV ISO-BMFF container boxes for genuine ©xyz GPS & creation_time."""
    result: dict = {
        "has_embedded_gps": False,
        "latitude": None,
        "longitude": None,
        "altitude": None,
        "recording_start_time": None,
        "source_tag": None,
    }
    ext = video_path.suffix.lower()
    if ext not in {".mp4", ".mov"}:
        return result

    file_size = video_path.stat().st_size
    # Read up to 16 MB or scan top-level boxes selectively so large files don't blow memory
    moov_bytes = b""
    try:
        with video_path.open("rb") as f:
            offset = 0
            while offset + 8 <= file_size:
                f.seek(offset)
                hdr = f.read(16)
                if len(hdr) < 8:
                    break
                size = int.from_bytes(hdr[:4], "big")
                box_type = hdr[4:8]
                if size == 1 and len(hdr) == 16:
                    size = int.from_bytes(hdr[8:16], "big")
                elif size == 0:
                    size = file_size - offset
                if size < 8 or offset + size > file_size:
                    break
                if box_type == b"moov":
                    if size <= 16 * 1024 * 1024:
                        f.seek(offset)
                        moov_bytes = f.read(size)
                    break
                offset += size
    except OSError:
        return result

    if not moov_bytes:
        return result

    # Scan moov children
    for box_type, c_start, c_end in _iter_iso_boxes(moov_bytes, 8, len(moov_bytes)):
        if box_type == b"mvhd" and result["recording_start_time"] is None:
            dt = _extract_mvhd_creation_time(moov_bytes[c_start:c_end])
            if dt:
                result["recording_start_time"] = dt.isoformat()
        elif box_type in {b"udta", b"meta"}:
            sub_start = c_start + (4 if box_type == b"meta" else 0)
            chunk = moov_bytes[sub_start:c_end]
            decoded = chunk.decode("latin-1", errors="ignore")
            m = ISO6709_RE.search(decoded)
            if m:
                try:
                    lat, lon = validate_coordinates(float(m.group(1)), float(m.group(2)))
                    # Guard against spurious (0.0, 0.0) sentinel tags unless genuine
                    if abs(lat) > 0.0001 or abs(lon) > 0.0001:
                        result["has_embedded_gps"] = True
                        result["latitude"] = round(lat, 7)
                        result["longitude"] = round(lon, 7)
                        result["source_tag"] = "moov.udta.xyz"
                        if m.group(3):
                            try:
                                result["altitude"] = round(float(m.group(3)), 2)
                            except ValueError:
                                pass
                except ValueError:
                    pass
    return result


def parse_gpx_bytes(raw_bytes: bytes) -> dict:
    """Parse GPX track points with timestamps safely without external XML entities."""
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("GPX file must be UTF-8 encoded XML.") from exc

    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("GPX XML contains disallowed DTD or entity declarations.")

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid GPX XML syntax: {exc}") from exc

    def _local_name(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    if _local_name(root.tag) != "gpx":
        raise ValueError("XML file is not a valid GPX document (<gpx> root missing).")

    points: list[dict] = []
    missing_time_count = 0
    for elem in root.iter():
        lname = _local_name(elem.tag)
        if lname not in {"trkpt", "wpt", "rtept"}:
            continue
        raw_lat = elem.attrib.get("lat")
        raw_lon = elem.attrib.get("lon")
        if raw_lat is None or raw_lon is None:
            continue
        try:
            lat, lon = validate_coordinates(float(raw_lat), float(raw_lon))
        except ValueError:
            continue

        time_val: datetime | None = None
        acc_m: float | None = None
        for child in elem:
            cname = _local_name(child.tag)
            if cname == "time" and child.text:
                time_val = parse_iso_datetime(child.text)
            elif cname == "hdop" and child.text:
                try:
                    # Conservative meter estimate only from explicit HDOP if provided
                    hdop = float(child.text.strip())
                    if 0.0 < hdop <= 50.0:
                        acc_m = round(hdop * 5.0, 1)
                except ValueError:
                    pass

        if time_val is None:
            missing_time_count += 1
            continue

        points.append(
            {
                "lat": round(lat, 7),
                "lon": round(lon, 7),
                "time": time_val.isoformat(),
                "accuracy_meters": acc_m,
            }
        )

    points.sort(key=lambda p: p["time"])
    if not points:
        if missing_time_count > 0:
            raise ValueError(
                "GPX track contains coordinates without <time> timestamps; cannot synchronize video timestamps reliably."
            )
        raise ValueError("GPX file contains no valid timestamped trackpoints.")

    return {
        "point_count": len(points),
        "start_time": points[0]["time"],
        "end_time": points[-1]["time"],
        "points": points,
    }


def resolve_gps_for_timestamp(
    offset_seconds: float,
    recording_start_time: datetime | None,
    gpx_points: list[dict] | None,
    embedded_meta: dict | None,
    manual_location: dict | None,
    max_interp_gap_seconds: float = 30.0,
) -> dict:
    """Resolve GPS position at video offset_seconds without fabricating coordinates.

    Returns dict with:
      latitude, longitude, gps_accuracy_meters, gps_timestamp, location_source, sync_status
    """
    # 1. Try synchronized GPX track first when a reliable time relationship exists
    recording_start_time = ensure_utc(recording_start_time)
    if gpx_points:
        if recording_start_time is None:
            # Explicit refusal to guess offset without a verified video start timestamp
            pass
        else:
            target_dt = recording_start_time + timedelta(seconds=float(offset_seconds))
            parsed_pts: list[tuple[datetime, dict]] = []
            for p in gpx_points:
                dt = parse_iso_datetime(p.get("time"))
                if dt is not None:
                    parsed_pts.append((dt, p))

            if parsed_pts:
                gpx_start = parsed_pts[0][0]
                gpx_end = parsed_pts[-1][0]
                tolerance = timedelta(seconds=15)
                if (gpx_start - tolerance) <= target_dt <= (gpx_end + tolerance):
                    # Exact or linearly interpolated bracket
                    before_pt = None
                    after_pt = None
                    for dt, pt in parsed_pts:
                        if dt <= target_dt:
                            before_pt = (dt, pt)
                        if dt >= target_dt and after_pt is None:
                            after_pt = (dt, pt)

                    if before_pt and after_pt:
                        span = (after_pt[0] - before_pt[0]).total_seconds()
                        if span == 0:
                            lat, lon = before_pt[1]["lat"], before_pt[1]["lon"]
                            acc = before_pt[1].get("accuracy_meters")
                        elif span <= max_interp_gap_seconds:
                            ratio = (target_dt - before_pt[0]).total_seconds() / span
                            lat = before_pt[1]["lat"] + ratio * (after_pt[1]["lat"] - before_pt[1]["lat"])
                            lon = before_pt[1]["lon"] + ratio * (after_pt[1]["lon"] - before_pt[1]["lon"])
                            acc = before_pt[1].get("accuracy_meters") or after_pt[1].get("accuracy_meters")
                        else:
                            return {
                                "latitude": None,
                                "longitude": None,
                                "gps_accuracy_meters": None,
                                "gps_timestamp": None,
                                "location_source": "unavailable",
                                "sync_status": "gpx_gap_too_large",
                            }
                        return {
                            "latitude": round(lat, 7),
                            "longitude": round(lon, 7),
                            "gps_accuracy_meters": acc,
                            "gps_timestamp": target_dt.isoformat(),
                            "location_source": "gpx_track",
                            "sync_status": "synced",
                        }

                    # Within 15s tolerance edge
                    edge = before_pt or after_pt
                    if edge and abs((target_dt - edge[0]).total_seconds()) <= 15.0:
                        return {
                            "latitude": edge[1]["lat"],
                            "longitude": edge[1]["lon"],
                            "gps_accuracy_meters": edge[1].get("accuracy_meters"),
                            "gps_timestamp": target_dt.isoformat(),
                            "location_source": "gpx_track",
                            "sync_status": "synced_edge",
                        }

    # 2. Fall back to embedded container GPS if genuinely present
    if embedded_meta and embedded_meta.get("has_embedded_gps"):
        lat = embedded_meta.get("latitude")
        lon = embedded_meta.get("longitude")
        if lat is not None and lon is not None:
            ts = None
            if recording_start_time:
                ts = (recording_start_time + timedelta(seconds=float(offset_seconds))).isoformat()
            return {
                "latitude": lat,
                "longitude": lon,
                "gps_accuracy_meters": None,
                "gps_timestamp": ts,
                "location_source": "embedded_gps",
                "sync_status": "embedded_static",
            }

    # 3. Fall back to explicit manual coordinates if provided by inspector
    if manual_location and manual_location.get("latitude") is not None and manual_location.get("longitude") is not None:
        return {
            "latitude": float(manual_location["latitude"]),
            "longitude": float(manual_location["longitude"]),
            "gps_accuracy_meters": manual_location.get("gps_accuracy_meters"),
            "gps_timestamp": manual_location.get("gps_timestamp"),
            "location_source": "manual",
            "sync_status": "manual_fallback",
        }

    return {
        "latitude": None,
        "longitude": None,
        "gps_accuracy_meters": None,
        "gps_timestamp": None,
        "location_source": "unavailable",
        "sync_status": "no_gps",
    }


def evaluate_gpx_sync_status(
    gpx_parsed: dict | None,
    recording_start_time: datetime | None,
    duration_seconds: float,
) -> dict:
    """Assess whether GPX track timestamps overlap the video timeline."""
    if not gpx_parsed:
        return {"has_gpx": False, "status": "none", "message": None}

    gpx_start = parse_iso_datetime(gpx_parsed.get("start_time"))
    gpx_end = parse_iso_datetime(gpx_parsed.get("end_time"))
    if not gpx_start or not gpx_end:
        return {
            "has_gpx": True,
            "status": "timestamp_mismatch",
            "message": "GPX track has invalid timestamps.",
        }

    recording_start_time = ensure_utc(recording_start_time)
    if recording_start_time is None:
        return {
            "has_gpx": True,
            "status": "timestamp_mismatch",
            "message": (
                "Video recording start timestamp could not be determined from metadata or form input; "
                "GPX points cannot be aligned reliably without risking incorrect locations."
            ),
        }

    vid_start = recording_start_time
    vid_end = recording_start_time + timedelta(seconds=max(duration_seconds, 1.0))
    tolerance = timedelta(seconds=15)
    overlaps = not (vid_end < (gpx_start - tolerance) or vid_start > (gpx_end + tolerance))

    if not overlaps:
        return {
            "has_gpx": True,
            "status": "timestamp_mismatch",
            "message": (
                f"GPX track window ({gpx_start.isoformat()} to {gpx_end.isoformat()}) does not overlap "
                f"video window ({vid_start.isoformat()} to {vid_end.isoformat()}). "
                "GPX coordinates were NOT applied."
            ),
        }

    return {
        "has_gpx": True,
        "status": "synced",
        "message": f"Synchronized {gpx_parsed['point_count']} GPX trackpoints to video timestamps.",
    }
