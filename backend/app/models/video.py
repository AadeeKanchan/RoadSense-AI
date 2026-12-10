import json
from datetime import datetime, timezone
from app.extensions import db

VIDEO_STATUSES = ("Uploaded", "Queued", "Processing", "Completed", "Failed")
CANDIDATE_STATUSES = (
    "Pending Review",
    "Needs Manual Review",
    "Automatically Accepted",
    "Confirmed",
    "Dismissed",
    "Rejected",
)


def utcnow():
    return datetime.now(timezone.utc)


def _safe_json_loads(raw: str | None, default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


class VideoInspection(db.Model):
    __tablename__ = "video_inspections"

    id = db.Column(db.Integer, primary_key=True)
    video_code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    original_filename = db.Column(db.String(260), nullable=False)
    video_path = db.Column(db.String(300), nullable=False)
    annotated_video_path = db.Column(db.String(300), nullable=True)

    file_size_bytes = db.Column(db.Integer, nullable=False, default=0)
    file_hash = db.Column(db.String(64), nullable=True, index=True)
    codec = db.Column(db.String(40), nullable=True)
    duration_seconds = db.Column(db.Float, nullable=False, default=0.0)
    fps = db.Column(db.Float, nullable=False, default=0.0)
    width = db.Column(db.Integer, nullable=False, default=0)
    height = db.Column(db.Integer, nullable=False, default=0)
    total_frames = db.Column(db.Integer, nullable=False, default=0)

    sample_interval_seconds = db.Column(db.Float, nullable=False, default=1.0)
    model_version = db.Column(db.String(120), nullable=True)
    confidence_threshold = db.Column(db.Float, nullable=False, default=0.25)

    status = db.Column(db.String(32), nullable=False, default="Uploaded", index=True)
    progress_percent = db.Column(db.Float, nullable=False, default=0.0)
    frames_extracted = db.Column(db.Integer, nullable=False, default=0)
    frames_processed = db.Column(db.Integer, nullable=False, default=0)
    frames_skipped_duplicate = db.Column(db.Integer, nullable=False, default=0)
    last_processed_frame_idx = db.Column(db.Integer, nullable=False, default=-1)
    retry_count = db.Column(db.Integer, nullable=False, default=0)
    error_message = db.Column(db.Text, nullable=True)
    processing_stats_json = db.Column(db.Text, nullable=True)
    auto_inspection_enabled = db.Column(db.Boolean, nullable=False, default=False)
    auto_inspection_summary_json = db.Column(db.Text, nullable=True)

    location_source = db.Column(db.String(40), nullable=False, default="unavailable")
    embedded_gps_json = db.Column(db.Text, nullable=True)
    gpx_path = db.Column(db.String(300), nullable=True)
    gpx_points_json = db.Column(db.Text, nullable=True)
    recording_start_time = db.Column(db.DateTime(timezone=True), nullable=True)

    manual_latitude = db.Column(db.Float, nullable=True)
    manual_longitude = db.Column(db.Float, nullable=True)
    manual_gps_accuracy_meters = db.Column(db.Float, nullable=True)
    manual_road_name = db.Column(db.String(200), nullable=True)
    manual_ward_or_zone = db.Column(db.String(120), nullable=True)
    manual_address_json = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    uploaded_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    uploaded_by = db.relationship("User", foreign_keys=[uploaded_by_id])
    frames = db.relationship(
        "VideoFrame",
        backref="video_inspection",
        lazy="dynamic",
        cascade="all, delete-orphan",
        order_by="VideoFrame.frame_index.asc()",
    )
    detections = db.relationship(
        "VideoDetection",
        backref="video_inspection",
        lazy="dynamic",
        cascade="all, delete-orphan",
        order_by="VideoDetection.frame_index.asc()",
    )
    candidates = db.relationship(
        "VideoDamageCandidate",
        backref="video_inspection",
        lazy="dynamic",
        cascade="all, delete-orphan",
        order_by="VideoDamageCandidate.first_timestamp_seconds.asc()",
    )

    def to_dict(self, include_details: bool = False) -> dict:
        stats = _safe_json_loads(self.processing_stats_json, {})
        auto_summary = _safe_json_loads(self.auto_inspection_summary_json, None)
        embedded_gps = _safe_json_loads(self.embedded_gps_json, None)
        manual_address = _safe_json_loads(self.manual_address_json, None)
        candidate_list = self.candidates.all() if include_details else None
        candidate_count = len(candidate_list) if candidate_list is not None else self.candidates.count()
        total_dets = stats.get("total_detections")
        if total_dets is None:
            total_dets = self.detections.count()

        data = {
            "id": self.id,
            "video_code": self.video_code,
            "original_filename": self.original_filename,
            "video_url": f"/api/videos/{self.id}/media/original",
            "annotated_video_url": (
                f"/api/videos/{self.id}/media/annotated" if self.annotated_video_path else None
            ),
            "has_annotated_video": bool(self.annotated_video_path),
            "file_size_bytes": self.file_size_bytes,
            "file_hash": self.file_hash,
            "codec": self.codec,
            "duration_seconds": self.duration_seconds,
            "fps": self.fps,
            "width": self.width,
            "height": self.height,
            "total_frames": self.total_frames,
            "sample_interval_seconds": self.sample_interval_seconds,
            "model_version": self.model_version,
            "confidence_threshold": self.confidence_threshold,
            "status": self.status,
            "progress_percent": round(self.progress_percent or 0.0, 1),
            "frames_extracted": self.frames_extracted,
            "frames_processed": self.frames_processed,
            "frames_skipped_duplicate": self.frames_skipped_duplicate,
            "last_processed_frame_idx": self.last_processed_frame_idx,
            "retry_count": self.retry_count,
            "error_message": self.error_message,
            "processing_stats": stats,
            "auto_inspection_enabled": bool(self.auto_inspection_enabled),
            "auto_inspection_summary": auto_summary,
            "location_source": self.location_source,
            "embedded_gps": embedded_gps,
            "recording_start_time": (
                self.recording_start_time.isoformat() if self.recording_start_time else None
            ),
            "manual_latitude": self.manual_latitude,
            "manual_longitude": self.manual_longitude,
            "manual_gps_accuracy_meters": self.manual_gps_accuracy_meters,
            "manual_road_name": self.manual_road_name,
            "manual_ward_or_zone": self.manual_ward_or_zone,
            "manual_address": manual_address,
            "notes": self.notes,
            "candidate_count": candidate_count,
            "total_detections": total_dets,
            "uploaded_by_id": self.uploaded_by_id,
            "uploaded_by_name": self.uploaded_by.name if self.uploaded_by else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }
        if include_details:
            frames_all = self.frames.all()
            frame_lookup = {fr.id: fr for fr in frames_all}
            data["candidates"] = [
                c.to_dict(include_frames=True, frame_lookup=frame_lookup)
                for c in (candidate_list or [])
            ]
            data["frames"] = [f.to_dict() for f in frames_all]
        return data


class VideoFrame(db.Model):
    __tablename__ = "video_frames"

    id = db.Column(db.Integer, primary_key=True)
    video_inspection_id = db.Column(
        db.Integer, db.ForeignKey("video_inspections.id"), nullable=False, index=True
    )
    frame_index = db.Column(db.Integer, nullable=False, index=True)
    timestamp_seconds = db.Column(db.Float, nullable=False)
    frame_path = db.Column(db.String(300), nullable=True)
    annotated_frame_path = db.Column(db.String(300), nullable=True)
    detection_count = db.Column(db.Integer, nullable=False, default=0)
    is_duplicate_skipped = db.Column(db.Boolean, nullable=False, default=False)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    gps_accuracy_meters = db.Column(db.Float, nullable=True)
    location_source = db.Column(db.String(40), nullable=True)
    gps_timestamp = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "video_inspection_id": self.video_inspection_id,
            "frame_index": self.frame_index,
            "timestamp_seconds": self.timestamp_seconds,
            "frame_url": (
                f"/api/videos/{self.video_inspection_id}/frames/{self.id}/original"
                if self.frame_path
                else None
            ),
            "annotated_frame_url": (
                f"/api/videos/{self.video_inspection_id}/frames/{self.id}/annotated"
                if self.annotated_frame_path
                else None
            ),
            "detection_count": self.detection_count,
            "is_duplicate_skipped": self.is_duplicate_skipped,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "gps_accuracy_meters": self.gps_accuracy_meters,
            "location_source": self.location_source,
            "gps_timestamp": self.gps_timestamp.isoformat() if self.gps_timestamp else None,
        }


