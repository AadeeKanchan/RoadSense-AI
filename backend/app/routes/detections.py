from pathlib import Path
from flask import Blueprint, current_app, jsonify, request
from app.ai import detector_service
from app.models import Observation
from app.utils.files import FileValidationError, validate_and_save_image
from app.utils.security import rate_limit, require_auth, require_roles

detections_bp = Blueprint("detections", __name__, url_prefix="/api/detections")


@detections_bp.get("/models")
@require_auth
def get_models_status():
    model_name = request.args.get("model_name")
    return jsonify(detector_service.get_status(model_name=model_name))


@detections_bp.post("/analyze")
@require_roles("ADMIN", "INSPECTOR", "PUBLIC")
@rate_limit(max_requests=30, window_seconds=60)
def analyze_image():
    file = request.files.get("image")
    model_name = request.form.get("model_name") or None
    conf_raw = request.form.get("confidence")
    road_context = request.form.get("road_context") or None

    conf = None
    if conf_raw:
        try:
            conf = float(conf_raw)
            if not (0.05 <= conf <= 0.95):
                return jsonify({"error": "Confidence threshold must be between 0.05 and 0.95."}), 400
        except ValueError:
            return jsonify({"error": "Confidence threshold must be a number."}), 400

    obs_dir = Path(current_app.config["OBSERVATIONS_UPLOAD_DIR"])
    try:
        saved_name, saved_path, (width, height) = validate_and_save_image(
            file, obs_dir, prefix="obs"
        )
    except FileValidationError as exc:
        return jsonify({"error": str(exc)}), 400

    annotated_name = f"ann_{saved_name}"
    annotated_path = (obs_dir / annotated_name).resolve()

    try:
        result = detector_service.detect(
            image_path=saved_path,
            annotated_output_path=annotated_path,
            model_name=model_name,
            conf_threshold=conf,
            road_context=road_context,
        )
    except Exception as exc:
        return jsonify({"error": f"Image analysis failed: {exc}"}), 500

    return jsonify(
        {
            **result,
            "image_path": saved_name,
            "image_url": f"/api/uploads/observations/{saved_name}",
            "annotated_image_path": (
                annotated_name if result.get("annotated_image_created") else None
            ),
            "annotated_image_url": (
                f"/api/uploads/observations/{annotated_name}"
                if result.get("annotated_image_created")
                else None
            ),
            "image_dimensions": {"width": width, "height": height},
        }
    )


@detections_bp.get("/history")
@require_auth
def detection_history():
    limit = min(int(request.args.get("limit", 25)), 100)
    rows = (
        Observation.query.order_by(Observation.observed_at.desc()).limit(limit).all()
    )
    items = []
    for obs in rows:
        data = obs.to_dict()
        data["damage_code"] = obs.damage.damage_code if obs.damage else None
        data["damage_status"] = obs.damage.status if obs.damage else None
        items.append(data)
    return jsonify({"observations": items})
