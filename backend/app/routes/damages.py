import json
from datetime import datetime, timezone
from pathlib import Path
from flask import Blueprint, abort, current_app, jsonify, request
from app.extensions import db
from app.models import (
    DAMAGE_STATUSES,
    Damage,
    DamageHistory,
    Notification,
    Observation,
    Repair,
    SEVERITY_LEVELS,
    VideoDamageCandidate,
)
from app.services import (
    compute_damage_risk,
    find_matching_damages,
    generate_next_damage_code,
    get_settings_dict,
)
from app.services.notification_service import (
    notify_damage_created,
    notify_damage_merged,
    notify_damage_reviewed,
)
from app.utils.files import resolve_safe_upload_path
from app.utils.geo import validate_coordinates
from app.utils.security import get_current_user, require_auth, require_roles

damages_bp = Blueprint("damages", __name__, url_prefix="/api/damages")

SEVERITY_ORDER = {"Low": 1, "Moderate": 2, "High": 3, "Critical": 4}


@damages_bp.get("")
@require_auth
def list_damages():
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

    recurring_only = request.args.get("recurring_only")
    if recurring_only in ("1", "true", "yes"):
        query = query.filter(
            (Damage.recurrence_count > 0) | (Damage.status == "Recurring")
        )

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
            query = query.filter(
                Damage.last_observed_at >= datetime.fromisoformat(date_from)
            )
        except ValueError:
            pass

    date_to = request.args.get("date_to")
    if date_to:
        try:
            query = query.filter(
                Damage.last_observed_at <= datetime.fromisoformat(date_to)
            )
        except ValueError:
            pass

    rows = query.order_by(Damage.last_observed_at.desc()).all()
    items = []
    for dmg in rows:
        item = dmg.to_dict()
        risk = compute_damage_risk(dmg, settings)
        item["risk_score"] = risk["risk_score"]
        item["risk_category"] = risk["risk_category"]
        item["risk_factors"] = risk["factors"]
        latest_obs = dmg.observations.first()
        item["latest_image_url"] = (
            f"/api/uploads/observations/{latest_obs.image_path}"
            if latest_obs and latest_obs.image_path
            else None
        )
        items.append(item)

    sort_by = request.args.get("sort_by", "last_observed")
    if sort_by == "risk":
        items.sort(key=lambda x: -x["risk_score"])

    return jsonify({"damages": items, "total": len(items)})


