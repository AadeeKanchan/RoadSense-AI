import json
from datetime import datetime, timezone
from pathlib import Path
from flask import Blueprint, current_app, jsonify, request, send_file
from app.ai import detector_service
from app.extensions import db
from app.models import SEVERITY_LEVELS, VideoDamageCandidate, VideoFrame, VideoInspection
from app.services import (
    confirm_candidate_to_damage,
    delete_video_inspection,
    find_matching_damages,
    generate_next_video_code,
    process_video_job,
    run_automatic_inspection,
    submit_video_job,
)
from app.utils.files import (
    FileValidationError,
    resolve_safe_nested_path,
    resolve_safe_upload_path,
    validate_and_save_gpx,
    validate_and_save_video,
)
from app.utils.geo import validate_coordinates
from app.utils.security import (
    get_current_user,
    rate_limit,
    require_auth,
    require_auth_media,
    require_roles,
)
from app.utils.video_geo import (
    evaluate_gpx_sync_status,
    extract_embedded_video_metadata,
    parse_gpx_bytes,
    parse_iso_datetime,
)

videos_bp = Blueprint("videos", __name__, url_prefix="/api/videos")


@videos_bp.get("/config")
@require_auth
def get_video_config():
    return jsonify(
        {
            "max_upload_mb": int(current_app.config.get("MAX_VIDEO_UPLOAD_MB", 150)),
            "max_duration_seconds": float(
                current_app.config.get("MAX_VIDEO_DURATION_SECONDS", 300)
            ),
            "allowed_formats": sorted(
                current_app.config.get("ALLOWED_VIDEO_EXTENSIONS", {"mp4", "mov", "webm"})
            ),
            "default_sample_interval_seconds": float(
                current_app.config.get("DEFAULT_VIDEO_SAMPLE_INTERVAL_SEC", 1.0)
            ),
            "min_width": int(current_app.config.get("MIN_VIDEO_WIDTH", 160)),
            "min_height": int(current_app.config.get("MIN_VIDEO_HEIGHT", 120)),
            "max_width": int(current_app.config.get("MAX_VIDEO_WIDTH", 3840)),
            "max_height": int(current_app.config.get("MAX_VIDEO_HEIGHT", 2160)),
        }
    )


@videos_bp.get("")
@require_auth
def list_videos():
    limit = min(int(request.args.get("limit", 30)), 100)
    rows = VideoInspection.query.order_by(VideoInspection.created_at.desc()).limit(limit).all()
    return jsonify({"videos": [v.to_dict(include_details=False) for v in rows]})


