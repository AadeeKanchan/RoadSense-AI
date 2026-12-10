"""Role-based operational notification & deadline reminder service.

Generates database-persisted, deduplicated notifications from actual backend
events while strictly enforcing role-based privacy boundaries:
- PUBLIC citizens only receive updates about their own submitted damages.
- MAINTENANCE users only receive notifications for their assigned repairs.
- INSPECTOR users receive inspection/verification & assigned-report alerts.
- ADMIN users receive high-signal operational alerts without minor-action noise.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from app.extensions import db
from app.models import Damage, Notification, Repair, User
from app.services.settings_service import get_settings_dict

logger = logging.getLogger(__name__)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fmt_dt(dt: datetime | None) -> str:
    d = _as_utc(dt)
    if not d:
        return "not set"
    return d.strftime("%Y-%m-%d %H:%M UTC")


def _active_users_by_role(*roles: str) -> list[User]:
    return (
        User.query.filter(User.is_active.is_(True), User.role.in_(list(roles)))
        .order_by(User.id.asc())
        .all()
    )


def _citizen_owner(dmg: Damage) -> User | None:
    if not dmg or not dmg.created_by_id:
        return None
    owner = db.session.get(User, dmg.created_by_id)
    if owner and owner.is_active and owner.role == "PUBLIC":
        return owner
    return None


def create_notification(
    recipient: User | None,
    *,
    category: str,
    event_type: str,
    title: str,
    message: str,
    dedup_key: str | None = None,
    damage_id: int | None = None,
    repair_id: int | None = None,
    link_path: str | None = None,
    metadata: dict | None = None,
) -> Notification | None:
    """Create a notification row safely, deduplicating by (recipient_id, dedup_key)."""
    if not recipient or not recipient.is_active:
        return None
    try:
        if dedup_key:
            existing = Notification.query.filter_by(
                recipient_id=recipient.id, dedup_key=dedup_key
            ).first()
            if existing:
                return None

        notif = Notification(
            recipient_id=recipient.id,
            recipient_role=recipient.role,
            category=category,
            event_type=event_type,
            dedup_key=dedup_key,
            title=title[:180],
            message=message,
            related_damage_id=damage_id,
            related_repair_id=repair_id,
            link_path=link_path,
            metadata_json=json.dumps(metadata) if metadata else None,
        )
        db.session.add(notif)
        return notif
    except Exception:
        logger.exception("Failed creating notification %s for user %s", event_type, getattr(recipient, "id", None))
        return None


def notify_damage_created(
    dmg: Damage,
    actor: User,
    possible_match_count: int = 0,
    identity_uncertain: bool = False,
) -> None:
    """Trigger notifications when a damage/observation record is submitted."""
    loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"

    # 1. Citizen reporter confirmation (strictly for their own submission)
    if actor.role == "PUBLIC":
        create_notification(
            actor,
            category="report",
            event_type="REPORT_SUBMITTED",
            title=f"Report {dmg.damage_code} submitted successfully",
            message=(
                f"Your {dmg.damage_type.lower()} report at {loc} has been logged "
                f"and queued for inspection review. Current status: {dmg.status}."
            ),
            dedup_key=f"citizen_report_submitted:{dmg.id}",
            damage_id=dmg.id,
            link_path=f"/damages/{dmg.id}",
        )

    # 2. Inspectors: new citizen report, uncertain identity, or possible match
    if actor.role == "PUBLIC" or identity_uncertain or possible_match_count > 0:
        for insp in _active_users_by_role("INSPECTOR"):
            if insp.id == actor.id:
                continue
            if identity_uncertain:
                create_notification(
                    insp,
                    category="inspection",
                    event_type="IDENTITY_REVIEW_NEEDED",
                    title=f"{dmg.damage_code} needs identity review",
                    message=(
                        f"A new {dmg.damage_type.lower()} observation at {loc} was marked "
                        f"\"I'm not sure\" near {possible_match_count} existing record(s)."
                    ),
                    dedup_key=f"insp_identity_uncertain:{dmg.id}",
                    damage_id=dmg.id,
                    link_path=f"/damages/{dmg.id}",
                )
            elif actor.role == "PUBLIC":
                create_notification(
                    insp,
                    category="inspection",
                    event_type="NEW_CITIZEN_REPORT",
                    title=f"New citizen report: {dmg.damage_code}",
                    message=(
                        f"{dmg.effective_severity} {dmg.damage_type.lower()} reported at {loc} "
                        f"awaits inspector confirmation."
                    ),
                    dedup_key=f"insp_new_report:{dmg.id}",
                    damage_id=dmg.id,
                    link_path=f"/repairs?damage_id={dmg.id}",
                )
            elif possible_match_count > 0:
                create_notification(
                    insp,
                    category="inspection",
                    event_type="POSSIBLE_DUPLICATE_MATCH",
                    title=f"Possible nearby match for {dmg.damage_code}",
                    message=(
                        f"New {dmg.damage_type.lower()} at {loc} was saved near "
                        f"{possible_match_count} existing defect(s); verify if linked."
                    ),
                    dedup_key=f"insp_possible_match:{dmg.id}",
                    damage_id=dmg.id,
                    link_path=f"/damages/{dmg.id}",
                )

    # 3. Admin operational alerts: high/critical severity or new citizen report
    if actor.role == "PUBLIC" or dmg.effective_severity in ("High", "Critical"):
        for adm in _active_users_by_role("ADMIN"):
            if adm.id == actor.id:
                continue
            if dmg.effective_severity in ("High", "Critical"):
                create_notification(
                    adm,
                    category="system",
                    event_type="HIGH_SEVERITY_REPORT",
                    title=f"{dmg.effective_severity} severity defect: {dmg.damage_code}",
                    message=f"{dmg.damage_type} at {loc} requires prioritized attention.",
                    dedup_key=f"admin_high_sev:{dmg.id}:{dmg.effective_severity}",
                    damage_id=dmg.id,
                    link_path=f"/damages/{dmg.id}",
                )
            elif actor.role == "PUBLIC":
                create_notification(
                    adm,
                    category="report",
                    event_type="ADMIN_NEW_REPORT",
                    title=f"Citizen report logged: {dmg.damage_code}",
                    message=f"{dmg.damage_type} at {loc} submitted for triage.",
                    dedup_key=f"admin_new_citizen:{dmg.id}",
                    damage_id=dmg.id,
                    link_path=f"/damages/{dmg.id}",
                )


def notify_damage_merged(dmg: Damage, actor: User, recurrence_triggered: bool) -> None:
    loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"
    if recurrence_triggered:
        for recipient in _active_users_by_role("ADMIN", "INSPECTOR"):
            if recipient.id == actor.id:
                continue
            create_notification(
                recipient,
                category="inspection",
                event_type="RECURRENCE_DETECTED",
                title=f"Recurring defect flagged: {dmg.damage_code}",
                message=(
                    f"{dmg.damage_type} at {loc} recurred after previous repair "
                    f"(recurrence #{dmg.recurrence_count})."
                ),
                dedup_key=f"recurrence:{dmg.id}:{dmg.recurrence_count}",
                damage_id=dmg.id,
                link_path=f"/damages/{dmg.id}",
            )


def notify_damage_reviewed(
    dmg: Damage,
    actor: User,
    *,
    status_changed: bool = False,
    assigned_changed: bool = False,
) -> None:
    loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"
    owner = _citizen_owner(dmg)
    if owner and status_changed and dmg.status == "Verified":
        create_notification(
            owner,
            category="report",
            event_type="REPORT_REVIEWED",
            title=f"Report {dmg.damage_code} reviewed",
            message=(
                f"Your {dmg.damage_type.lower()} report at {loc} has been verified by the "
                f"inspection team. Current status: {dmg.status}."
            ),
            dedup_key=f"citizen_reviewed:{dmg.id}:Verified",
            damage_id=dmg.id,
            link_path=f"/damages/{dmg.id}",
        )

    if assigned_changed and dmg.assigned_to_id:
        assignee = db.session.get(User, dmg.assigned_to_id)
        if assignee and assignee.id != actor.id:
            create_notification(
                assignee,
                category="inspection",
                event_type="DAMAGE_ASSIGNED",
                title=f"Report assigned: {dmg.damage_code}",
                message=f"You were assigned {dmg.damage_type.lower()} at {loc} ({dmg.effective_severity}).",
                dedup_key=f"dmg_assigned:{dmg.id}:{assignee.id}:{dmg.updated_at}",
                damage_id=dmg.id,
                link_path=f"/repairs?damage_id={dmg.id}",
            )


def _assignment_message(dmg: Damage, repair: Repair, prefix: str) -> str:
    loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"
    parts = [
        f"{prefix} {dmg.damage_code} (Repair #{repair.id}).",
        f"Location: {loc}.",
        f"Category: {dmg.damage_type}.",
        f"Severity: {dmg.effective_severity} | Priority: {repair.priority}.",
        f"Deadline: {_fmt_dt(repair.due_at)}.",
    ]
    note_txt = repair.deadline_notes or repair.notes
    if note_txt:
        parts.append(f"Notes: {note_txt}")
    return " ".join(parts)


def notify_repair_initiated(dmg: Damage, repair: Repair, actor: User) -> None:
    loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"

    # 1. Citizen notification (accepted for maintenance; never expose assignee details)
    owner = _citizen_owner(dmg)
    if owner:
        create_notification(
            owner,
            category="report",
            event_type="REPORT_ACCEPTED_MAINTENANCE",
            title=f"Report {dmg.damage_code} accepted for maintenance",
            message=(
                f"Maintenance has been scheduled for your reported {dmg.damage_type.lower()} "
                f"at {loc}. Current status: {dmg.status}."
            ),
            dedup_key=f"citizen_repair_init:{repair.id}",
            damage_id=dmg.id,
            repair_id=repair.id,
            link_path=f"/damages/{dmg.id}",
        )

    # 2. Assigned maintenance member or admin unassigned operational alert
    if repair.assigned_to_id:
        assignee = db.session.get(User, repair.assigned_to_id)
        if assignee and assignee.id != actor.id:
            create_notification(
                assignee,
                category="assignment",
                event_type="REPAIR_ASSIGNED",
                title=f"New repair assigned: {dmg.damage_code}",
                message=_assignment_message(dmg, repair, "Assigned"),
                dedup_key=f"repair_assigned:{repair.id}:{assignee.id}",
                damage_id=dmg.id,
                repair_id=repair.id,
                link_path=f"/repairs?damage_id={dmg.id}",
            )
    else:
        for adm in _active_users_by_role("ADMIN"):
            if adm.id == actor.id:
                continue
            create_notification(
                adm,
                category="assignment",
                event_type="UNASSIGNED_REPAIR",
                title=f"Unassigned repair task: {dmg.damage_code}",
                message=f"Repair #{repair.id} at {loc} was initiated without a maintenance assignee.",
                dedup_key=f"admin_unassigned:{repair.id}",
                damage_id=dmg.id,
                repair_id=repair.id,
                link_path=f"/repairs?damage_id={dmg.id}",
            )


def notify_repair_assignment_updated(
    dmg: Damage,
    repair: Repair,
    actor: User,
    *,
    previous_assignee_id: int | None,
    due_changed: bool,
    priority_changed: bool,
    reason: str | None = None,
) -> None:
    assignee_changed = previous_assignee_id != repair.assigned_to_id

    if assignee_changed and previous_assignee_id:
        prev_user = db.session.get(User, previous_assignee_id)
        if prev_user and prev_user.id != actor.id:
            create_notification(
                prev_user,
                category="assignment",
                event_type="REPAIR_REASSIGNED_AWAY",
                title=f"Task reassigned: {dmg.damage_code}",
                message=(
                    f"Repair #{repair.id} ({dmg.damage_code}) has been reassigned from your queue."
                    + (f" Reason: {reason}" if reason else "")
                ),
                dedup_key=f"repair_reassigned_away:{repair.id}:{previous_assignee_id}:{repair.updated_at}",
                damage_id=dmg.id,
                repair_id=repair.id,
                link_path=f"/damages/{dmg.id}",
            )

    if repair.assigned_to_id:
        curr_user = db.session.get(User, repair.assigned_to_id)
        if curr_user and curr_user.id != actor.id:
            if assignee_changed:
                create_notification(
                    curr_user,
                    category="assignment",
                    event_type="REPAIR_ASSIGNED",
                    title=f"Repair assigned: {dmg.damage_code}",
                    message=_assignment_message(dmg, repair, "Assigned"),
                    dedup_key=f"repair_reassigned_to:{repair.id}:{curr_user.id}:{repair.updated_at}",
                    damage_id=dmg.id,
                    repair_id=repair.id,
                    link_path=f"/repairs?damage_id={dmg.id}",
                )
            elif due_changed or priority_changed:
                create_notification(
                    curr_user,
                    category="deadline",
                    event_type="REPAIR_DEADLINE_UPDATED",
                    title=f"Repair schedule updated: {dmg.damage_code}",
                    message=_assignment_message(dmg, repair, "Updated details for")
                    + (f" Change reason: {reason}." if reason else ""),
                    dedup_key=f"repair_sched_upd:{repair.id}:{repair.updated_at}",
                    damage_id=dmg.id,
                    repair_id=repair.id,
                    link_path=f"/repairs?damage_id={dmg.id}",
                )


def notify_repair_started(dmg: Damage, repair: Repair, actor: User) -> None:
    loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"
    owner = _citizen_owner(dmg)
    if owner:
        create_notification(
            owner,
            category="report",
            event_type="REPAIR_WORK_STARTED",
            title=f"Repair work started on {dmg.damage_code}",
            message=(
                f"Repair work has started on your reported {dmg.damage_type.lower()} at {loc}."
            ),
            dedup_key=f"citizen_started:{repair.id}",
            damage_id=dmg.id,
            repair_id=repair.id,
            link_path=f"/damages/{dmg.id}",
        )


def notify_repair_completed(dmg: Damage, repair: Repair, actor: User) -> None:
    loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"
    comp_str = _fmt_dt(repair.completed_at)

    # 1. Notify inspectors that completion is awaiting verification
    for insp in _active_users_by_role("INSPECTOR"):
        if insp.id == actor.id:
            continue
        create_notification(
            insp,
            category="verification",
            event_type="REPAIR_AWAITING_VERIFICATION",
            title=f"Repair completed — verify {dmg.damage_code}",
            message=(
                f"Repair #{repair.id} at {loc} was submitted on {comp_str} "
                f"(AI comparison: {repair.system_recommendation}). Verification required."
            ),
            dedup_key=f"insp_verify_ready:{repair.id}:{comp_str}",
            damage_id=dmg.id,
            repair_id=repair.id,
            link_path=f"/repairs?damage_id={dmg.id}",
        )

    # 2. Notify citizen reporter of repair submission (without falsely claiming verified)
    owner = _citizen_owner(dmg)
    if owner:
        create_notification(
            owner,
            category="report",
            event_type="REPAIR_SUBMITTED",
            title=f"Repair work completed on {dmg.damage_code}",
            message=(
                f"Repair work on your reported {dmg.damage_type.lower()} at {loc} was "
                f"submitted on {comp_str} and is awaiting final inspector verification."
            ),
            dedup_key=f"citizen_submitted_rep:{repair.id}:{comp_str}",
            damage_id=dmg.id,
            repair_id=repair.id,
            link_path=f"/damages/{dmg.id}",
        )


def notify_repair_verified_outcome(
    dmg: Damage, repair: Repair, actor: User, decision: str
) -> None:
    loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"
    comp_str = _fmt_dt(repair.completed_at or repair.reviewed_at)

    if decision == "approve":
        # Notify citizen that their reported defect is verified repaired
        owner = _citizen_owner(dmg)
        if owner:
            defect_label = dmg.damage_type.lower()
            create_notification(
                owner,
                category="report",
                event_type="REPORT_REPAIRED_VERIFIED",
                title=f"Your reported {defect_label} has been repaired.",
                message=(
                    f"Report {dmg.damage_code} at {loc} was verified repaired on {comp_str}. "
                    f"Current status: {dmg.status}."
                ),
                dedup_key=f"citizen_verified:{repair.id}",
                damage_id=dmg.id,
                repair_id=repair.id,
                link_path=f"/damages/{dmg.id}",
            )
    elif decision == "re_inspect":
        for insp in _active_users_by_role("INSPECTOR"):
            if insp.id == actor.id:
                continue
            create_notification(
                insp,
                category="verification",
                event_type="REINSPECTION_REQUESTED",
                title=f"Re-inspection requested: {dmg.damage_code}",
                message=f"Repair #{repair.id} at {loc} requires another field inspection.",
                dedup_key=f"insp_reinspect:{repair.id}:{repair.reviewed_at}",
                damage_id=dmg.id,
                repair_id=repair.id,
                link_path=f"/repairs?damage_id={dmg.id}",
            )
        if repair.assigned_to_id:
            assignee = db.session.get(User, repair.assigned_to_id)
            if assignee and assignee.id != actor.id:
                create_notification(
                    assignee,
                    category="assignment",
                    event_type="ADDITIONAL_WORK_REQUESTED",
                    title=f"Additional inspection/work requested: {dmg.damage_code}",
                    message=(
                        f"Inspector requested further review/work on Repair #{repair.id} at {loc}."
                        + (f" Notes: {repair.verification_notes}" if repair.verification_notes else "")
                    ),
                    dedup_key=f"maint_reinspect:{repair.id}:{repair.reviewed_at}",
                    damage_id=dmg.id,
                    repair_id=repair.id,
                    link_path=f"/repairs?damage_id={dmg.id}",
                )
    elif decision == "reject":
        if repair.assigned_to_id:
            assignee = db.session.get(User, repair.assigned_to_id)
            if assignee and assignee.id != actor.id:
                create_notification(
                    assignee,
                    category="assignment",
                    event_type="REPAIR_REJECTED_REWORK",
                    title=f"Rework required: {dmg.damage_code}",
                    message=(
                        f"Repair #{repair.id} at {loc} was rejected during verification and requires rework."
                        + (f" Notes: {repair.verification_notes}" if repair.verification_notes else "")
                    ),
                    dedup_key=f"maint_rejected:{repair.id}:{repair.reviewed_at}",
                    damage_id=dmg.id,
                    repair_id=repair.id,
                    link_path=f"/repairs?damage_id={dmg.id}",
                )
        if (dmg.repair_attempts or 0) >= 2 or (dmg.recurrence_count or 0) >= 1:
            for adm in _active_users_by_role("ADMIN"):
                if adm.id == actor.id:
                    continue
                create_notification(
                    adm,
                    category="system",
                    event_type="REPEATED_REPAIR_FAILURE",
                    title=f"Repeated repair failure: {dmg.damage_code}",
                    message=(
                        f"Repair #{repair.id} at {loc} failed verification "
                        f"(attempt #{dmg.repair_attempts}, recurrences: {dmg.recurrence_count})."
                    ),
                    dedup_key=f"admin_repeat_fail:{repair.id}:{repair.reviewed_at}",
                    damage_id=dmg.id,
                    repair_id=repair.id,
                    link_path=f"/damages/{dmg.id}",
                )


def notify_workflow_failure(title: str, message: str, link_path: str | None = None, dedup_key: str | None = None) -> None:
    """Alert admins on important background workflow failures (e.g. failed video jobs)."""
    for adm in _active_users_by_role("ADMIN"):
        create_notification(
            adm,
            category="system",
            event_type="WORKFLOW_FAILURE",
            title=title,
            message=message,
            dedup_key=f"{dedup_key}:{adm.id}" if dedup_key else None,
            link_path=link_path,
        )


def run_deadline_reminder_sweep(now: datetime | None = None) -> dict:
    """Evaluate active repair and inspection deadlines and emit deduplicated reminders."""
    ref_now = _as_utc(now) or datetime.now(timezone.utc)
    settings = get_settings_dict()
    due_soon_hours = float(settings.get("deadline_due_soon_hours", 24.0))
    insp_due_soon_hours = float(settings.get("inspection_due_soon_hours", 48.0))
    insp_overdue_hours = float(settings.get("inspection_overdue_hours", 72.0))

    created_count = 0

    # 1. Repair deadlines (incomplete repairs with due_at set)
    active_repairs = Repair.query.filter(
        Repair.due_at.isnot(None),
        Repair.repair_status.in_(("Initiated", "In Progress")),
    ).all()

    for rep in active_repairs:
        dmg = rep.damage
        if not dmg:
            continue
        due_dt = _as_utc(rep.due_at)
        if not due_dt:
            continue
        diff_sec = (due_dt - ref_now).total_seconds()
        due_key = due_dt.isoformat()
        loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"

        if diff_sec < 0:
            overdue_hrs = max(1, int(abs(diff_sec) // 3600))
            if rep.assigned_to_id:
                assignee = db.session.get(User, rep.assigned_to_id)
                if create_notification(
                    assignee,
                    category="deadline",
                    event_type="REPAIR_OVERDUE",
                    title=f"Repair overdue: {dmg.damage_code}",
                    message=f"Repair #{rep.id} at {loc} is overdue by {overdue_hrs}h (due {_fmt_dt(due_dt)}).",
                    dedup_key=f"maint_overdue:{rep.id}:{due_key}",
                    damage_id=dmg.id,
                    repair_id=rep.id,
                    link_path=f"/repairs?damage_id={dmg.id}",
                ):
                    created_count += 1

            for supervisor in _active_users_by_role("ADMIN", "INSPECTOR"):
                if create_notification(
                    supervisor,
                    category="deadline",
                    event_type="REPAIR_OVERDUE_ESCALATION",
                    title=f"Overdue repair requires intervention: {dmg.damage_code}",
                    message=(
                        f"Repair #{rep.id} at {loc} passed its deadline ({_fmt_dt(due_dt)}) "
                        f"by {overdue_hrs}h."
                    ),
                    dedup_key=f"sup_overdue:{rep.id}:{due_key}",
                    damage_id=dmg.id,
                    repair_id=rep.id,
                    link_path=f"/repairs?damage_id={dmg.id}",
                ):
                    created_count += 1
        elif diff_sec <= due_soon_hours * 3600.0 and rep.assigned_to_id:
            rem_hrs = max(1, int(diff_sec // 3600))
            assignee = db.session.get(User, rep.assigned_to_id)
            if create_notification(
                assignee,
                category="deadline",
                event_type="REPAIR_DUE_SOON",
                title=f"Deadline approaching: {dmg.damage_code}",
                message=f"Repair #{rep.id} at {loc} is due in ~{rem_hrs}h ({_fmt_dt(due_dt)}).",
                dedup_key=f"maint_due_soon:{rep.id}:{due_key}",
                damage_id=dmg.id,
                repair_id=rep.id,
                link_path=f"/repairs?damage_id={dmg.id}",
            ):
                created_count += 1

    # 2. Inspection deadlines for unreviewed Reported damages
    pending_reports = Damage.query.filter(Damage.status == "Reported").all()
    for dmg in pending_reports:
        obs_dt = _as_utc(dmg.first_observed_at)
        if not obs_dt:
            continue
        age_hours = (ref_now - obs_dt).total_seconds() / 3600.0
        loc = dmg.road_name or f"{dmg.latitude:.5f}, {dmg.longitude:.5f}"
        if age_hours >= insp_overdue_hours:
            for sup in _active_users_by_role("INSPECTOR", "ADMIN"):
                if create_notification(
                    sup,
                    category="deadline",
                    event_type="INSPECTION_OVERDUE",
                    title=f"Inspection overdue: {dmg.damage_code}",
                    message=f"Reported {dmg.damage_type.lower()} at {loc} has awaited inspection for {int(age_hours)}h.",
                    dedup_key=f"insp_overdue:{dmg.id}",
                    damage_id=dmg.id,
                    link_path=f"/repairs?damage_id={dmg.id}",
                ):
                    created_count += 1
        elif age_hours >= insp_due_soon_hours:
            for insp in _active_users_by_role("INSPECTOR"):
                if create_notification(
                    insp,
                    category="deadline",
                    event_type="INSPECTION_DUE_SOON",
                    title=f"Inspection reminder: {dmg.damage_code}",
                    message=f"Reported {dmg.damage_type.lower()} at {loc} awaits confirmation ({int(age_hours)}h elapsed).",
                    dedup_key=f"insp_due_soon:{dmg.id}",
                    damage_id=dmg.id,
                    link_path=f"/repairs?damage_id={dmg.id}",
                ):
                    created_count += 1

    if created_count > 0:
        db.session.commit()
    return {"created": created_count}
