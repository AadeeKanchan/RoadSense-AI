import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from flask import Blueprint, abort, current_app, jsonify, request
from app.ai import compare_repair_images, detector_service
from app.extensions import db
from app.models import Damage, DamageHistory, Repair, RepairDeadlineHistory, TASK_PRIORITIES, User
from app.services import get_settings_dict
from app.services.notification_service import (
    notify_repair_assignment_updated,
    notify_repair_completed,
    notify_repair_initiated,
    notify_repair_started,
    notify_repair_verified_outcome,
)
from app.utils.files import FileValidationError, resolve_safe_upload_path, validate_and_save_image
from app.utils.security import get_current_user, require_auth, require_roles

repairs_bp = Blueprint("repairs", __name__, url_prefix="/api/repairs")


def _due_soon_hours() -> float:
    return float(get_settings_dict().get("deadline_due_soon_hours", 24.0))


def _parse_iso_dt(raw: str | None) -> datetime | None:
    if raw is None or raw == "":
        return None
    s = str(raw).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _validate_assignee(raw_id) -> tuple[int | None, str | None]:
    if raw_id is None or raw_id == "":
        return None, None
    try:
        uid = int(raw_id)
    except (TypeError, ValueError):
        return None, "Invalid assigned_to_id."
    assignee = db.session.get(User, uid)
    if not assignee or not assignee.is_active or assignee.role not in ("ADMIN", "INSPECTOR", "MAINTENANCE"):
        return None, "Assigned user must be an active maintenance, inspector, or admin account."
    return uid, None


@repairs_bp.get("")
@require_auth
def list_repairs():
    user = get_current_user()
    query = Repair.query
    if user.role == "MAINTENANCE":
        query = query.filter((Repair.assigned_to_id == user.id) | (Repair.assigned_to_id.is_(None)))
    damage_id = request.args.get("damage_id")
    if damage_id:
        query = query.filter(Repair.damage_id == int(damage_id))
    verification_status = request.args.get("verification_status")
    if verification_status:
        query = query.filter(Repair.verification_status == verification_status)
    rows = query.order_by(Repair.created_at.desc()).all()
    dsh = _due_soon_hours()
    return jsonify({"repairs": [r.to_dict(due_soon_hours=dsh) for r in rows]})


@repairs_bp.get("/queue")
@require_auth
def get_review_queue():
    """Deterministic sequential inspection & repair verification queue ordered by Damage.id ASC."""
    user = get_current_user()
    scope = (request.args.get("scope") or "pending").strip().lower()
    include_damage_id = request.args.get("include_damage_id")
    inc_dmg_id = int(include_damage_id) if include_damage_id and include_damage_id.isdigit() else None
    dsh = _due_soon_hours()

    damages = Damage.query.order_by(Damage.id.asc()).all()
    items = []
    pending_count = 0

    for dmg in damages:
        dmg_repairs = dmg.repairs.all()  # ordered Repair.created_at desc
        active_repair = next(
            (
                r
                for r in dmg_repairs
                if r.verification_status not in ("Verified by Inspector", "Rejected by Inspector")
            ),
            None,
        )
        chosen_repair = active_repair or (dmg_repairs[0] if dmg_repairs else None)

        if user.role == "MAINTENANCE":
            if not chosen_repair or (
                chosen_repair.assigned_to_id is not None
                and chosen_repair.assigned_to_id != user.id
            ):
                continue

        if active_repair:
            if active_repair.repair_status == "Completed":
                stage = "verify_repair"
            else:
                stage = "awaiting_repair_evidence"
            is_pending = True
        elif dmg.status == "Reported":
            stage = "confirm_damage"
            is_pending = True
        elif dmg.status in ("Verified", "Recurring"):
            stage = "initiate_repair"
            is_pending = True
        else:
            stage = "completed"
            is_pending = False

        if is_pending:
            pending_count += 1

        include_item = (
            scope == "all"
            or (scope == "pending" and (is_pending or dmg.id == inc_dmg_id))
            or (scope == "completed" and not is_pending)
        )
        if not include_item:
            continue

        latest_obs = dmg.observations.first()
        dmg_dict = dmg.to_dict()
        dmg_dict["latest_image_url"] = (
            f"/api/uploads/observations/{latest_obs.image_path}"
            if latest_obs and latest_obs.image_path
            else None
        )
        dmg_dict["latest_annotated_url"] = (
            f"/api/uploads/observations/{latest_obs.annotated_image_path}"
            if latest_obs and latest_obs.annotated_image_path
            else None
        )

        items.append(
            {
                "queue_id": dmg.id,
                "stage": stage,
                "is_pending": is_pending,
                "damage": dmg_dict,
                "repair": chosen_repair.to_dict(due_soon_hours=dsh) if chosen_repair else None,
            }
        )

    return jsonify(
        {
            "items": items,
            "total": len(items),
            "pending_count": pending_count,
            "scope": scope,
        }
    )