@damages_bp.post("/match-candidates")
@require_auth
def match_candidates():
    data = request.get_json(silent=True) or {}
    try:
        lat, lon = validate_coordinates(data.get("latitude"), data.get("longitude"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    damage_type = (data.get("damage_type") or "Pothole").strip()
    image_name = data.get("image_path")
    image_path = None
    if image_name:
        obs_dir = Path(current_app.config["OBSERVATIONS_UPLOAD_DIR"])
        image_path = resolve_safe_upload_path(obs_dir, image_name)

    result = find_matching_damages(lat, lon, damage_type, image_path)
    return jsonify(result)


@damages_bp.post("")
@require_roles("ADMIN", "INSPECTOR", "PUBLIC")
def create_or_merge_damage():
    user = get_current_user()
    data = request.get_json(silent=True) or {}

    try:
        lat, lon = validate_coordinates(data.get("latitude"), data.get("longitude"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    damage_type = (data.get("damage_type") or "").strip()
    if not damage_type:
        return jsonify({"error": "Damage type is required."}), 400

    predicted_severity = (data.get("predicted_severity") or "Moderate").strip()
    if predicted_severity not in SEVERITY_LEVELS:
        return jsonify({"error": f"Severity must be one of {', '.join(SEVERITY_LEVELS)}."}), 400

    reviewed_severity = data.get("reviewed_severity")
    if reviewed_severity and reviewed_severity not in SEVERITY_LEVELS:
        return jsonify({"error": "Invalid reviewed severity."}), 400

    image_path = data.get("image_path")
    annotated_image_path = data.get("annotated_image_path")
    obs_dir = Path(current_app.config["OBSERVATIONS_UPLOAD_DIR"])
    if image_path and not resolve_safe_upload_path(obs_dir, image_path):
        return jsonify({"error": "Invalid observation image reference."}), 400
    if annotated_image_path and not resolve_safe_upload_path(obs_dir, annotated_image_path):
        return jsonify({"error": "Invalid annotated image reference."}), 400

    road_name = (data.get("road_name") or "").strip() or None
    ward_or_zone = (data.get("ward_or_zone") or "").strip() or None
    notes = (data.get("notes") or "").strip() or None
    confidence = data.get("confidence")
    detection_model = (data.get("detection_model") or "manual_inspection").strip()
    inference_time_ms = data.get("inference_time_ms")
    detections = data.get("detections") or []
    merge_damage_id = data.get("merge_damage_id")
    identity_decision = (data.get("identity_decision") or "").strip().lower()
    possible_match_ids = data.get("possible_match_ids") or []
    location_source = (data.get("location_source") or "").strip() or None

    gps_accuracy_raw = data.get("gps_accuracy_meters")
    gps_accuracy = None
    if gps_accuracy_raw is not None and gps_accuracy_raw != "":
        try:
            gps_accuracy = float(gps_accuracy_raw)
            if gps_accuracy < 0:
                return jsonify({"error": "GPS accuracy cannot be negative."}), 400
        except (TypeError, ValueError):
            return jsonify({"error": "GPS accuracy must be numeric."}), 400

    gps_ts = None
    gps_ts_raw = data.get("gps_timestamp")
    if gps_ts_raw:
        try:
            gps_ts = datetime.fromisoformat(str(gps_ts_raw).replace("Z", "+00:00"))
        except ValueError:
            return jsonify({"error": "Invalid gps_timestamp ISO format."}), 400

    address_payload = data.get("address")
    address_json = None
    if isinstance(address_payload, dict):
        cleaned_addr = {
            k: (v.strip() if isinstance(v, str) else v)
            for k, v in address_payload.items()
            if v is not None and v != ""
        }
        if cleaned_addr:
            address_json = json.dumps(cleaned_addr)

    now = datetime.now(timezone.utc)
    recurrence_triggered = False

    if merge_damage_id is not None:
        dmg = Damage.query.get_or_404(int(merge_damage_id))
        dmg.last_observed_at = now
        if road_name and not dmg.road_name:
            dmg.road_name = road_name
        if ward_or_zone and not dmg.ward_or_zone:
            dmg.ward_or_zone = ward_or_zone
        if address_json and not dmg.address_json:
            dmg.address_json = address_json
        if gps_accuracy is not None and dmg.gps_accuracy_meters is None:
            dmg.gps_accuracy_meters = gps_accuracy

        # If previously repaired or under post-repair monitoring, mark as Recurring
        if dmg.status in ("Repaired", "Monitoring"):
            dmg.recurrence_count = (dmg.recurrence_count or 0) + 1
            dmg.status = "Recurring"
            recurrence_triggered = True
            db.session.add(
                DamageHistory(
                    damage_id=dmg.id,
                    event_type="RECURRING_DETECTED",
                    description=(
                        f"New observation matched {dmg.damage_code} after earlier repair; "
                        f"recurrence count is now {dmg.recurrence_count}."
                    ),
                    actor_id=user.id,
                    timestamp=now,
                )
            )
        else:
            db.session.add(
                DamageHistory(
                    damage_id=dmg.id,
                    event_type="OBSERVATION_ADDED",
                    description=f"Follow-up observation linked to {dmg.damage_code}.",
                    actor_id=user.id,
                    timestamp=now,
                )
            )

        # Escalate reviewed/initial severity only if inspector explicitly selected higher
        chosen_sev = reviewed_severity or predicted_severity
        if SEVERITY_ORDER.get(chosen_sev, 0) > SEVERITY_ORDER.get(dmg.effective_severity, 0):
            dmg.reviewed_severity = chosen_sev
            dmg.severity_reviewer_id = user.id
            dmg.severity_reviewed_at = now
            dmg.severity_change_reason = "Escalated from follow-up observation."
    else:
        damage_code = generate_next_damage_code()
        initial_status = "Reported" if user.role == "PUBLIC" else "Verified"
        identity_status = "Uncertain" if identity_decision == "not_sure" else "Confirmed"
        resolved_loc_source = location_source or (
            "device_gps" if gps_accuracy is not None else "manual"
        )
        dmg = Damage(
            damage_code=damage_code,
            damage_type=damage_type,
            road_name=road_name,
            ward_or_zone=ward_or_zone,
            latitude=lat,
            longitude=lon,
            original_latitude=lat,
            original_longitude=lon,
            location_corrected=False,
            location_source=resolved_loc_source,
            gps_accuracy_meters=gps_accuracy,
            address_json=address_json,
            identity_status=identity_status,
            initial_severity=predicted_severity,
            reviewed_severity=reviewed_severity if reviewed_severity != predicted_severity else None,
            severity_reviewer_id=user.id if reviewed_severity and reviewed_severity != predicted_severity else None,
            severity_reviewed_at=now if reviewed_severity and reviewed_severity != predicted_severity else None,
            severity_change_reason=(
                data.get("severity_change_reason")
                if reviewed_severity and reviewed_severity != predicted_severity
                else None
            ),
            status=initial_status,
            first_observed_at=now,
            last_observed_at=now,
            created_by_id=user.id,
        )
        db.session.add(dmg)
        db.session.flush()
        db.session.add(
            DamageHistory(
                damage_id=dmg.id,
                event_type="CREATED",
                description=(
                    f"Permanent record {damage_code} created ({damage_type}, "
                    f"{dmg.effective_severity} severity)."
                ),
                actor_id=user.id,
                timestamp=now,
            )
        )
        if identity_status == "Uncertain":
            db.session.add(
                DamageHistory(
                    damage_id=dmg.id,
                    event_type="IDENTITY_PENDING",
                    description=(
                        "Observer selected 'I\\'m not sure' during nearby identity check; "
                        "flagged for later inspector resolution without auto-merging."
                    ),
                    actor_id=user.id,
                    metadata_json=json.dumps({"possible_match_ids": possible_match_ids})
                    if possible_match_ids
                    else None,
                    timestamp=now,
                )
            )

    obs = Observation(
        damage_id=dmg.id,
        image_path=image_path,
        annotated_image_path=annotated_image_path,
        damage_type=damage_type,
        confidence=float(confidence) if confidence is not None else None,
        bbox_json=json.dumps(detections) if detections else None,
        detection_model=detection_model,
        inference_time_ms=float(inference_time_ms) if inference_time_ms is not None else None,
        predicted_severity=predicted_severity,
        latitude=lat,
        longitude=lon,
        gps_accuracy_meters=gps_accuracy,
        gps_timestamp=gps_ts,
        road_name=road_name,
        address_json=address_json,
        notes=notes,
        observed_by_id=user.id,
        observed_at=now,
    )
    db.session.add(obs)
    db.session.commit()

    try:
        if merge_damage_id is not None:
            notify_damage_merged(dmg, user, recurrence_triggered)
        else:
            notify_damage_created(
                dmg,
                user,
                possible_match_count=len(possible_match_ids),
                identity_uncertain=(dmg.identity_status == "Uncertain"),
            )
        db.session.commit()
    except Exception:
        db.session.rollback()

    return (
        jsonify(
            {
                "damage": dmg.to_dict(),
                "observation": obs.to_dict(),
                "merged": merge_damage_id is not None,
                "recurrence_triggered": recurrence_triggered,
            }
        ),
        201 if merge_damage_id is None else 200,
    )


@damages_bp.get("/<int:damage_id>")
@require_auth
def get_damage_detail(damage_id: int):
    user = get_current_user()
    dmg = db.session.get(Damage, damage_id)
    if not dmg:
        abort(404, description="Damage record not found.")
    settings = get_settings_dict()
    risk = compute_damage_risk(dmg, settings)
    dsh = float(settings.get("deadline_due_soon_hours", 24.0))
    observations = [o.to_dict() for o in dmg.observations.all()]
    repairs = [r.to_dict(due_soon_hours=dsh) for r in dmg.repairs.all()]
    if user.role == "PUBLIC":
        for r in repairs:
            r.pop("assigned_to_id", None)
            r.pop("assigned_to_name", None)
            r.pop("assigned_by_name", None)
            r.pop("deadline_notes", None)
            r.pop("deadline_history", None)
    history = [h.to_dict() for h in dmg.history.all()]

    payload = dmg.to_dict()
    payload["risk"] = risk
    payload["observations"] = observations
    payload["repairs"] = repairs
    payload["history"] = history
    return jsonify(payload)


@damages_bp.patch("/<int:damage_id>")
@require_roles("ADMIN", "INSPECTOR")
def update_damage(damage_id: int):
    dmg = Damage.query.get_or_404(damage_id)
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    now = datetime.now(timezone.utc)

    if "reviewed_severity" in data and data["reviewed_severity"]:
        new_sev = data["reviewed_severity"]
        if new_sev not in SEVERITY_LEVELS:
            return jsonify({"error": f"Severity must be one of {', '.join(SEVERITY_LEVELS)}."}), 400
        old_sev = dmg.effective_severity
        dmg.reviewed_severity = new_sev
        dmg.severity_reviewer_id = user.id
        dmg.severity_reviewed_at = now
        dmg.severity_change_reason = (data.get("severity_change_reason") or "").strip() or (
            "Reviewed by inspector"
        )
        db.session.add(
            DamageHistory(
                damage_id=dmg.id,
                event_type="SEVERITY_UPDATED",
                description=(
                    f"Severity reviewed from {old_sev} to {new_sev}. "
                    f"Reason: {dmg.severity_change_reason}"
                ),
                actor_id=user.id,
                timestamp=now,
            )
        )

    status_changed = False
    assigned_changed = False
    if "status" in data and data["status"]:
        new_status = data["status"]
        if new_status not in DAMAGE_STATUSES:
            return jsonify({"error": f"Status must be one of {', '.join(DAMAGE_STATUSES)}."}), 400
        old_status = dmg.status
        if new_status != old_status:
            dmg.status = new_status
            status_changed = True
            db.session.add(
                DamageHistory(
                    damage_id=dmg.id,
                    event_type="STATUS_CHANGED",
                    description=f"Status updated from {old_status} to {new_status}.",
                    actor_id=user.id,
                    timestamp=now,
                )
            )

    if "road_name" in data:
        dmg.road_name = (data["road_name"] or "").strip() or None
    if "ward_or_zone" in data:
        dmg.ward_or_zone = (data["ward_or_zone"] or "").strip() or None
    if "assigned_to_id" in data:
        new_assigned = data["assigned_to_id"] or None
        if new_assigned != dmg.assigned_to_id:
            assigned_changed = True
        dmg.assigned_to_id = new_assigned
    if data.get("identity_status") in ("Confirmed", "Uncertain"):
        dmg.identity_status = data["identity_status"]

    db.session.commit()
    try:
        notify_damage_reviewed(
            dmg,
            user,
            status_changed=status_changed,
            assigned_changed=assigned_changed,
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
    return jsonify({"damage": dmg.to_dict()})


@damages_bp.patch("/<int:damage_id>/location")
@require_roles("ADMIN", "INSPECTOR")
def update_damage_location(damage_id: int):
    """Update a damage's location while preserving original GPS capture and audit history."""
    dmg = db.session.get(Damage, damage_id)
    if not dmg:
        abort(404, description="Damage record not found.")

    user = get_current_user()
    data = request.get_json(silent=True) or {}
    now = datetime.now(timezone.utc)

    old_lat, old_lon = dmg.latitude, dmg.longitude
    old_road = dmg.road_name

    new_lat, new_lon = old_lat, old_lon
    if "latitude" in data or "longitude" in data:
        try:
            new_lat, new_lon = validate_coordinates(
                data.get("latitude", old_lat), data.get("longitude", old_lon)
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    # Preserve initial GPS coordinates before overwriting active location
    if dmg.original_latitude is None:
        dmg.original_latitude = old_lat
    if dmg.original_longitude is None:
        dmg.original_longitude = old_lon

    dmg.latitude = new_lat
    dmg.longitude = new_lon
    dmg.location_corrected = True
    dmg.location_source = "corrected"
    dmg.location_corrected_at = now
    dmg.location_corrected_by_id = user.id

    if "road_name" in data:
        dmg.road_name = (data.get("road_name") or "").strip() or None
    if "ward_or_zone" in data:
        dmg.ward_or_zone = (data.get("ward_or_zone") or "").strip() or None

    if "address" in data and isinstance(data["address"], dict):
        cleaned_addr = {
            k: (v.strip() if isinstance(v, str) else v)
            for k, v in data["address"].items()
            if v is not None and v != ""
        }
        dmg.address_json = json.dumps(cleaned_addr) if cleaned_addr else None

    reason = (data.get("reason") or "").strip() or "Inspector corrected location details."
    db.session.add(
        DamageHistory(
            damage_id=dmg.id,
            event_type="LOCATION_UPDATED",
            description=(
                f"Location updated from ({old_lat:.5f}, {old_lon:.5f})"
                + (f" [{old_road}]" if old_road else "")
                + f" to ({new_lat:.5f}, {new_lon:.5f})"
                + (f" [{dmg.road_name}]" if dmg.road_name else "")
                + f". {reason}"
            ),
            actor_id=user.id,
            metadata_json=json.dumps(
                {
                    "previous": {"latitude": old_lat, "longitude": old_lon, "road_name": old_road},
                    "updated": {"latitude": new_lat, "longitude": new_lon, "road_name": dmg.road_name},
                    "reason": reason,
                }
            ),
            timestamp=now,
        )
    )
    db.session.commit()
    return jsonify({"damage": dmg.to_dict()})


def _delete_damage_safely(dmg: Damage) -> str:
    """Clear optional/notification references cleanly before deleting a Damage record."""
    code = dmg.damage_code
    repair_ids = [r.id for r in dmg.repairs.with_entities(Repair.id).all()]
    if repair_ids:
        Notification.query.filter(Notification.related_repair_id.in_(repair_ids)).delete(
            synchronize_session=False
        )
    Notification.query.filter_by(related_damage_id=dmg.id).delete(
        synchronize_session=False
    )
    VideoDamageCandidate.query.filter_by(linked_damage_id=dmg.id).update(
        {"linked_damage_id": None}, synchronize_session=False
    )
    db.session.delete(dmg)
    return code


@damages_bp.delete("/<int:damage_id>")
@require_roles("ADMIN")
def delete_damage(damage_id: int):
    dmg = Damage.query.get_or_404(damage_id)
    code = _delete_damage_safely(dmg)
    db.session.commit()
    return jsonify({"message": f"Damage record {code} deleted."})


@damages_bp.post("/bulk-delete")
@require_roles("ADMIN")
def bulk_delete_damages():
    data = request.get_json(silent=True) or {}
    raw_ids = data.get("damage_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return jsonify({"error": "Provide a non-empty list of damage_ids to delete."}), 400
    if len(raw_ids) > 500:
        return jsonify({"error": "Cannot delete more than 500 records in a single request."}), 400

    clean_ids: list[int] = []
    for item in raw_ids:
        try:
            val = int(item)
            if val > 0 and val not in clean_ids:
                clean_ids.append(val)
        except (TypeError, ValueError):
            return jsonify({"error": "All damage_ids must be valid positive integers."}), 400

    if not clean_ids:
        return jsonify({"error": "No valid damage_ids provided."}), 400

    rows = Damage.query.filter(Damage.id.in_(clean_ids)).all()
    if not rows:
        return jsonify({"error": "No matching damage records found."}), 404

    deleted_codes: list[str] = []
    for dmg in rows:
        deleted_codes.append(_delete_damage_safely(dmg))
    db.session.commit()

    return jsonify(
        {
            "deleted_count": len(deleted_codes),
            "deleted_codes": deleted_codes,
            "message": f"Deleted {len(deleted_codes)} damage record(s).",
        }
    )
