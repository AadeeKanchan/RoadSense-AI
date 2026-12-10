from flask import Blueprint, jsonify, request
from app.ai import detector_service
from app.extensions import db
from app.models import AppSetting
from app.services import (
    clear_sample_dataset,
    ensure_default_settings,
    seed_bhopal_sample_dataset,
)
from app.utils.security import get_current_user, require_auth, require_roles

settings_bp = Blueprint("settings", __name__, url_prefix="/api/settings")


@settings_bp.get("")
@require_auth
def get_settings():
    ensure_default_settings()
    rows = AppSetting.query.order_by(AppSetting.key.asc()).all()
    return jsonify(
        {
            "settings": [r.to_dict() for r in rows],
            "model_status": detector_service.get_status(),
        }
    )


@settings_bp.put("")
@require_roles("ADMIN")
def update_settings():
    ensure_default_settings()
    data = request.get_json(silent=True) or {}
    updates = data.get("settings") or {}
    if not isinstance(updates, dict):
        return jsonify({"error": "Settings payload must be a key-value map."}), 400

    for key, raw_val in updates.items():
        row = AppSetting.query.get(key)
        if not row:
            continue
        try:
            val = float(raw_val)
            if val < 0:
                return jsonify({"error": f"Setting '{key}' cannot be negative."}), 400
        except (TypeError, ValueError):
            return jsonify({"error": f"Setting '{key}' must be numeric."}), 400
        row.value = str(val)

    db.session.commit()
    rows = AppSetting.query.order_by(AppSetting.key.asc()).all()
    return jsonify({"settings": [r.to_dict() for r in rows], "message": "Settings updated."})


@settings_bp.post("/sample-data")
@require_roles("ADMIN")
def load_sample_data():
    user = get_current_user()
    result = seed_bhopal_sample_dataset(actor_id=user.id if user else None)
    return jsonify(result)


@settings_bp.delete("/sample-data")
@require_roles("ADMIN")
def remove_sample_data():
    removed = clear_sample_dataset()
    return jsonify(
        {
            "removed": removed,
            "message": f"Removed {removed} sample demonstration damage record(s).",
        }
    )
