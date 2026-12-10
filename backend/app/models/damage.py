import json
from datetime import datetime, timezone
from app.extensions import db

SEVERITY_LEVELS = ("Low", "Moderate", "High", "Critical")
DAMAGE_STATUSES = (
    "Reported",
    "Verified",
    "Repair Initiated",
    "Repaired",
    "Monitoring",
    "Recurring",
)


def utcnow():
    return datetime.now(timezone.utc)


class Damage(db.Model):
    __tablename__ = "damages"

    id = db.Column(db.Integer, primary_key=True)
    damage_code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    damage_type = db.Column(db.String(64), nullable=False, index=True)
    road_name = db.Column(db.String(200), nullable=True)
    ward_or_zone = db.Column(db.String(120), nullable=True)
    latitude = db.Column(db.Float, nullable=False, index=True)
    longitude = db.Column(db.Float, nullable=False, index=True)
    original_latitude = db.Column(db.Float, nullable=True)
    original_longitude = db.Column(db.Float, nullable=True)
    location_corrected = db.Column(db.Boolean, nullable=False, default=False)
    location_source = db.Column(db.String(40), nullable=True)
    location_corrected_at = db.Column(db.DateTime(timezone=True), nullable=True)
    location_corrected_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    gps_accuracy_meters = db.Column(db.Float, nullable=True)
    address_json = db.Column(db.Text, nullable=True)
    identity_status = db.Column(db.String(32), nullable=False, default="Confirmed")

    initial_severity = db.Column(db.String(32), nullable=False, default="Moderate")
    reviewed_severity = db.Column(db.String(32), nullable=True)
    severity_reviewer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    severity_reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    severity_change_reason = db.Column(db.Text, nullable=True)

    status = db.Column(db.String(40), nullable=False, default="Reported", index=True)
    first_observed_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    last_observed_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    recurrence_count = db.Column(db.Integer, nullable=False, default=0)
    repair_attempts = db.Column(db.Integer, nullable=False, default=0)

    assigned_to_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    is_sample_data = db.Column(db.Boolean, nullable=False, default=False, index=True)

    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    observations = db.relationship(
        "Observation",
        backref="damage",
        lazy="dynamic",
        cascade="all, delete-orphan",
        order_by="Observation.observed_at.desc()",
    )
    repairs = db.relationship(
        "Repair",
        backref="damage",
        lazy="dynamic",
        cascade="all, delete-orphan",
        order_by="Repair.created_at.desc()",
    )
    history = db.relationship(
        "DamageHistory",
        backref="damage",
        lazy="dynamic",
        cascade="all, delete-orphan",
        order_by="DamageHistory.timestamp.desc()",
    )

    @property
    def effective_severity(self) -> str:
        return self.reviewed_severity or self.initial_severity

    def to_dict(self, include_counts: bool = True) -> dict:
        address = None
        if self.address_json:
            try:
                address = json.loads(self.address_json)
            except ValueError:
                address = None
        data = {
            "id": self.id,
            "damage_code": self.damage_code,
            "damage_type": self.damage_type,
            "road_name": self.road_name,
            "ward_or_zone": self.ward_or_zone,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "original_latitude": self.original_latitude,
            "original_longitude": self.original_longitude,
            "location_corrected": bool(self.location_corrected),
            "location_source": self.location_source,
            "location_corrected_at": (
                self.location_corrected_at.isoformat() if self.location_corrected_at else None
            ),
            "gps_accuracy_meters": self.gps_accuracy_meters,
            "address": address,
            "identity_status": self.identity_status or "Confirmed",
            "initial_severity": self.initial_severity,
            "reviewed_severity": self.reviewed_severity,
            "effective_severity": self.effective_severity,
            "severity_reviewer_id": self.severity_reviewer_id,
            "severity_reviewed_at": (
                self.severity_reviewed_at.isoformat() if self.severity_reviewed_at else None
            ),
            "severity_change_reason": self.severity_change_reason,
            "status": self.status,
            "first_observed_at": (
                self.first_observed_at.isoformat() if self.first_observed_at else None
            ),
            "last_observed_at": (
                self.last_observed_at.isoformat() if self.last_observed_at else None
            ),
            "recurrence_count": self.recurrence_count,
            "repair_attempts": self.repair_attempts,
            "assigned_to_id": self.assigned_to_id,
            "created_by_id": self.created_by_id,
            "is_sample_data": self.is_sample_data,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_counts:
            data["observation_count"] = self.observations.count()
            data["repair_count"] = self.repairs.count()
        return data
