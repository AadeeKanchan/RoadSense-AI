from pathlib import Path
from flask import Flask, jsonify, request
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from app.config.settings import Config
from app.extensions import db
from app.routes import ALL_BLUEPRINTS
from app.services import ensure_default_settings


def _ensure_sqlite_columns() -> None:
    """Safely add newly introduced nullable columns on existing SQLite DBs."""
    if db.engine.dialect.name != "sqlite":
        return
    migrations = [
        ("damages", "gps_accuracy_meters", "FLOAT"),
        ("damages", "address_json", "TEXT"),
        ("damages", "original_latitude", "FLOAT"),
        ("damages", "original_longitude", "FLOAT"),
        ("damages", "location_corrected", "BOOLEAN DEFAULT 0"),
        ("damages", "location_source", "VARCHAR(40)"),
        ("damages", "location_corrected_at", "DATETIME"),
        ("damages", "location_corrected_by_id", "INTEGER"),
        ("damages", "identity_status", "VARCHAR(32) DEFAULT 'Confirmed'"),
        ("observations", "gps_accuracy_meters", "FLOAT"),
        ("observations", "gps_timestamp", "DATETIME"),
        ("observations", "address_json", "TEXT"),
        ("observations", "video_candidate_id", "INTEGER"),
        ("observations", "location_source", "VARCHAR(40)"),
        ("repairs", "assigned_to_id", "INTEGER"),
        ("repairs", "assigned_by_id", "INTEGER"),
        ("repairs", "assigned_at", "DATETIME"),
        ("repairs", "started_at", "DATETIME"),
        ("repairs", "due_at", "DATETIME"),
        ("repairs", "priority", "VARCHAR(24) DEFAULT 'Medium'"),
        ("repairs", "deadline_notes", "TEXT"),
        ("video_inspections", "file_hash", "VARCHAR(64)"),
        ("video_inspections", "auto_inspection_enabled", "BOOLEAN DEFAULT 0"),
        ("video_inspections", "auto_inspection_summary_json", "TEXT"),
        ("video_damage_candidates", "decision_source", "VARCHAR(24)"),
        ("video_damage_candidates", "auto_decision", "VARCHAR(40)"),
        ("video_damage_candidates", "auto_decision_reason", "TEXT"),
        ("video_damage_candidates", "auto_quality_json", "TEXT"),
        ("video_damage_candidates", "reviewed_damage_type", "VARCHAR(64)"),
        ("video_damage_candidates", "reviewed_severity", "VARCHAR(32)"),
    ]
    with db.engine.begin() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL"))
        conn.execute(text("PRAGMA busy_timeout=5000"))
        for table, col, col_type in migrations:
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            if col not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    # Ensure required local directories exist
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    Path(app.config["OBSERVATIONS_UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["REPAIRS_UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["VIDEOS_UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["VIDEO_FRAMES_UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["MODEL_WEIGHTS_DIR"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)

    for bp in ALL_BLUEPRINTS:
        app.register_blueprint(bp)

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "service": "RoadSense AI API"})

    # Controlled CORS handling
    @app.after_request
    def apply_cors_and_security_headers(response):
        origin = request.headers.get("Origin")
        allowed = app.config.get("CORS_ORIGINS", [])
        if origin and (origin in allowed or "*" in allowed):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Headers"] = (
                "Authorization, Content-Type"
            )
            response.headers["Access-Control-Allow-Methods"] = (
                "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return response

    @app.before_request
    def handle_preflight():
        if request.method == "OPTIONS":
            return ("", 204)
        return None

    # Safe JSON error handlers (never leak stack traces or internal paths)
    @app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_err):
        max_mb = app.config.get("MAX_VIDEO_UPLOAD_MB", app.config.get("MAX_UPLOAD_MB", 10))
        return jsonify({"error": f"Uploaded payload exceeds the {max_mb} MB server limit."}), 413

    @app.errorhandler(HTTPException)
    def handle_http_exception(err):
        return jsonify({"error": err.description or "Request error."}), err.code

    @app.errorhandler(OperationalError)
    def handle_db_operational_error(err):
        db.session.rollback()
        if "locked" in str(err).lower():
            return (
                jsonify(
                    {
                        "error": (
                            "Database is locked by another process (such as DB Browser for SQLite or sqlite3 CLI). "
                            "Save/close that tool and retry."
                        )
                    }
                ),
                503,
            )
        app.logger.exception("Database operational error")
        return jsonify({"error": "A database error occurred while processing the request."}), 500

    @app.errorhandler(Exception)
    def handle_unexpected_error(_err):
        app.logger.exception("Unhandled server exception")
        return jsonify({"error": "An unexpected internal error occurred."}), 500

    with app.app_context():
        if db.engine.dialect.name == "sqlite" and not getattr(db.engine, "_rs_sqlite_hook", False):
            @event.listens_for(db.engine, "connect")
            def _configure_sqlite_connection(dbapi_connection, _connection_record):
                cur = dbapi_connection.cursor()
                try:
                    cur.execute("PRAGMA busy_timeout = 15000")
                finally:
                    cur.close()

            setattr(db.engine, "_rs_sqlite_hook", True)
        db.create_all()
        _ensure_sqlite_columns()
        ensure_default_settings()

    return app
