from collections import defaultdict
from datetime import datetime, timezone
from flask import Blueprint, jsonify, request
from app.models import Damage, DamageHistory, Observation, Repair
from app.services import compute_damage_risk, get_settings_dict
from app.utils.security import require_auth

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api/analytics")


def _filtered_damages():
    query = Damage.query
    severity = request.args.get("severity")
    if severity:
        query = query.filter(
            (Damage.reviewed_severity == severity)
            | ((Damage.reviewed_severity.is_(None)) & (Damage.initial_severity == severity))
        )
    damage_type = request.args.get("damage_type")
    if damage_type:
        query = query.filter(Damage.damage_type == damage_type)
    status = request.args.get("status")
    if status:
        query = query.filter(Damage.status == status)
    location = (request.args.get("location") or "").strip()
    if location:
        like_term = f"%{location}%"
        query = query.filter(
            (Damage.road_name.ilike(like_term)) | (Damage.ward_or_zone.ilike(like_term))
        )
    date_from = request.args.get("date_from")
    if date_from:
        try:
            query = query.filter(Damage.first_observed_at >= datetime.fromisoformat(date_from))
        except ValueError:
            pass
    date_to = request.args.get("date_to")
    if date_to:
        try:
            query = query.filter(Damage.first_observed_at <= datetime.fromisoformat(date_to))
        except ValueError:
            pass
    return query.all()


@analytics_bp.get("/overview")
@require_auth
def overview():
    damages = Damage.query.all()
    observations_total = Observation.query.count()
    repairs = Repair.query.all()
    settings = get_settings_dict()

    total_defects = len(damages)
    critical_defects = sum(1 for d in damages if d.effective_severity == "Critical")
    pending_repairs = sum(
        1 for d in damages if d.status in ("Reported", "Verified", "Repair Initiated", "Recurring")
    )
    verified_repairs = sum(
        1 for r in repairs if r.verification_status == "Verified by Inspector"
    )
    recurring_defects = sum(
        1 for d in damages if d.recurrence_count > 0 or d.status == "Recurring"
    )
    pending_verifications = sum(
        1
        for r in repairs
        if r.repair_status == "Completed"
        and r.verification_status not in ("Verified by Inspector", "Rejected by Inspector")
    )
    open_damages = sum(
        1 for d in damages if d.status not in ("Repaired", "Monitoring")
    )
    repairs_likely_improved = sum(
        1
        for r in repairs
        if r.system_recommendation == "Likely Improved"
        and r.verification_status != "Rejected by Inspector"
    )

    repaired_or_monitoring = sum(
        1 for d in damages if d.status in ("Repaired", "Monitoring")
    )
    repair_completion_rate = (
        round((repaired_or_monitoring / total_defects) * 100.0, 1)
        if total_defects > 0
        else 0.0
    )
    recurring_percentage = (
        round((recurring_defects / total_defects) * 100.0, 1)
        if total_defects > 0
        else 0.0
    )

    severity_dist = {"Low": 0, "Moderate": 0, "High": 0, "Critical": 0}
    status_dist = defaultdict(int)
    scored_damages = []
    for d in damages:
        sev = d.effective_severity
        severity_dist[sev] = severity_dist.get(sev, 0) + 1
        status_dist[d.status] += 1
        risk = compute_damage_risk(d, settings)
        scored_damages.append((d, risk))

    avg_risk = (
        round(sum(r["risk_score"] for _, r in scored_damages) / total_defects, 1)
        if total_defects > 0
        else 0.0
    )
    if total_defects == 0:
        condition_label = "No Data"
    elif avg_risk >= 65:
        condition_label = "Poor — Immediate Attention"
    elif avg_risk >= 40:
        condition_label = "Fair — Active Maintenance"
    else:
        condition_label = "Good — Controlled"

    # Critical / High-risk road sections sorted by risk
    critical_sections = []
    for d, risk in sorted(scored_damages, key=lambda pair: -pair[1]["risk_score"])[:6]:
        critical_sections.append(
            {
                "id": d.id,
                "damage_code": d.damage_code,
                "damage_type": d.damage_type,
                "road_name": d.road_name or f"{d.latitude:.4f}, {d.longitude:.4f}",
                "ward_or_zone": d.ward_or_zone,
                "effective_severity": d.effective_severity,
                "status": d.status,
                "recurrence_count": d.recurrence_count,
                "risk_score": risk["risk_score"],
                "risk_category": risk["risk_category"],
                "is_sample_data": d.is_sample_data,
            }
        )

    recent_activity = [
        h.to_dict()
        for h in DamageHistory.query.order_by(DamageHistory.timestamp.desc()).limit(12).all()
    ]
    recent_observations = [
        {
            "id": o.id,
            "damage_id": o.damage_id,
            "damage_code": o.damage.damage_code if o.damage else None,
            "damage_type": o.damage_type,
            "road_name": o.road_name or (o.damage.road_name if o.damage else None),
            "predicted_severity": o.predicted_severity,
            "observed_at": o.observed_at.isoformat() if o.observed_at else None,
        }
        for o in Observation.query.order_by(Observation.observed_at.desc()).limit(6).all()
    ]

    return jsonify(
        {
            "kpis": {
                "total_observations": observations_total,
                "total_defects": total_defects,
                "open_damages": open_damages,
                "critical_defects": critical_defects,
                "pending_repairs": pending_repairs,
                "verified_repairs": verified_repairs,
                "recurring_defects": recurring_defects,
                "pending_verifications": pending_verifications,
                "repairs_likely_improved": repairs_likely_improved,
            },
            "road_health": {
                "condition_label": condition_label,
                "average_risk_score": avg_risk,
                "repair_completion_rate": repair_completion_rate,
                "recurring_damage_percentage": recurring_percentage,
                "severity_distribution": [
                    {"name": k, "count": v} for k, v in severity_dist.items()
                ],
                "status_distribution": [
                    {"name": k, "count": v} for k, v in status_dist.items()
                ],
            },
            "critical_sections": critical_sections,
            "recent_observations": recent_observations,
            "recent_activity": recent_activity,
        }
    )


