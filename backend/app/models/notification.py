import json
from datetime import datetime, timezone
from app.extensions import db


def utcnow():
    return datetime.now(timezone.utc)


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    recipient_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    recipient_role = db.Column(db.String(32), nullable=False)
    category = db.Column(db.String(48), nullable=False, default="system", index=True)
    event_type = db.Column(db.String(64), nullable=False, index=True)
    dedup_key = db.Column(db.String(160), nullable=True, index=True)

    title = db.Column(db.String(180), nullable=False)
    message = db.Column(db.Text, nullable=False)
    related_damage_id = db.Column(
        db.Integer, db.ForeignKey("damages.id"), nullable=True, index=True
    )
    related_repair_id = db.Column(
        db.Integer, db.ForeignKey("repairs.id"), nullable=True, index=True
    )
    link_path = db.Column(db.String(220), nullable=True)
    metadata_json = db.Column(db.Text, nullable=True)

    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    read_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )

    recipient = db.relationship("User", foreign_keys=[recipient_id])

    def to_dict(self) -> dict:
        meta = None
        if self.metadata_json:
            try:
                meta = json.loads(self.metadata_json)
            except ValueError:
                meta = None
        return {
            "id": self.id,
            "recipient_id": self.recipient_id,
            "recipient_role": self.recipient_role,
            "category": self.category,
            "event_type": self.event_type,
            "title": self.title,
            "message": self.message,
            "related_damage_id": self.related_damage_id,
            "related_repair_id": self.related_repair_id,
            "link_path": self.link_path,
            "metadata": meta,
            "is_read": bool(self.is_read),
            "read_at": self.read_at.isoformat() if self.read_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
