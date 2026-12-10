from pathlib import Path
from flask import Blueprint, current_app, jsonify, send_file
from app.utils.files import resolve_safe_upload_path

uploads_bp = Blueprint("uploads", __name__, url_prefix="/api/uploads")


@uploads_bp.get("/<string:category>/<string:filename>")
def serve_upload(category: str, filename: str):
    if category == "observations":
        base_dir = Path(current_app.config["OBSERVATIONS_UPLOAD_DIR"])
    elif category == "repairs":
        base_dir = Path(current_app.config["REPAIRS_UPLOAD_DIR"])
    else:
        return jsonify({"error": "Invalid upload category."}), 404

    file_path = resolve_safe_upload_path(base_dir, filename)
    if not file_path:
        return jsonify({"error": "File not found."}), 404

    return send_file(file_path)
