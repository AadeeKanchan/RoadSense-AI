import json
from datetime import datetime, timezone
from app.extensions import db


def utcnow():
    return datetime.now(timezone.utc)


class Observation(db.Model):
    __tablename__ = "observations"

    id = db.Column(db.Integer, primary_key=True)
    damage_id = db.Column(db.Integer, db.ForeignKey("damages.id"), nullable=False, index=True)
    image_path = db.Column(db.String(300), nullable=True)
    annotated_image_path = db.Column(db.String(300), nullable=True)
    damage_type = db.Column(db.String(64), nullable=False)
    confidence = db.Column(db.Float, nullable=True)
    bbox_json = db.Column(db.Text, nullable=True)
    detection_model = db.Column(db.String(120), nullable=True)
    inference_time_ms = db.Column(db.Float, nullable=True)
    predicted_severity = db.Column(db.String(32), nullable=False, default="Moderate")
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    gps_accuracy_meters = db.Column(db.Float, nullable=True)
    gps_timestamp = db.Column(db.DateTime(timezone=True), nullable=True)
    road_name = db.Column(db.String(200), nullable=True)
    address_json = db.Column(db.Text, nullable=True)
    video_candidate_id = db.Column(db.Integer, nullable=True)
    location_source = db.Column(db.String(40), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    observed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    is_sample_data = db.Column(db.Boolean, nullable=False, default=False)
    observed_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    observed_by = db.relationship("User", foreign_keys=[observed_by_id])

    def to_dict(self) -> dict:
        detections = []
        if self.bbox_json:
            try:
                detections = json.loads(self.bbox_json)
            except ValueError:
                detections = []
        address = None
        if self.address_json:
            try:
                address = json.loads(self.address_json)
            except ValueError:
                address = None
        return {
            "id": self.id,
            "damage_id": self.damage_id,
            "image_path": self.image_path,
            "annotated_image_path": self.annotated_image_path,
            "image_url": f"/api/uploads/observations/{self.image_path}" if self.image_path else None,
            "annotated_image_url": (
                f"/api/uploads/observations/{self.annotated_image_path}"
                if self.annotated_image_path
                else None
            ),
            "damage_type": self.damage_type,
            "confidence": self.confidence,
            "detections": detections,
            "detection_model": self.detection_model,
            "inference_time_ms": self.inference_time_ms,
            "predicted_severity": self.predicted_severity,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "gps_accuracy_meters": self.gps_accuracy_meters,
            "gps_timestamp": self.gps_timestamp.isoformat() if self.gps_timestamp else None,
            "road_name": self.road_name,
            "address": address,
            "video_candidate_id": self.video_candidate_id,
            "location_source": self.location_source,
            "notes": self.notes,
            "observed_by_id": self.observed_by_id,
            "observed_by_name": self.observed_by.name if self.observed_by else None,
            "is_sample_data": self.is_sample_data,
            "observed_at": self.observed_at.isoformat() if self.observed_at else None,
        }
