import time
from flask import Blueprint, jsonify, request
from app.extensions import db
from app.models import Notification
from app.services.notification_service import run_deadline_reminder_sweep
from app.utils.security import get_current_user, require_auth, require_roles

notifications_bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")

_last_sweep_ts = 0.0


@notifications_bp.get("")
@require_auth
def list_notifications():
    global _last_sweep_ts
    user = get_current_user()

    # Run throttled deadline sweep so approaching/overdue reminders appear automatically
    now_ts = time.time()
    if (now_ts - _last_sweep_ts) >= 10.0:
        _last_sweep_ts = now_ts
        try:
            run_deadline_reminder_sweep()
        except Exception:
            pass

    query = Notification.query.filter_by(recipient_id=user.id)
    if request.args.get("unread_only") in ("1", "true", "yes"):
        query = query.filter(Notification.is_read.is_(False))
    category = (request.args.get("category") or "").strip().lower()
    if category:
        query = query.filter(Notification.category == category)

    limit = min(int(request.args.get("limit", 40)), 100)
    rows = query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()
    unread_count = Notification.query.filter_by(recipient_id=user.id, is_read=False).count()

    return jsonify(
        {
            "notifications": [n.to_dict() for n in rows],
            "unread_count": unread_count,
        }
    )


@notifications_bp.post("/<int:notif_id>/read")
@require_auth
def mark_notification_read(notif_id: int):
    from datetime import datetime, timezone

    user = get_current_user()
    notif = db.session.get(Notification, notif_id)
    if not notif:
        return jsonify({"error": "Notification not found."}), 404
    if notif.recipient_id != user.id:
        return jsonify({"error": "Not authorized to modify this notification."}), 403

    if not notif.is_read:
        notif.is_read = True
        notif.read_at = datetime.now(timezone.utc)
        db.session.commit()

    unread_count = Notification.query.filter_by(recipient_id=user.id, is_read=False).count()
    return jsonify({"notification": notif.to_dict(), "unread_count": unread_count})


@notifications_bp.post("/read-all")
@require_auth
def mark_all_notifications_read():
    from datetime import datetime, timezone

    user = get_current_user()
    now = datetime.now(timezone.utc)
    Notification.query.filter_by(recipient_id=user.id, is_read=False).update(
        {"is_read": True, "read_at": now}
    )
    db.session.commit()
    return jsonify({"unread_count": 0, "message": "All notifications marked as read."})


@notifications_bp.post("/check-deadlines")
@require_roles("ADMIN", "INSPECTOR")
def trigger_deadline_check():
    res = run_deadline_reminder_sweep()
    return jsonify(res)