@videos_bp.post("/upload")
@require_roles("ADMIN", "INSPECTOR", "PUBLIC")
@rate_limit(max_requests=20, window_seconds=60)
def upload_video():
    user = get_current_user()
    video_file = request.files.get("video")
    gpx_file = request.files.get("gpx")

    # Parse optional inference/sampling config
    default_interval = float(current_app.config.get("DEFAULT_VIDEO_SAMPLE_INTERVAL_SEC", 1.0))
    interval_raw = request.form.get("sample_interval_seconds")
    sample_interval = default_interval
    if interval_raw:
        try:
            sample_interval = float(interval_raw)
            if not (0.25 <= sample_interval <= 30.0):
                return jsonify({"error": "Sampling interval must be between 0.25 and 30 seconds."}), 400
        except ValueError:
            return jsonify({"error": "Sampling interval must be a number."}), 400

    conf_raw = request.form.get("confidence")
    conf = float(current_app.config.get("CONFIDENCE_THRESHOLD", 0.25))
    if conf_raw:
        try:
            conf = float(conf_raw)
            if not (0.05 <= conf <= 0.95):
                return jsonify({"error": "Confidence threshold must be between 0.05 and 0.95."}), 400
        except ValueError:
            return jsonify({"error": "Confidence threshold must be a number."}), 400

    model_name = (request.form.get("model_name") or "").strip() or None
    if model_name:
        resolved = detector_service._resolve_model_path(model_name)
        if not resolved:
            return jsonify({"error": "Requested model weights could not be found."}), 400
        model_name = resolved.name

    # Validate optional manual GPS coordinates
    lat_raw = (request.form.get("latitude") or "").strip()
    lon_raw = (request.form.get("longitude") or "").strip()
    manual_lat = None
    manual_lon = None
    if lat_raw or lon_raw:
        try:
            manual_lat, manual_lon = validate_coordinates(lat_raw, lon_raw)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    gps_acc_raw = (request.form.get("gps_accuracy_meters") or "").strip()
    manual_acc = None
    if gps_acc_raw:
        try:
            manual_acc = float(gps_acc_raw)
            if manual_acc < 0:
                return jsonify({"error": "GPS accuracy cannot be negative."}), 400
        except ValueError:
            return jsonify({"error": "GPS accuracy must be numeric."}), 400

    rec_start_raw = (request.form.get("recording_start_time") or "").strip()
    rec_start_dt = None
    if rec_start_raw:
        rec_start_dt = parse_iso_datetime(rec_start_raw)
        if rec_start_dt is None:
            return jsonify({"error": "Invalid recording_start_time ISO timestamp."}), 400

    address_raw = (request.form.get("address") or "").strip()
    manual_address_json = None
    if address_raw:
        try:
            parsed_addr = json.loads(address_raw)
            if isinstance(parsed_addr, dict):
                cleaned = {
                    k: (v.strip() if isinstance(v, str) else v)
                    for k, v in parsed_addr.items()
                    if v is not None and v != ""
                }
                if cleaned:
                    manual_address_json = json.dumps(cleaned)
        except ValueError:
            pass

    auto_inspect = (request.form.get("auto_inspect") or "").strip().lower() in ("1", "true", "yes")
    force_reprocess = (request.form.get("force_reprocess") or "").strip().lower() in ("1", "true", "yes")

    videos_dir = Path(current_app.config["VIDEOS_UPLOAD_DIR"])
    try:
        saved_name, saved_path, meta = validate_and_save_video(video_file, videos_dir, prefix="vid")
    except FileValidationError as exc:
        return jsonify({"error": str(exc)}), 400

    # Extract embedded metadata (MP4/MOV) without fabricating anything
    embedded_meta = extract_embedded_video_metadata(saved_path)
    if rec_start_dt is None and embedded_meta.get("recording_start_time"):
        rec_start_dt = parse_iso_datetime(embedded_meta["recording_start_time"])

    # Optional GPX track parsing & timestamp synchronization check
    gpx_saved_name = None
    gpx_parsed = None
    gpx_points_json = None
    gpx_sync = {"has_gpx": False, "status": "none", "message": None}

    if gpx_file and gpx_file.filename:
        try:
            gpx_saved_name, gpx_path, gpx_bytes = validate_and_save_gpx(
                gpx_file, videos_dir, prefix="gpx"
            )
            gpx_parsed = parse_gpx_bytes(gpx_bytes)
        except (FileValidationError, ValueError) as exc:
            saved_path.unlink(missing_ok=True)
            if gpx_saved_name:
                (videos_dir / gpx_saved_name).unlink(missing_ok=True)
            return jsonify({"error": str(exc)}), 400

        gpx_sync = evaluate_gpx_sync_status(
            gpx_parsed, rec_start_dt, meta["duration_seconds"]
        )
        if gpx_sync["status"] == "synced":
            gpx_points_json = json.dumps(gpx_parsed["points"])

    if gpx_sync["status"] == "synced":
        location_source = "gpx_track"
    elif embedded_meta.get("has_embedded_gps"):
        location_source = "embedded_gps"
    elif manual_lat is not None and manual_lon is not None:
        location_source = "manual"
    else:
        location_source = "unavailable"

    effective_model = model_name or current_app.config.get("DEFAULT_MODEL_WEIGHTS")

    # Prevent duplicate processing when identical video bytes + matching config are re-uploaded
    file_hash = meta.get("file_hash")
    if file_hash and not force_reprocess:
        dup_candidates = (
            VideoInspection.query.filter_by(file_hash=file_hash)
            .filter(VideoInspection.status != "Failed")
            .order_by(VideoInspection.id.desc())
            .all()
        )
        for existing in dup_candidates:
            same_params = (
                abs(float(existing.sample_interval_seconds or 1.0) - sample_interval) < 1e-6
                and (existing.model_version or "") == (effective_model or "")
                and (existing.location_source or "unavailable") == location_source
                and existing.manual_latitude == manual_lat
                and existing.manual_longitude == manual_lon
                and existing.recording_start_time == rec_start_dt
            )
            if same_params:
                saved_path.unlink(missing_ok=True)
                if gpx_saved_name:
                    (videos_dir / gpx_saved_name).unlink(missing_ok=True)
                if auto_inspect and existing.status == "Completed" and not existing.auto_inspection_enabled:
                    run_automatic_inspection(existing.id)
                    db.session.refresh(existing)
                return (
                    jsonify(
                        {
                            "video": existing.to_dict(include_details=(existing.status == "Completed")),
                            "gps_sync": gpx_sync,
                            "duplicate_prevented": True,
                            "message": f"Identical video already uploaded ({existing.video_code}); duplicate processing prevented.",
                        }
                    ),
                    200,
                )

    stats = {
        "gps_sync": gpx_sync,
        "total_detections": 0,
        "unique_candidates": 0,
    }

    video = VideoInspection(
        video_code=generate_next_video_code(),
        original_filename=meta["original_filename"],
        video_path=saved_name,
        file_size_bytes=meta["file_size_bytes"],
        file_hash=file_hash,
        codec=meta["codec"],
        duration_seconds=meta["duration_seconds"],
        fps=meta["fps"],
        width=meta["width"],
        height=meta["height"],
        total_frames=meta["total_frames"],
        sample_interval_seconds=sample_interval,
        model_version=effective_model,
        confidence_threshold=conf,
        status="Queued",
        progress_percent=0.0,
        auto_inspection_enabled=auto_inspect,
        location_source=location_source,
        embedded_gps_json=json.dumps(embedded_meta) if embedded_meta else None,
        gpx_path=gpx_saved_name,
        gpx_points_json=gpx_points_json,
        recording_start_time=rec_start_dt,
        manual_latitude=manual_lat,
        manual_longitude=manual_lon,
        manual_gps_accuracy_meters=manual_acc,
        manual_road_name=(request.form.get("road_name") or "").strip() or None,
        manual_ward_or_zone=(request.form.get("ward_or_zone") or "").strip() or None,
        manual_address_json=manual_address_json,
        notes=(request.form.get("notes") or "").strip() or None,
        processing_stats_json=json.dumps(stats),
        uploaded_by_id=user.id,
    )
    db.session.add(video)
    db.session.commit()

    sync_mode = (request.form.get("sync") or "").strip().lower() in ("1", "true", "yes")
    if sync_mode:
        process_video_job(video.id)
        db.session.refresh(video)
        return jsonify({"video": video.to_dict(include_details=True), "gps_sync": gpx_sync}), 201

    submit_video_job(current_app._get_current_object(), video.id)
    return jsonify({"video": video.to_dict(include_details=False), "gps_sync": gpx_sync}), 201


