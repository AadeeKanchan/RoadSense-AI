from flask import Blueprint, jsonify, request
from app.extensions import db
from app.models import User
from app.utils.security import create_access_token, rate_limit, require_auth, get_current_user

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

SELF_REGISTER_ROLES = {"INSPECTOR", "MAINTENANCE", "PUBLIC"}


@auth_bp.post("/register")
@rate_limit(max_requests=15, window_seconds=60)
def register():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    requested_role = (data.get("role") or "INSPECTOR").strip().upper()

    if len(name) < 2:
        return jsonify({"error": "Name must be at least 2 characters."}), 400
    if "@" not in email or "." not in email:
        return jsonify({"error": "Please enter a valid email address."}), 400
    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters."}), 400
    if requested_role not in SELF_REGISTER_ROLES:
        return (
            jsonify(
                {
                    "error": "Self-registration is allowed only for INSPECTOR, MAINTENANCE, or PUBLIC roles."
                }
            ),
            403,
        )

    if User.query.filter_by(email=email).first():
        return jsonify({"error": "An account with this email already exists."}), 409

    user = User(name=name, email=email, role=requested_role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()

    token = create_access_token(user)
    return jsonify({"token": token, "user": user.to_dict()}), 201


@auth_bp.post("/login")
@rate_limit(max_requests=20, window_seconds=60)
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "Invalid email or password."}), 401
    if not user.is_active:
        return jsonify({"error": "This user account has been deactivated."}), 403

    token = create_access_token(user)
    return jsonify({"token": token, "user": user.to_dict()})


@auth_bp.get("/me")
@require_auth
def me():
    user = get_current_user()
    return jsonify({"user": user.to_dict()})


@auth_bp.post("/logout")
@require_auth
def logout():
    # Stateless JWT logout acknowledgment; client discards stored token.
    return jsonify({"message": "Logged out successfully."})
