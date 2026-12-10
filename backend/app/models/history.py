import json
from datetime import datetime, timezone
from app.extensions import db


def utcnow():
    return datetime.now(timezone.utc)


class DamageHistory(db.Model):
    __tablename__ = "damage_history"

    id = db.Column(db.Integer, primary_key=True)
    damage_id = db.Column(db.Integer, db.ForeignKey("damages.id"), nullable=False, index=True)
    event_type = db.Column(db.String(64), nullable=False, index=True)
    description = db.Column(db.Text, nullable=False)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    metadata_json = db.Column(db.Text, nullable=True)
    timestamp = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    actor = db.relationship("User", foreign_keys=[actor_id])

    def to_dict(self) -> dict:
        metadata = None
        if self.metadata_json:
            try:
                metadata = json.loads(self.metadata_json)
            except ValueError:
                metadata = None
        return {
            "id": self.id,
            "damage_id": self.damage_id,
            "damage_code": self.damage.damage_code if self.damage else None,
            "event_type": self.event_type,
            "description": self.description,
            "actor_id": self.actor_id,
            "actor_name": self.actor.name if self.actor else "System",
            "metadata": metadata,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }
