import json
from datetime import datetime, timezone
from app.extensions import db

REPAIR_STATUSES = ("Initiated", "In Progress", "Completed", "Failed")
TASK_PRIORITIES = ("Low", "Medium", "High", "Critical")
DEADLINE_STATUSES = (
    "Upcoming",
    "In Progress",
    "Due Soon",
    "Overdue",
    "Completed",
    "Awaiting Verification",
    "Rework Required",
    "Verified",
)
VERIFICATION_STATUSES = (
    "Pending Review",
    "Likely Improved",
    "Potentially Unsuccessful",
    "Inconclusive",
    "Verified by Inspector",
    "Rejected by Inspector",
)


def utcnow():
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class Repair(db.Model):
    __tablename__ = "repairs"

    id = db.Column(db.Integer, primary_key=True)
    damage_id = db.Column(db.Integer, db.ForeignKey("damages.id"), nullable=False, index=True)
    repair_date = db.Column(db.DateTime(timezone=True), nullable=True)
    initiated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    repair_status = db.Column(db.String(40), nullable=False, default="Initiated", index=True)
    before_image = db.Column(db.String(300), nullable=True)
    after_image = db.Column(db.String(300), nullable=True)
    diff_image = db.Column(db.String(300), nullable=True)
    before_annotated_image = db.Column(db.String(300), nullable=True)
    after_annotated_image = db.Column(db.String(300), nullable=True)

    comparison_metrics_json = db.Column(db.Text, nullable=True)
    system_recommendation = db.Column(db.String(40), nullable=False, default="Pending Review")
    verification_status = db.Column(
        db.String(40), nullable=False, default="Pending Review", index=True
    )

    submitted_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    assigned_to_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    assigned_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    assigned_at = db.Column(db.DateTime(timezone=True), nullable=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    due_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    priority = db.Column(db.String(24), nullable=False, default="Medium")
    deadline_notes = db.Column(db.Text, nullable=True)

    reviewer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    notes = db.Column(db.Text, nullable=True)
    verification_notes = db.Column(db.Text, nullable=True)
    is_sample_data = db.Column(db.Boolean, nullable=False, default=False)

    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    submitted_by = db.relationship("User", foreign_keys=[submitted_by_id])
    assigned_to = db.relationship("User", foreign_keys=[assigned_to_id])
    assigned_by = db.relationship("User", foreign_keys=[assigned_by_id])
    reviewer = db.relationship("User", foreign_keys=[reviewer_id])
    deadline_history = db.relationship(
        "RepairDeadlineHistory",
        backref="repair",
        lazy="dynamic",
        cascade="all, delete-orphan",
        order_by="RepairDeadlineHistory.changed_at.desc()",
    )

    def compute_deadline_info(self, due_soon_hours: float = 24.0) -> dict:
        now = datetime.now(timezone.utc)
        due_dt = _as_utc(self.due_at)
        remaining_seconds = int((due_dt - now).total_seconds()) if due_dt else None

        if self.verification_status == "Verified by Inspector":
            d_status = "Verified"
        elif self.verification_status == "Rejected by Inspector" or self.repair_status == "Failed":
            d_status = "Rework Required"
        elif self.repair_status == "Completed":
            d_status = "Awaiting Verification"
        elif due_dt and now > due_dt:
            d_status = "Overdue"
        elif due_dt and (due_dt - now).total_seconds() <= float(due_soon_hours) * 3600.0:
            d_status = "Due Soon"
        elif self.repair_status == "In Progress":
            d_status = "In Progress"
        else:
            d_status = "Upcoming"

        return {
            "deadline_status": d_status,
            "remaining_seconds": remaining_seconds,
            "is_overdue": bool(
                due_dt
                and now > due_dt
                and self.repair_status != "Completed"
                and self.verification_status != "Verified by Inspector"
            ),
            "is_due_soon": d_status == "Due Soon",
        }

    def to_dict(self, due_soon_hours: float = 24.0) -> dict:
        metrics = None
        if self.comparison_metrics_json:
            try:
                metrics = json.loads(self.comparison_metrics_json)
            except ValueError:
                metrics = None
        d_info = self.compute_deadline_info(due_soon_hours=due_soon_hours)
        return {
            "id": self.id,
            "damage_id": self.damage_id,
            "damage_code": self.damage.damage_code if self.damage else None,
            "damage_type": self.damage.damage_type if self.damage else None,
            "road_name": self.damage.road_name if self.damage else None,
            "repair_date": self.repair_date.isoformat() if self.repair_date else None,
            "initiated_at": self.initiated_at.isoformat() if self.initiated_at else None,
            "assigned_at": self.assigned_at.isoformat() if self.assigned_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "due_at": self.due_at.isoformat() if self.due_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "repair_status": self.repair_status,
            "deadline_status": d_info["deadline_status"],
            "remaining_seconds": d_info["remaining_seconds"],
            "is_overdue": d_info["is_overdue"],
            "priority": self.priority or "Medium",
            "deadline_notes": self.deadline_notes,
            "assigned_to_id": self.assigned_to_id,
            "assigned_to_name": self.assigned_to.name if self.assigned_to else None,
            "assigned_by_name": self.assigned_by.name if self.assigned_by else None,
            "before_image": self.before_image,
            "after_image": self.after_image,
            "diff_image": self.diff_image,
            "before_image_url": (
                f"/api/uploads/repairs/{self.before_image}" if self.before_image else None
            ),
            "after_image_url": (
                f"/api/uploads/repairs/{self.after_image}" if self.after_image else None
            ),
            "diff_image_url": (
                f"/api/uploads/repairs/{self.diff_image}" if self.diff_image else None
            ),
            "before_annotated_url": (
                f"/api/uploads/repairs/{self.before_annotated_image}"
                if self.before_annotated_image
                else None
            ),
            "after_annotated_url": (
                f"/api/uploads/repairs/{self.after_annotated_image}"
                if self.after_annotated_image
                else None
            ),
            "comparison_metrics": metrics,
            "system_recommendation": self.system_recommendation,
            "verification_status": self.verification_status,
            "submitted_by_id": self.submitted_by_id,
            "submitted_by_name": self.submitted_by.name if self.submitted_by else None,
            "reviewer_id": self.reviewer_id,
            "reviewer_name": self.reviewer.name if self.reviewer else None,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "notes": self.notes,
            "verification_notes": self.verification_notes,
            "deadline_history": [h.to_dict() for h in self.deadline_history.all()],
            "is_sample_data": self.is_sample_data,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class RepairDeadlineHistory(db.Model):
    __tablename__ = "repair_deadline_history"

    id = db.Column(db.Integer, primary_key=True)
    repair_id = db.Column(db.Integer, db.ForeignKey("repairs.id"), nullable=False, index=True)
    previous_due_at = db.Column(db.DateTime(timezone=True), nullable=True)
    new_due_at = db.Column(db.DateTime(timezone=True), nullable=True)
    previous_assigned_to_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    new_assigned_to_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    previous_priority = db.Column(db.String(24), nullable=True)
    new_priority = db.Column(db.String(24), nullable=True)
    reason = db.Column(db.Text, nullable=True)
    changed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    changed_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    changed_by = db.relationship("User", foreign_keys=[changed_by_id])
    previous_assignee = db.relationship("User", foreign_keys=[previous_assigned_to_id])
    new_assignee = db.relationship("User", foreign_keys=[new_assigned_to_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "repair_id": self.repair_id,
            "previous_due_at": self.previous_due_at.isoformat() if self.previous_due_at else None,
            "new_due_at": self.new_due_at.isoformat() if self.new_due_at else None,
            "previous_assigned_to_id": self.previous_assigned_to_id,
            "previous_assigned_to_name": (
                self.previous_assignee.name if self.previous_assignee else None
            ),
            "new_assigned_to_id": self.new_assigned_to_id,
            "new_assigned_to_name": self.new_assignee.name if self.new_assignee else None,
            "previous_priority": self.previous_priority,
            "new_priority": self.new_priority,
            "reason": self.reason,
            "changed_by_name": self.changed_by.name if self.changed_by else "System",
            "changed_at": self.changed_at.isoformat() if self.changed_at else None,
        }
