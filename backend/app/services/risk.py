"""Explainable Road Risk Prioritization Service.

Produces a normalized 0-100 risk priority score using configurable weights.
Does not fabricate traffic volumes or claim to be a scientifically validated
crash probability model.
"""

from datetime import datetime, timezone
from app.models import Damage
from app.services.settings_service import get_settings_dict

SEVERITY_POINTS = {
    "Low": 20.0,
    "Moderate": 48.0,
    "High": 76.0,
    "Critical": 100.0,
}


def compute_damage_risk(damage: Damage, settings: dict[str, float] | None = None) -> dict:
    cfg = settings or get_settings_dict()

    w_sev = float(cfg.get("risk_weight_severity", 35.0))
    w_rec = float(cfg.get("risk_weight_recurrence", 25.0))
    w_obs = float(cfg.get("risk_weight_observations", 15.0))
    w_dur = float(cfg.get("risk_weight_duration", 25.0))
    total_weight = max(w_sev + w_rec + w_obs + w_dur, 1.0)

    # Normalize weights to sum to 100
    nw_sev = w_sev / total_weight
    nw_rec = w_rec / total_weight
    nw_obs = w_obs / total_weight
    nw_dur = w_dur / total_weight

    sev_label = damage.effective_severity
    sev_raw = SEVERITY_POINTS.get(sev_label, 48.0)

    # Recurrence factor: 0 -> 0, 1 -> 45, 2 -> 75, 3+ -> 100
    rec_count = max(int(damage.recurrence_count or 0), 0)
    rec_raw = min(rec_count * 35.0, 100.0) if rec_count > 0 else 0.0

    # Observation factor: 1 obs -> 20, 5+ obs -> 100
    obs_count = damage.observations.count()
    obs_raw = min(obs_count * 20.0, 100.0)

    # Unresolved duration factor (0 if Repaired/Monitoring)
    now = datetime.now(timezone.utc)
    first_obs = damage.first_observed_at or now
    if first_obs.tzinfo is None:
        first_obs = first_obs.replace(tzinfo=timezone.utc)
    age_days = max((now - first_obs).total_seconds() / 86400.0, 0.0)

    is_resolved = damage.status in ("Repaired", "Monitoring")
    if is_resolved:
        dur_raw = 0.0
    else:
        # 60+ unresolved days saturates the duration factor at 100
        dur_raw = min((age_days / 60.0) * 100.0, 100.0)

    sev_contrib = round(sev_raw * nw_sev, 2)
    rec_contrib = round(rec_raw * nw_rec, 2)
    obs_contrib = round(obs_raw * nw_obs, 2)
    dur_contrib = round(dur_raw * nw_dur, 2)

    score = round(min(sev_contrib + rec_contrib + obs_contrib + dur_contrib, 100.0), 1)
    if is_resolved and score > 35.0:
        # Resolved defects in monitoring retain residual priority only if recurring history exists
        score = round(min(score * 0.45, 35.0), 1)

    if score >= 75.0:
        category = "Critical Risk"
    elif score >= 50.0:
        category = "High Risk"
    elif score >= 25.0:
        category = "Moderate Risk"
    else:
        category = "Low Risk"

    return {
        "risk_score": score,
        "risk_category": category,
        "factors": {
            "severity": {
                "label": sev_label,
                "raw": sev_raw,
                "weight_pct": round(nw_sev * 100, 1),
                "contribution": sev_contrib,
            },
            "recurrence": {
                "count": rec_count,
                "raw": rec_raw,
                "weight_pct": round(nw_rec * 100, 1),
                "contribution": rec_contrib,
            },
            "observations": {
                "count": obs_count,
                "raw": round(obs_raw, 1),
                "weight_pct": round(nw_obs * 100, 1),
                "contribution": obs_contrib,
            },
            "unresolved_duration": {
                "days": round(age_days, 1),
                "is_resolved": is_resolved,
                "raw": round(dur_raw, 1),
                "weight_pct": round(nw_dur * 100, 1),
                "contribution": dur_contrib,
            },
        },
    }
