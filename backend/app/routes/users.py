from flask import Blueprint, jsonify, request
from app.extensions import db
from app.models import User, VALID_ROLES
from app.utils.security import get_current_user, require_auth, require_roles

users_bp = Blueprint("users", __name__, url_prefix="/api/users")


@users_bp.get("")
@require_roles("ADMIN")
def list_users():
    users = User.query.order_by(User.created_at.desc()).all()
    return jsonify({"users": [u.to_dict() for u in users]})


@users_bp.get("/assignees")
@require_auth
def list_assignees():
    users = (
        User.query.filter(User.is_active.is_(True), User.role.in_(["ADMIN", "INSPECTOR", "MAINTENANCE"]))
        .order_by(User.name.asc())
        .all()
    )
    return jsonify({"users": [u.to_dict() for u in users]})


@users_bp.post("")
@require_roles("ADMIN")
def create_user():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    role = (data.get("role") or "INSPECTOR").strip().upper()

    if len(name) < 2:
        return jsonify({"error": "Name must be at least 2 characters."}), 400
    if "@" not in email or "." not in email:
        return jsonify({"error": "Valid email is required."}), 400
    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters."}), 400
    if role not in VALID_ROLES:
        return jsonify({"error": f"Role must be one of {', '.join(VALID_ROLES)}."}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({"error": "Email is already registered."}), 409

    user = User(name=name, email=email, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return jsonify({"user": user.to_dict()}), 201


@users_bp.patch("/<int:user_id>")
@require_roles("ADMIN")
def update_user(user_id: int):
    target = User.query.get_or_404(user_id)
    actor = get_current_user()
    data = request.get_json(silent=True) or {}

    if "name" in data:
        name = (data["name"] or "").strip()
        if len(name) < 2:
            return jsonify({"error": "Name must be at least 2 characters."}), 400
        target.name = name

    if "role" in data:
        role = (data["role"] or "").strip().upper()
        if role not in VALID_ROLES:
            return jsonify({"error": f"Role must be one of {', '.join(VALID_ROLES)}."}), 400
        if target.id == actor.id and role != "ADMIN":
            return jsonify({"error": "You cannot remove your own administrator role."}), 400
        target.role = role

    if "is_active" in data:
        active = bool(data["is_active"])
        if target.id == actor.id and not active:
            return jsonify({"error": "You cannot deactivate your own account."}), 400
        target.is_active = active

    db.session.commit()
    return jsonify({"user": target.to_dict()})


@users_bp.delete("/<int:user_id>")
@require_roles("ADMIN")
def delete_user(user_id: int):
    target = User.query.get_or_404(user_id)
    actor = get_current_user()
    if target.id == actor.id:
        return jsonify({"error": "You cannot delete your own account."}), 400
    db.session.delete(target)
    db.session.commit()
    return jsonify({"message": "User deleted."})