class VideoDamageCandidate(db.Model):
    __tablename__ = "video_damage_candidates"

    id = db.Column(db.Integer, primary_key=True)
    video_inspection_id = db.Column(
        db.Integer, db.ForeignKey("video_inspections.id"), nullable=False, index=True
    )
    candidate_code = db.Column(db.String(32), nullable=False)
    damage_type = db.Column(db.String(64), nullable=False)
    predicted_severity = db.Column(db.String(32), nullable=False, default="Moderate")
    max_confidence = db.Column(db.Float, nullable=False, default=0.0)
    avg_confidence = db.Column(db.Float, nullable=False, default=0.0)
    detection_count = db.Column(db.Integer, nullable=False, default=1)
    first_frame_index = db.Column(db.Integer, nullable=False)
    last_frame_index = db.Column(db.Integer, nullable=False)
    first_timestamp_seconds = db.Column(db.Float, nullable=False)
    last_timestamp_seconds = db.Column(db.Float, nullable=False)

    representative_frame_id = db.Column(db.Integer, nullable=True)
    representative_frame_path = db.Column(db.String(300), nullable=True)
    representative_annotated_frame_path = db.Column(db.String(300), nullable=True)
    representative_bbox_json = db.Column(db.Text, nullable=True)
    representative_polygon_json = db.Column(db.Text, nullable=True)
    representative_detection_json = db.Column(db.Text, nullable=True)

    tracking_confidence = db.Column(db.String(24), nullable=False, default="High")
    tracking_notes = db.Column(db.Text, nullable=True)

    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    gps_accuracy_meters = db.Column(db.Float, nullable=True)
    location_source = db.Column(db.String(40), nullable=False, default="unavailable")
    gps_timestamp = db.Column(db.DateTime(timezone=True), nullable=True)

    status = db.Column(db.String(32), nullable=False, default="Pending Review", index=True)
    decision_source = db.Column(db.String(24), nullable=True)
    auto_decision = db.Column(db.String(40), nullable=True)
    auto_decision_reason = db.Column(db.Text, nullable=True)
    auto_quality_json = db.Column(db.Text, nullable=True)
    reviewed_damage_type = db.Column(db.String(64), nullable=True)
    reviewed_severity = db.Column(db.String(32), nullable=True)
    linked_damage_id = db.Column(db.Integer, db.ForeignKey("damages.id"), nullable=True)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    review_notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    linked_damage = db.relationship("Damage", foreign_keys=[linked_damage_id])
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])

    def to_dict(
        self,
        include_frames: bool = True,
        frame_lookup: dict[int, "VideoFrame"] | None = None,
    ) -> dict:
        rep_det = _safe_json_loads(self.representative_detection_json, None)
        auto_quality = _safe_json_loads(self.auto_quality_json, None)
        member_frames: list[dict] = []
        if include_frames:
            det_rows = (
                VideoDetection.query.filter_by(candidate_id=self.id)
                .order_by(VideoDetection.frame_index.asc(), VideoDetection.id.asc())
                .all()
            )
            if frame_lookup is None and det_rows:
                frame_ids = list({d.video_frame_id for d in det_rows})
                frame_lookup = {
                    fr.id: fr
                    for fr in VideoFrame.query.filter(VideoFrame.id.in_(frame_ids)).all()
                }
            fmap = frame_lookup or {}
            for vd in det_rows:
                fr = fmap.get(vd.video_frame_id)
                member_frames.append(
                    {
                        "detection_id": vd.id,
                        "frame_id": vd.video_frame_id,
                        "frame_index": vd.frame_index,
                        "timestamp_seconds": vd.timestamp_seconds,
                        "confidence": vd.confidence,
                        "damage_type": vd.damage_type,
                        "bbox": _safe_json_loads(vd.bbox_json, []),
                        "polygon": _safe_json_loads(vd.polygon_json, []),
                        "mask_area_ratio": vd.mask_area_ratio,
                        "frame_url": (
                            f"/api/videos/{self.video_inspection_id}/frames/{vd.video_frame_id}/original"
                            if fr and fr.frame_path
                            else None
                        ),
                        "annotated_frame_url": (
                            f"/api/videos/{self.video_inspection_id}/frames/{vd.video_frame_id}/annotated"
                            if fr and fr.annotated_frame_path
                            else None
                        ),
                    }
                )
        return {
            "id": self.id,
            "video_inspection_id": self.video_inspection_id,
            "candidate_code": self.candidate_code,
            "damage_type": self.damage_type,
            "reviewed_damage_type": self.reviewed_damage_type,
            "predicted_severity": self.predicted_severity,
            "reviewed_severity": self.reviewed_severity,
            "max_confidence": self.max_confidence,
            "avg_confidence": self.avg_confidence,
            "detection_count": self.detection_count,
            "first_frame_index": self.first_frame_index,
            "last_frame_index": self.last_frame_index,
            "first_timestamp_seconds": self.first_timestamp_seconds,
            "last_timestamp_seconds": self.last_timestamp_seconds,
            "representative_frame_id": self.representative_frame_id,
            "representative_frame_url": (
                f"/api/videos/{self.video_inspection_id}/frames/{self.representative_frame_id}/original"
                if self.representative_frame_id and self.representative_frame_path
                else None
            ),
            "representative_annotated_frame_url": (
                f"/api/videos/{self.video_inspection_id}/frames/{self.representative_frame_id}/annotated"
                if self.representative_frame_id and self.representative_annotated_frame_path
                else None
            ),
            "representative_bbox": _safe_json_loads(self.representative_bbox_json, []),
            "representative_polygon": _safe_json_loads(self.representative_polygon_json, []),
            "representative_detection": rep_det,
            "tracking_confidence": self.tracking_confidence,
            "tracking_notes": self.tracking_notes,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "gps_accuracy_meters": self.gps_accuracy_meters,
            "location_source": self.location_source,
            "gps_timestamp": self.gps_timestamp.isoformat() if self.gps_timestamp else None,
            "status": self.status,
            "decision_source": self.decision_source,
            "auto_decision": self.auto_decision,
            "auto_decision_reason": self.auto_decision_reason,
            "auto_quality": auto_quality,
            "linked_damage_id": self.linked_damage_id,
            "linked_damage_code": self.linked_damage.damage_code if self.linked_damage else None,
            "reviewed_by_name": self.reviewed_by.name if self.reviewed_by else None,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "review_notes": self.review_notes,
            "member_frames": member_frames,
        }