@repairs_bp.post("/initiate")
@require_roles("ADMIN", "INSPECTOR", "MAINTENANCE")
def initiate_repair():
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    damage_id = request.form.get("damage_id") or payload.get("damage_id")
    notes = request.form.get("notes") or payload.get("notes") or ""
    raw_assigned = request.form.get("assigned_to_id") if "assigned_to_id" in request.form else payload.get("assigned_to_id")
    raw_due = request.form.get("due_at") if "due_at" in request.form else payload.get("due_at")
    raw_priority = (request.form.get("priority") or payload.get("priority") or "Medium").strip()
    deadline_notes = (request.form.get("deadline_notes") or payload.get("deadline_notes") or "").strip() or None

    if raw_priority not in TASK_PRIORITIES:
        return jsonify({"error": f"Priority must be one of {', '.join(TASK_PRIORITIES)}."}), 400

    assigned_to_id, assign_err = _validate_assignee(raw_assigned)
    if assign_err:
        return jsonify({"error": assign_err}), 400

    try:
        due_at = _parse_iso_dt(raw_due)
    except ValueError:
        return jsonify({"error": "Invalid due_at ISO timestamp format."}), 400

    if not damage_id:
        return jsonify({"error": "damage_id is required."}), 400

    dmg = db.session.get(Damage, int(damage_id))
    if not dmg:
        abort(404, description="Damage record not found.")

    if dmg.status in ("Repaired", "Monitoring"):
        return (
            jsonify(
                {
                    "error": (
                        f"{dmg.damage_code} is already {dmg.status}. "
                        "Record a new recurring observation before initiating another repair."
                    )
                }
            ),
            409,
        )

    existing_active = (
        Repair.query.filter(
            Repair.damage_id == dmg.id,
            Repair.verification_status.notin_(("Verified by Inspector", "Rejected by Inspector")),
        )
        .order_by(Repair.id.desc())
        .first()
    )
    if existing_active:
        return (
            jsonify(
                {
                    "error": (
                        f"An active repair (#{existing_active.id}, status '{existing_active.verification_status}') "
                        f"is already open for {dmg.damage_code}."
                    ),
                    "active_repair_id": existing_active.id,
                }
            ),
            409,
        )
    repairs_dir = Path(current_app.config["REPAIRS_UPLOAD_DIR"])
    obs_dir = Path(current_app.config["OBSERVATIONS_UPLOAD_DIR"])

    before_filename = None
    if "before_image" in request.files and request.files["before_image"].filename:
        try:
            before_filename, _, _ = validate_and_save_image(
                request.files["before_image"], repairs_dir, prefix="before"
            )
        except FileValidationError as exc:
            return jsonify({"error": str(exc)}), 400
    else:
        # Inherit latest observation image as before-repair baseline if available
        latest_obs = dmg.observations.filter_by().first()
        if latest_obs and latest_obs.image_path:
            src_path = resolve_safe_upload_path(obs_dir, latest_obs.image_path)
            if src_path:
                repairs_dir.mkdir(parents=True, exist_ok=True)
                ext = src_path.suffix.lower() or ".jpg"
                before_filename = f"before_{uuid.uuid4().hex}{ext}"
                shutil.copy2(src_path, repairs_dir / before_filename)

    now = datetime.now(timezone.utc)
    repair = Repair(
        damage_id=dmg.id,
        initiated_at=now,
        repair_status="Initiated",
        before_image=before_filename,
        verification_status="Pending Review",
        submitted_by_id=user.id,
        assigned_to_id=assigned_to_id,
        assigned_by_id=user.id if assigned_to_id else None,
        assigned_at=now if assigned_to_id else None,
        due_at=due_at,
        priority=raw_priority,
        deadline_notes=deadline_notes,
        notes=notes.strip() or None,
    )
    dmg.status = "Repair Initiated"
    dmg.repair_attempts = (dmg.repair_attempts or 0) + 1

    db.session.add(repair)
    db.session.flush()
    if due_at is not None or assigned_to_id is not None:
        db.session.add(
            RepairDeadlineHistory(
                repair_id=repair.id,
                previous_due_at=None,
                new_due_at=due_at,
                previous_assigned_to_id=None,
                new_assigned_to_id=assigned_to_id,
                previous_priority=None,
                new_priority=raw_priority,
                reason=deadline_notes or "Initial repair task schedule set.",
                changed_by_id=user.id,
                changed_at=now,
            )
        )
    db.session.add(
        DamageHistory(
            damage_id=dmg.id,
            event_type="REPAIR_INITIATED",
            description=f"Repair attempt #{dmg.repair_attempts} initiated for {dmg.damage_code}.",
            actor_id=user.id,
            timestamp=now,
        )
    )
    db.session.commit()
    try:
        notify_repair_initiated(dmg, repair, user)
        db.session.commit()
    except Exception:
        db.session.rollback()
    return jsonify({"repair": repair.to_dict(due_soon_hours=_due_soon_hours()), "damage": dmg.to_dict()}), 201


