from app.extensions import db
from app.models import AppSetting

DEFAULT_SETTINGS = {
    "match_distance_meters": (
        "30",
        "Maximum geographic distance (meters) for strong damage identity matching.",
    ),
    "match_score_threshold": (
        "60",
        "Minimum composite match score (0-100) to suggest merging an observation.",
    ),
    "risk_weight_severity": (
        "35",
        "Risk score weight (%) assigned to damage severity.",
    ),
    "risk_weight_recurrence": (
        "25",
        "Risk score weight (%) assigned to post-repair recurrence count.",
    ),
    "risk_weight_observations": (
        "15",
        "Risk score weight (%) assigned to independent observation frequency.",
    ),
    "risk_weight_duration": (
        "25",
        "Risk score weight (%) assigned to unresolved defect age in days.",
    ),
    "verify_min_roi_change_pct": (
        "8",
        "Minimum visual change (%) inside the target damage ROI to corroborate repair.",
    ),
    "verify_improved_reduction_pct": (
        "50",
        "Minimum target mask area reduction (%) required to classify a repair as Likely Improved.",
    ),
    "verify_unsuccessful_residual_pct": (
        "70",
        "Residual target mask area (%) at or above which a repair is Potentially Unsuccessful.",
    ),
    "deadline_due_soon_hours": (
        "24",
        "Hours before a repair due date when 'Due Soon' reminders trigger.",
    ),
    "inspection_due_soon_hours": (
        "48",
        "Hours after an unreviewed report submission before inspection due-soon alerts trigger.",
    ),
    "inspection_overdue_hours": (
        "72",
        "Hours after an unreviewed report submission before inspection overdue alerts trigger.",
    ),
    "auto_inspect_accept_conf": (
        "0.72",
        "Minimum max-confidence (0-1) required alongside multi-frame consistency and valid segmentation mask for automatic candidate acceptance.",
    ),
    "auto_inspect_min_frames": (
        "2",
        "Minimum tracked frames across video required before Automatic Inspection may accept a damage candidate.",
    ),
    "auto_inspect_reject_conf": (
        "0.30",
        "Confidence below which weak/isolated detections fail automatic inspection validation.",
    ),
    "auto_inspect_min_mask_ratio": (
        "0.003",
        "Minimum normalized mask/box area ratio of frame required to treat a candidate as valid structural damage.",
    ),
    "auto_inspect_min_sharpness": (
        "25",
        "Minimum Laplacian sharpness variance for candidate frame image quality assessment.",
    ),
    "auto_inspect_min_polygon_pts": (
        "4",
        "Minimum segmentation polygon vertices required to trust boundary quality in Automatic Inspection.",
    ),
}


def ensure_default_settings() -> None:
    created = False
    for key, (val, desc) in DEFAULT_SETTINGS.items():
        if not db.session.get(AppSetting, key):
            db.session.add(AppSetting(key=key, value=val, description=desc))
            created = True
    if created:
        db.session.commit()


def get_settings_dict() -> dict[str, float]:
    ensure_default_settings()
    rows = AppSetting.query.all()
    result: dict[str, float] = {}
    for row in rows:
        try:
            result[row.key] = float(row.value)
        except ValueError:
            pass
    return result