class VideoDetection(db.Model):
    __tablename__ = "video_detections"

    id = db.Column(db.Integer, primary_key=True)
    video_inspection_id = db.Column(
        db.Integer, db.ForeignKey("video_inspections.id"), nullable=False, index=True
    )
    video_frame_id = db.Column(
        db.Integer, db.ForeignKey("video_frames.id"), nullable=False, index=True
    )
    candidate_id = db.Column(
        db.Integer, db.ForeignKey("video_damage_candidates.id"), nullable=True, index=True
    )
    frame_index = db.Column(db.Integer, nullable=False, index=True)
    timestamp_seconds = db.Column(db.Float, nullable=False)
    damage_type = db.Column(db.String(64), nullable=False)
    confidence = db.Column(db.Float, nullable=False)
    bbox_json = db.Column(db.Text, nullable=False)
    polygon_json = db.Column(db.Text, nullable=True)
    mask_area_ratio = db.Column(db.Float, nullable=True)
    predicted_severity = db.Column(db.String(32), nullable=False, default="Moderate")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "video_inspection_id": self.video_inspection_id,
            "video_frame_id": self.video_frame_id,
            "candidate_id": self.candidate_id,
            "frame_index": self.frame_index,
            "timestamp_seconds": self.timestamp_seconds,
            "damage_type": self.damage_type,
            "confidence": self.confidence,
            "bbox": _safe_json_loads(self.bbox_json, []),
            "polygon": _safe_json_loads(self.polygon_json, []),
            "mask_area_ratio": self.mask_area_ratio,
            "predicted_severity": self.predicted_severity,
        }