@videos_bp.get("/<int:video_id>")
@require_auth
def get_video_detail(video_id: int):
    video = db.session.get(VideoInspection, video_id)
    if not video:
        return jsonify({"error": "Video inspection not found."}), 404
    return jsonify({"video": video.to_dict(include_details=True)})


@videos_bp.post("/<int:video_id>/retry")
@require_roles("ADMIN", "INSPECTOR", "PUBLIC")
def retry_video_processing(video_id: int):
    video = db.session.get(VideoInspection, video_id)
    if not video:
        return jsonify({"error": "Video inspection not found."}), 404

    if video.status == "Processing":
        return jsonify({"error": "Video is currently processing."}), 409

    force = request.args.get("force") in ("1", "true", "yes")
    if video.status == "Completed" and not force:
        return jsonify({"error": "Video inspection is already completed."}), 409

    if force:
        video.last_processed_frame_idx = -1
        video.frames_extracted = 0
        video.frames_processed = 0
        video.frames_skipped_duplicate = 0
        video.progress_percent = 0.0

    video.status = "Queued"
    video.retry_count = (video.retry_count or 0) + 1
    video.error_message = None
    db.session.commit()

    sync_mode = (request.args.get("sync") or "").strip().lower() in ("1", "true", "yes")
    if sync_mode:
        process_video_job(video.id)
        db.session.refresh(video)
        return jsonify({"video": video.to_dict(include_details=True)})

    submit_video_job(current_app._get_current_object(), video.id)
    return jsonify({"video": video.to_dict(include_details=False)})


@videos_bp.delete("/<int:video_id>")
@require_roles("ADMIN", "INSPECTOR")
def delete_video(video_id: int):
    video = db.session.get(VideoInspection, video_id)
    if not video:
        return jsonify({"error": "Video inspection not found."}), 404
    if video.status == "Processing":
        return jsonify({"error": "Cannot delete a video while processing is active."}), 409
    delete_video_inspection(video)
    return jsonify({"message": "Video inspection and extracted frames deleted."})


@videos_bp.post("/<int:video_id>/auto-inspect")
@require_roles("ADMIN", "INSPECTOR")
def run_video_auto_inspect(video_id: int):
    video = db.session.get(VideoInspection, video_id)
    if not video:
        return jsonify({"error": "Video inspection not found."}), 404
    if video.status != "Completed":
        return jsonify({"error": "Video must finish processing before running Automatic Inspection."}), 409

    summary = run_automatic_inspection(video.id)
    db.session.refresh(video)
    return jsonify(
        {
            "video": video.to_dict(include_details=True),
            "auto_inspection_summary": summary,
        }
    )


