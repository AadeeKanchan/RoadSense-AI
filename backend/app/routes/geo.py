from datetime import datetime
from flask import Blueprint, jsonify, request
from app.extensions import db
from app.models import Damage
from app.services import compute_damage_risk, get_settings_dict
from app.services.geocoding import GeocodingError, reverse_geocode, search_addresses
from app.services.road_network import build_affected_road_segments, get_nearby_roads
from app.utils.geo import validate_coordinates
from app.utils.security import rate_limit, require_auth

geo_bp = Blueprint("geo", __name__, url_prefix="/api/geo")


@geo_bp.get("/reverse-geocode")
@require_auth
@rate_limit(max_requests=30, window_seconds=60)
def reverse_geocode_endpoint():
    lat_raw = request.args.get("lat")
    lon_raw = request.args.get("lon")
    try:
        lat, lon = validate_coordinates(lat_raw, lon_raw)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        address = reverse_geocode(lat, lon)
    except GeocodingError as exc:
        return jsonify({"error": str(exc)}), 502

    return jsonify(
        {
            "latitude": lat,
            "longitude": lon,
            "address": address,
        }
    )


@geo_bp.get("/search")
@require_auth
@rate_limit(max_requests=30, window_seconds=60)
def search_address_endpoint():
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"results": []})
    limit = min(int(request.args.get("limit", 5)), 8)
    try:
        results = search_addresses(q, limit=limit)
    except GeocodingError as exc:
        return jsonify({"error": str(exc), "results": []}), 502

    return jsonify({"results": results})


@geo_bp.get("/roads")
@require_auth
def get_roads_around():
    lat_raw = request.args.get("lat")
    lon_raw = request.args.get("lon")
    try:
        lat, lon = validate_coordinates(lat_raw, lon_raw)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    radius = min(max(int(float(request.args.get("radius", 160))), 40), 400)
    return jsonify(get_nearby_roads(lat, lon, radius_m=radius))


@geo_bp.get("/road-segments")
@require_auth
def get_affected_road_segments():
    settings = get_settings_dict()
    query = Damage.query

    severity = request.args.get("severity")
    if severity:
        query = query.filter(
            (Damage.reviewed_severity == severity)
            | ((Damage.reviewed_severity.is_(None)) & (Damage.initial_severity == severity))
        )

    damage_type = request.args.get("damage_type")
    if damage_type:
        query = query.filter(Damage.damage_type == damage_type)

    status = request.args.get("status")
    if status:
        query = query.filter(Damage.status == status)

    search = (request.args.get("search") or "").strip()
    if search:
        like_term = f"%{search}%"
        query = query.filter(
            (Damage.damage_code.ilike(like_term))
            | (Damage.road_name.ilike(like_term))
            | (Damage.ward_or_zone.ilike(like_term))
            | (Damage.damage_type.ilike(like_term))
        )

    date_from = request.args.get("date_from")
    if date_from:
        try:
            query = query.filter(Damage.last_observed_at >= datetime.fromisoformat(date_from))
        except ValueError:
            pass

    date_to = request.args.get("date_to")
    if date_to:
        try:
            query = query.filter(Damage.last_observed_at <= datetime.fromisoformat(date_to))
        except ValueError:
            pass

    rows = query.order_by(Damage.last_observed_at.desc()).all()
    payload = build_affected_road_segments(
        rows, risk_fn=lambda d: compute_damage_risk(d, settings)
    )
    return jsonify(payload)


@geo_bp.get("/road-segments/<int:damage_id>")
@require_auth
def get_damage_road_segment(damage_id: int):
    dmg = db.session.get(Damage, damage_id)
    if not dmg:
        return jsonify({"error": "Damage record not found."}), 404

    payload = build_affected_road_segments([dmg])
    seg = payload["segments"][0] if payload["segments"] else None
    nearby = get_nearby_roads(dmg.latitude, dmg.longitude, radius_m=150)
    return jsonify(
        {
            "damage_id": dmg.id,
            "segment": seg,
            "geometry_available": seg is not None,
            "nearby_roads": nearby["roads"],
            "attribution": payload["attribution"],
        }
    )