@analytics_bp.get("/charts")
@require_auth
def charts():
    damages = _filtered_damages()
    damage_ids = [d.id for d in damages]
    settings = get_settings_dict()

    by_type = defaultdict(int)
    by_severity = {"Low": 0, "Moderate": 0, "High": 0, "Critical": 0}
    by_status = defaultdict(int)
    monthly_damage = defaultdict(lambda: {"month": "", "new_defects": 0, "recurring": 0})
    road_sections = defaultdict(lambda: {"road": "", "count": 0, "recurring": 0, "max_risk": 0.0})

    for d in damages:
        by_type[d.damage_type] += 1
        by_severity[d.effective_severity] = by_severity.get(d.effective_severity, 0) + 1
        by_status[d.status] += 1

        month_key = (
            d.first_observed_at.strftime("%Y-%m") if d.first_observed_at else "Unknown"
        )
        monthly_damage[month_key]["month"] = month_key
        monthly_damage[month_key]["new_defects"] += 1
        if d.recurrence_count > 0 or d.status == "Recurring":
            monthly_damage[month_key]["recurring"] += 1

        risk = compute_damage_risk(d, settings)
        road_key = d.road_name or "Unspecified Location"
        road_sections[road_key]["road"] = road_key
        road_sections[road_key]["count"] += 1
        if d.recurrence_count > 0 or d.status == "Recurring":
            road_sections[road_key]["recurring"] += 1
        road_sections[road_key]["max_risk"] = max(
            road_sections[road_key]["max_risk"], risk["risk_score"]
        )

    repairs = (
        Repair.query.filter(Repair.damage_id.in_(damage_ids)).all()
        if damage_ids
        else []
    )
    monthly_repairs = defaultdict(lambda: {"month": "", "submitted": 0, "verified": 0})
    verification_hours = []
    recurrence_gaps_days = []
    repeated_failures = 0

    for r in repairs:
        m_key = r.created_at.strftime("%Y-%m") if r.created_at else "Unknown"
        monthly_repairs[m_key]["month"] = m_key
        if r.repair_status in ("Completed", "Failed"):
            monthly_repairs[m_key]["submitted"] += 1
        if r.verification_status == "Verified by Inspector":
            monthly_repairs[m_key]["verified"] += 1
        if r.repair_status == "Failed" or r.verification_status == "Rejected by Inspector":
            repeated_failures += 1
        if r.completed_at and r.reviewed_at:
            c_at = r.completed_at if r.completed_at.tzinfo else r.completed_at.replace(tzinfo=timezone.utc)
            rev_at = r.reviewed_at if r.reviewed_at.tzinfo else r.reviewed_at.replace(tzinfo=timezone.utc)
            verification_hours.append(max((rev_at - c_at).total_seconds() / 3600.0, 0.0))

    # Compute time between repair completion and subsequent recurrence observation
    recurring_details = []
    for d in damages:
        if d.recurrence_count > 0 or d.status == "Recurring":
            latest_rep = d.repairs.order_by(Repair.created_at.asc()).first()
            rec_obs = (
                d.observations.order_by(Observation.observed_at.desc()).first()
            )
            if latest_rep and latest_rep.repair_date and rec_obs and rec_obs.observed_at:
                rd = latest_rep.repair_date if latest_rep.repair_date.tzinfo else latest_rep.repair_date.replace(tzinfo=timezone.utc)
                od = rec_obs.observed_at if rec_obs.observed_at.tzinfo else rec_obs.observed_at.replace(tzinfo=timezone.utc)
                gap = (od - rd).total_seconds() / 86400.0
                if gap >= 0:
                    recurrence_gaps_days.append(round(gap, 1))
            recurring_details.append(
                {
                    **d.to_dict(),
                    "last_repair_date": (
                        latest_rep.repair_date.isoformat()
                        if latest_rep and latest_rep.repair_date
                        else None
                    ),
                }
            )

    avg_verification_hours = (
        round(sum(verification_hours) / len(verification_hours), 1)
        if verification_hours
        else None
    )
    avg_recurrence_days = (
        round(sum(recurrence_gaps_days) / len(recurrence_gaps_days), 1)
        if recurrence_gaps_days
        else None
    )

    # Combine monthly trends chronologically
    all_months = sorted(set(monthly_damage.keys()) | set(monthly_repairs.keys()))
    monthly_trends = []
    for m in all_months:
        monthly_trends.append(
            {
                "month": m,
                "new_defects": monthly_damage[m]["new_defects"],
                "recurring": monthly_damage[m]["recurring"],
                "repairs_submitted": monthly_repairs[m]["submitted"],
                "repairs_verified": monthly_repairs[m]["verified"],
            }
        )

    obs_count = (
        Observation.query.filter(Observation.damage_id.in_(damage_ids)).count()
        if damage_ids
        else 0
    )

    return jsonify(
        {
            "total_records": len(damages),
            "total_observations": obs_count,
            "by_type": [{"name": k, "count": v} for k, v in sorted(by_type.items())],
            "by_severity": [{"name": k, "count": v} for k, v in by_severity.items()],
            "by_status": [{"name": k, "count": v} for k, v in sorted(by_status.items())],
            "monthly_trends": monthly_trends,
            "high_risk_roads": sorted(
                road_sections.values(), key=lambda x: (-x["max_risk"], -x["count"])
            )[:8],
            "recurrence_stats": {
                "recurring_defects_count": len(recurring_details),
                "repeated_repair_failures": repeated_failures,
                "avg_days_to_recurrence": avg_recurrence_days,
                "avg_verification_hours": avg_verification_hours,
                "recurring_defects": recurring_details,
            },
        }
    )