@videos_bp.post("/candidates/<int:candidate_id>/match")
@require_auth
def match_video_candidate(candidate_id: int):
    cand = db.session.get(VideoDamageCandidate, candidate_id)
    if not cand:
        return jsonify({"error": "Damage candidate not found."}), 404

    data = request.get_json(silent=True) or {}
    lat = data.get("latitude", cand.latitude)
    lon = data.get("longitude", cand.longitude)
    if lat is None or lon is None:
        return jsonify({"error": "GPS coordinates are required to check nearby damage matches."}), 400
    try:
        lat_f, lon_f = validate_coordinates(lat, lon)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    frames_root = Path(current_app.config["VIDEO_FRAMES_UPLOAD_DIR"])
    img_abs = None
    if cand.representative_frame_path:
        img_abs = resolve_safe_nested_path(frames_root, cand.representative_frame_path)

    result = find_matching_damages(lat_f, lon_f, cand.damage_type, img_abs)
    return jsonify(result)


@videos_bp.post("/candidates/<int:candidate_id>/confirm")
@require_roles("ADMIN", "INSPECTOR")
def confirm_video_candidate(candidate_id: int):
    cand = db.session.get(VideoDamageCandidate, candidate_id)
    if not cand:
        return jsonify({"error": "Damage candidate not found."}), 404
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    allow_override = data.get("allow_override", True)
    if cand.status in ("Dismissed", "Rejected") and not allow_override:
        return jsonify({"error": "Rejected candidate cannot be confirmed without override."}), 409

    lat_val = data.get("latitude")
    lon_val = data.get("longitude")
    if lat_val is None or lon_val is None:
        lat_val = cand.latitude if lat_val is None else lat_val
        lon_val = cand.longitude if lon_val is None else lon_val

    if lat_val is None or lon_val is None:
        return (
            jsonify(
                {
                    "error": (
                        "Coordinates are required before creating a permanent damage record. "
                        "Video had no usable GPS/GPX track; enter coordinates manually or use your location."
                    )
                }
            ),
            400,
        )

    try:
        lat, lon = validate_coordinates(lat_val, lon_val)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    damage_type = (data.get("damage_type") or "").strip() or None
    reviewed_severity = data.get("reviewed_severity")
    if reviewed_severity and reviewed_severity not in SEVERITY_LEVELS:
        return jsonify({"error": "Invalid reviewed_severity value."}), 400

    gps_accuracy = data.get("gps_accuracy_meters", cand.gps_accuracy_meters)
    if gps_accuracy is not None and gps_accuracy != "":
        try:
            gps_accuracy = float(gps_accuracy)
        except (TypeError, ValueError):
            return jsonify({"error": "GPS accuracy must be numeric."}), 400
    else:
        gps_accuracy = None

    location_source = data.get("location_source") or (
        "manual" if (data.get("latitude") is not None and cand.latitude is None) else cand.location_source
    )

    try:
        dmg, obs, recurrence = confirm_candidate_to_damage(
            candidate=cand,
            user_id=user.id,
            latitude=lat,
            longitude=lon,
            gps_accuracy_meters=gps_accuracy,
            location_source=location_source,
            road_name=(data.get("road_name") or "").strip() or None,
            ward_or_zone=(data.get("ward_or_zone") or "").strip() or None,
            address=data.get("address") if isinstance(data.get("address"), dict) else None,
            damage_type=damage_type,
            reviewed_severity=reviewed_severity,
            notes=(data.get("notes") or "").strip() or None,
            merge_damage_id=data.get("merge_damage_id"),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404

    return jsonify(
        {
            "candidate": cand.to_dict(),
            "damage": dmg.to_dict(),
            "observation": obs.to_dict(),
            "recurrence_triggered": recurrence,
        }
    ), 201


@videos_bp.post("/candidates/<int:candidate_id>/dismiss")
@require_roles("ADMIN", "INSPECTOR")
def dismiss_video_candidate(candidate_id: int):
    cand = db.session.get(VideoDamageCandidate, candidate_id)
    if not cand:
        return jsonify({"error": "Damage candidate not found."}), 404
    if cand.status == "Confirmed":
        return jsonify({"error": "Confirmed candidate is already linked to a permanent damage record."}), 409

    user = get_current_user()
    data = request.get_json(silent=True) or {}
    cand.status = "Dismissed"
    cand.decision_source = "Inspector"
    cand.reviewed_by_id = user.id
    cand.reviewed_at = datetime.now(timezone.utc)
    cand.review_notes = (data.get("review_notes") or "").strip() or "Dismissed during video review."
    db.session.commit()
    return jsonify({"candidate": cand.to_dict()})


@videos_bp.post("/candidates/<int:candidate_id>/reject")
@require_roles("ADMIN", "INSPECTOR")
def reject_video_candidate(candidate_id: int):
    cand = db.session.get(VideoDamageCandidate, candidate_id)
    if not cand:
        return jsonify({"error": "Damage candidate not found."}), 404
    if cand.status == "Confirmed":
        return jsonify({"error": "Confirmed candidate is already linked to a permanent damage record."}), 409

    user = get_current_user()
    data = request.get_json(silent=True) or {}
    cand.status = "Rejected"
    cand.decision_source = "Inspector"
    cand.reviewed_by_id = user.id
    cand.reviewed_at = datetime.now(timezone.utc)
    cand.review_notes = (data.get("review_notes") or "").strip() or "Rejected as false detection by inspector."
    db.session.commit()
    return jsonify({"candidate": cand.to_dict()})


@videos_bp.post("/candidates/<int:candidate_id>/override")
@require_roles("ADMIN", "INSPECTOR")
def override_video_candidate(candidate_id: int):
    cand = db.session.get(VideoDamageCandidate, candidate_id)
    if not cand:
        return jsonify({"error": "Damage candidate not found."}), 404
    if cand.status == "Confirmed":
        return jsonify({"error": "Confirmed candidate is already linked to a permanent damage record."}), 409

    user = get_current_user()
    data = request.get_json(silent=True) or {}
    target_status = (data.get("status") or "Needs Manual Review").strip()
    if target_status not in ("Needs Manual Review", "Pending Review", "Rejected"):
        return jsonify({"error": "Override status must be 'Needs Manual Review', 'Pending Review', or 'Rejected'."}), 400

    if data.get("damage_type"):
        cand.reviewed_damage_type = str(data["damage_type"]).strip()
    if data.get("reviewed_severity"):
        if data["reviewed_severity"] not in SEVERITY_LEVELS:
            return jsonify({"error": "Invalid reviewed_severity value."}), 400
        cand.reviewed_severity = data["reviewed_severity"]

    cand.status = target_status
    cand.decision_source = "Inspector"
    cand.reviewed_by_id = user.id
    cand.reviewed_at = datetime.now(timezone.utc)
    if data.get("review_notes") is not None:
        cand.review_notes = str(data["review_notes"]).strip() or None
    db.session.commit()
    return jsonify({"candidate": cand.to_dict()})


@videos_bp.get("/<int:video_id>/media/<string:kind>")
@require_auth_media
def stream_video_media(video_id: int, kind: str):
    video = db.session.get(VideoInspection, video_id)
    if not video:
        return jsonify({"error": "Video not found."}), 404

    filename = video.video_path if kind == "original" else (
        video.annotated_video_path if kind == "annotated" else None
    )
    if not filename:
        return jsonify({"error": "Requested video media is not available."}), 404

    videos_dir = Path(current_app.config["VIDEOS_UPLOAD_DIR"])
    file_path = resolve_safe_upload_path(videos_dir, filename)
    if not file_path:
        return jsonify({"error": "Video file missing."}), 404

    ext = file_path.suffix.lower()
    mime = "video/webm" if ext == ".webm" else ("video/quicktime" if ext == ".mov" else "video/mp4")
    return send_file(file_path, mimetype=mime, conditional=True)


@videos_bp.get("/<int:video_id>/frames/<int:frame_id>/<string:kind>")
@require_auth_media
def get_video_frame_image(video_id: int, frame_id: int, kind: str):
    frame = db.session.get(VideoFrame, frame_id)
    if not frame or frame.video_inspection_id != video_id:
        return jsonify({"error": "Video frame not found."}), 404

    rel = frame.frame_path if kind == "original" else (
        frame.annotated_frame_path if kind == "annotated" else None
    )
    if not rel:
        return jsonify({"error": "Requested frame image is not available."}), 404

    frames_root = Path(current_app.config["VIDEO_FRAMES_UPLOAD_DIR"])
    file_path = resolve_safe_nested_path(frames_root, rel)
    if not file_path:
        return jsonify({"error": "Frame file missing."}), 404

    return send_file(file_path, mimetype="image/jpeg")