@repairs_bp.post("/<int:repair_id>/start")
@require_roles("ADMIN", "INSPECTOR", "MAINTENANCE")
def start_repair_work(repair_id: int):
    repair = db.session.get(Repair, repair_id)
    if not repair:
        abort(404, description="Repair record not found.")
    dmg = db.session.get(Damage, repair.damage_id)
    if not dmg:
        abort(404, description="Damage record not found.")
    user = get_current_user()
    if user.role == "MAINTENANCE" and repair.assigned_to_id and repair.assigned_to_id != user.id:
        return jsonify({"error": "This repair is assigned to another maintenance member."}), 403
    if repair.repair_status == "Completed":
        return jsonify({"error": "Repair is already marked completed."}), 409

    now = datetime.now(timezone.utc)
    repair.repair_status = "In Progress"
    if not repair.started_at:
        repair.started_at = now
    db.session.add(
        DamageHistory(
            damage_id=dmg.id,
            event_type="REPAIR_STARTED",
            description=f"Maintenance work started on Repair #{repair.id} ({dmg.damage_code}).",
            actor_id=user.id,
            timestamp=now,
        )
    )
    db.session.commit()
    try:
        notify_repair_started(dmg, repair, user)
        db.session.commit()
    except Exception:
        db.session.rollback()
    return jsonify({"repair": repair.to_dict(due_soon_hours=_due_soon_hours()), "damage": dmg.to_dict()})


@repairs_bp.patch("/<int:repair_id>/assignment")
@require_roles("ADMIN", "INSPECTOR")
def update_repair_assignment(repair_id: int):
    repair = db.session.get(Repair, repair_id)
    if not repair:
        abort(404, description="Repair record not found.")
    dmg = db.session.get(Damage, repair.damage_id)
    if not dmg:
        abort(404, description="Damage record not found.")
    user = get_current_user()
    data = request.get_json(silent=True) or {}

    prev_assignee = repair.assigned_to_id
    prev_due = repair.due_at
    prev_priority = repair.priority

    new_assignee = prev_assignee
    if "assigned_to_id" in data:
        uid, err = _validate_assignee(data.get("assigned_to_id"))
        if err:
            return jsonify({"error": err}), 400
        new_assignee = uid

    new_due = prev_due
    if "due_at" in data:
        try:
            new_due = _parse_iso_dt(data.get("due_at"))
        except ValueError:
            return jsonify({"error": "Invalid due_at ISO timestamp format."}), 400

    new_priority = prev_priority
    if "priority" in data and data["priority"]:
        cand_prio = str(data["priority"]).strip()
        if cand_prio not in TASK_PRIORITIES:
            return jsonify({"error": f"Priority must be one of {', '.join(TASK_PRIORITIES)}."}), 400
        new_priority = cand_prio

    reason = (data.get("reason") or "").strip() or None
    due_changed = prev_due != new_due
    assignee_changed = prev_assignee != new_assignee
    priority_changed = prev_priority != new_priority

    if due_changed and prev_due is not None and not reason:
        return jsonify({"error": "Please provide a brief reason when revising an existing deadline."}), 400

    now = datetime.now(timezone.utc)
    repair.assigned_to_id = new_assignee
    if assignee_changed and new_assignee is not None:
        repair.assigned_by_id = user.id
        repair.assigned_at = now
    repair.due_at = new_due
    repair.priority = new_priority
    if "deadline_notes" in data:
        repair.deadline_notes = (data.get("deadline_notes") or "").strip() or None

    if due_changed or assignee_changed or priority_changed:
        db.session.add(
            RepairDeadlineHistory(
                repair_id=repair.id,
                previous_due_at=prev_due,
                new_due_at=new_due,
                previous_assigned_to_id=prev_assignee,
                new_assigned_to_id=new_assignee,
                previous_priority=prev_priority,
                new_priority=new_priority,
                reason=reason or "Assignment or schedule updated.",
                changed_by_id=user.id,
                changed_at=now,
            )
        )
        db.session.add(
            DamageHistory(
                damage_id=dmg.id,
                event_type="DEADLINE_UPDATED" if due_changed else "REPAIR_ASSIGNED",
                description=(
                    f"Repair #{repair.id} assignment/deadline updated "
                    f"(priority {new_priority}"
                    + (f", due {new_due.strftime('%Y-%m-%d %H:%M UTC')}" if new_due else "")
                    + ")."
                    + (f" Reason: {reason}" if reason else "")
                ),
                actor_id=user.id,
                timestamp=now,
            )
        )

    db.session.commit()
    try:
        notify_repair_assignment_updated(
            dmg,
            repair,
            user,
            previous_assignee_id=prev_assignee,
            due_changed=due_changed,
            priority_changed=priority_changed,
            reason=reason,
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
    return jsonify({"repair": repair.to_dict(due_soon_hours=_due_soon_hours())})


@repairs_bp.post("/<int:repair_id>/submit")
@require_roles("ADMIN", "INSPECTOR", "MAINTENANCE")
def submit_repair_evidence(repair_id: int):
    repair = db.session.get(Repair, repair_id)
    if not repair:
        abort(404, description="Repair record not found.")
    dmg = db.session.get(Damage, repair.damage_id)
    if not dmg:
        abort(404, description="Damage record not found.")
    user = get_current_user()
    if user.role == "MAINTENANCE" and repair.assigned_to_id and repair.assigned_to_id != user.id:
        return jsonify({"error": "You can only submit completion for repairs assigned to you."}), 403
    repairs_dir = Path(current_app.config["REPAIRS_UPLOAD_DIR"])

    if "before_image" in request.files and request.files["before_image"].filename:
        try:
            repair.before_image, _, _ = validate_and_save_image(
                request.files["before_image"], repairs_dir, prefix="before"
            )
        except FileValidationError as exc:
            return jsonify({"error": f"Before image error: {exc}"}), 400

    if "after_image" not in request.files or not request.files["after_image"].filename:
        return jsonify({"error": "An after-repair image is required to submit completion."}), 400

    try:
        after_name, after_path, _ = validate_and_save_image(
            request.files["after_image"], repairs_dir, prefix="after"
        )
    except FileValidationError as exc:
        return jsonify({"error": f"After image error: {exc}"}), 400

    repair.after_image = after_name
    notes = (request.form.get("notes") or "").strip()
    if notes:
        repair.notes = notes

    now = datetime.now(timezone.utc)
    repair.repair_date = now
    repair.completed_at = now
    repair.repair_status = "Completed"
    repair.submitted_by_id = user.id

    before_path = (
        resolve_safe_upload_path(repairs_dir, repair.before_image)
        if repair.before_image
        else None
    )

    if before_path:
        diff_name = f"diff_{uuid.uuid4().hex}.jpg"
        diff_path = (repairs_dir / diff_name).resolve()
        b_ann_name = f"b_ann_{uuid.uuid4().hex}.jpg"
        a_ann_name = f"a_ann_{uuid.uuid4().hex}.jpg"

        # Preserve prior comparison snapshot in DamageHistory if reassessed
        if repair.comparison_metrics_json:
            db.session.add(
                DamageHistory(
                    damage_id=dmg.id,
                    event_type="REPAIR_REASSESSED",
                    description=f"Previous automated assessment ({repair.system_recommendation}) archived before re-evaluation of Repair #{repair.id}.",
                    actor_id=user.id,
                    metadata_json=repair.comparison_metrics_json,
                    timestamp=now,
                )
            )

        stored_detections = []
        for ob in dmg.observations.all():
            if ob.bbox_json:
                try:
                    parsed = json.loads(ob.bbox_json)
                    if parsed:
                        stored_detections = parsed
                        break
                except ValueError:
                    pass

        target_damage = {
            "damage_id": dmg.id,
            "damage_code": dmg.damage_code,
            "damage_type": dmg.damage_type,
            "stored_detections": stored_detections,
        }
        thresholds = get_settings_dict()

        metrics = compare_repair_images(
            before_path=before_path,
            after_path=after_path,
            diff_output_path=diff_path,
            detector=detector_service,
            before_annotated_path=repairs_dir / b_ann_name,
            after_annotated_path=repairs_dir / a_ann_name,
            target_damage=target_damage,
            thresholds=thresholds,
        )
        repair.diff_image = diff_name
        if metrics.get("ai_comparison", {}).get("detector_available"):
            repair.before_annotated_image = b_ann_name
            repair.after_annotated_image = a_ann_name
        repair.comparison_metrics_json = json.dumps(metrics)
        repair.system_recommendation = metrics["system_recommendation"]
        repair.verification_status = metrics["system_recommendation"]
    else:
        repair.system_recommendation = "Inconclusive"
        repair.verification_status = "Pending Review"
        repair.comparison_metrics_json = json.dumps(
            {
                "system_recommendation": "Inconclusive",
                "rationale": "No before-repair image was available for visual comparison.",
                "verification_disclaimer": (
                    "Inspector manual review is required when before-repair baseline imagery is absent."
                ),
            }
        )

    db.session.add(
        DamageHistory(
            damage_id=dmg.id,
            event_type="REPAIR_SUBMITTED",
            description=(
                f"Repair evidence submitted; automated comparison result: "
                f"{repair.system_recommendation} (awaiting inspector review)."
            ),
            actor_id=user.id,
            timestamp=now,
        )
    )
    db.session.commit()
    try:
        notify_repair_completed(dmg, repair, user)
        db.session.commit()
    except Exception:
        db.session.rollback()
    return jsonify({"repair": repair.to_dict(due_soon_hours=_due_soon_hours())})


@repairs_bp.post("/<int:repair_id>/verify")
@require_roles("ADMIN", "INSPECTOR")
def verify_repair(repair_id: int):
    repair = db.session.get(Repair, repair_id)
    if not repair:
        abort(404, description="Repair record not found.")
    dmg = db.session.get(Damage, repair.damage_id)
    if not dmg:
        abort(404, description="Damage record not found.")
    user = get_current_user()
    data = request.get_json(silent=True) or {}

    decision = (data.get("decision") or "").strip().lower()
    notes = (data.get("verification_notes") or "").strip() or None
    target_status = (data.get("damage_status") or "").strip()
    expected_updated_at = (data.get("expected_updated_at") or "").strip() or None
    allow_reopen = bool(data.get("allow_reopen"))
    now = datetime.now(timezone.utc)

    if decision not in ("approve", "reject", "re_inspect"):
        return jsonify({"error": "Decision must be 'approve', 'reject', or 're_inspect'."}), 400

    current_updated = repair.updated_at.isoformat() if repair.updated_at else None
    if expected_updated_at and current_updated and expected_updated_at != current_updated:
        return (
            jsonify(
                {
                    "error": (
                        "This repair record was updated concurrently by another inspector. "
                        "Reload the queue to review the latest state."
                    )
                }
            ),
            409,
        )

    if (
        decision in ("approve", "reject")
        and repair.verification_status in ("Verified by Inspector", "Rejected by Inspector")
        and not allow_reopen
    ):
        reviewer_label = repair.reviewer.name if repair.reviewer else "another inspector"
        return (
            jsonify(
                {
                    "error": (
                        f"Repair #{repair.id} was already finalized as '{repair.verification_status}' "
                        f"by {reviewer_label}."
                    )
                }
            ),
            409,
        )

    repair.reviewer_id = user.id
    repair.reviewed_at = now
    repair.verification_notes = notes

    if decision == "approve":
        repair.verification_status = "Verified by Inspector"
        repair.repair_status = "Completed"
        dmg.status = target_status if target_status in ("Repaired", "Monitoring") else "Repaired"
        event_type = "REPAIR_VERIFIED"
        desc = f"Repair #{repair.id} verified by inspector ({dmg.status})."
    elif decision == "re_inspect":
        repair.verification_status = "Pending Review"
        repair.repair_status = "In Progress"
        dmg.status = "Repair Initiated"
        event_type = "REPAIR_REINSPECTION_REQUESTED"
        desc = f"Another inspection requested for Repair #{repair.id} ({dmg.damage_code})."
    else:
        repair.verification_status = "Rejected by Inspector"
        repair.repair_status = "Failed"
        dmg.status = "Verified"
        event_type = "REPAIR_REJECTED"
        desc = f"Repair #{repair.id} rejected by inspector; defect remains active."

    if notes:
        desc += f" Notes: {notes}"

    db.session.add(
        DamageHistory(
            damage_id=dmg.id,
            event_type=event_type,
            description=desc,
            actor_id=user.id,
            timestamp=now,
        )
    )
    db.session.commit()
    try:
        notify_repair_verified_outcome(dmg, repair, user, decision)
        db.session.commit()
    except Exception:
        db.session.rollback()
    return jsonify({"repair": repair.to_dict(due_soon_hours=_due_soon_hours()), "damage": dmg.to_dict()})
