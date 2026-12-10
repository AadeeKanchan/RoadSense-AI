"""Permanent Damage Identity Matching Service.

Never merges purely on proximity. Combines geographic distance, damage
category compatibility, and OpenCV visual similarity when images exist,
returning explainable candidate scores for inspector confirmation.
"""

from pathlib import Path
import cv2
from flask import current_app
from app.models import Damage, Observation
from app.services.settings_service import get_settings_dict
from app.utils.files import resolve_safe_upload_path
from app.utils.geo import haversine_meters

CRACK_FAMILY = {
    "longitudinal crack",
    "transverse crack",
    "alligator cracking",
    "edge cracking",
}


def _compute_visual_similarity(img_a_path: Path, img_b_path: Path) -> tuple[float, str]:
    img_a = cv2.imread(str(img_a_path))
    img_b = cv2.imread(str(img_b_path))
    if img_a is None or img_b is None:
        return 0.0, "Images unavailable for visual comparison"

    img_a_small = cv2.resize(img_a, (320, 240))
    img_b_small = cv2.resize(img_b, (320, 240))

    # Color distribution similarity (HSV)
    hsv_a = cv2.cvtColor(img_a_small, cv2.COLOR_BGR2HSV)
    hsv_b = cv2.cvtColor(img_b_small, cv2.COLOR_BGR2HSV)
    hist_a = cv2.calcHist([hsv_a], [0, 1], None, [24, 24], [0, 180, 0, 256])
    hist_b = cv2.calcHist([hsv_b], [0, 1], None, [24, 24], [0, 180, 0, 256])
    cv2.normalize(hist_a, hist_a)
    cv2.normalize(hist_b, hist_b)
    hist_corr = max(0.0, float(cv2.compareHist(hist_a, hist_b, cv2.HISTCMP_CORREL)))

    # Local feature similarity (ORB)
    gray_a = cv2.cvtColor(img_a_small, cv2.COLOR_BGR2GRAY)
    gray_b = cv2.cvtColor(img_b_small, cv2.COLOR_BGR2GRAY)
    orb = cv2.ORB_create(nfeatures=400)
    kp1, des1 = orb.detectAndCompute(gray_a, None)
    kp2, des2 = orb.detectAndCompute(gray_b, None)
    orb_ratio = 0.0
    if des1 is not None and des2 is not None and len(kp1) >= 8 and len(kp2) >= 8:
        matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        matches = matcher.match(des1, des2)
        good = [m for m in matches if m.distance < 52]
        denom = max(min(len(kp1), len(kp2)), 1)
        orb_ratio = min(len(good) / (denom * 0.45), 1.0)

    combined = round(0.55 * hist_corr + 0.45 * orb_ratio, 4)
    note = f"HSV correlation {hist_corr:.2f}, ORB keypoint overlap {orb_ratio:.2f}"
    return combined, note


def find_matching_damages(
    latitude: float,
    longitude: float,
    damage_type: str,
    candidate_image_path: Path | None = None,
) -> dict:
    settings = get_settings_dict()
    max_distance = float(settings.get("match_distance_meters", 30.0))
    score_threshold = float(settings.get("match_score_threshold", 60.0))
    search_radius = max(max_distance * 2.5, 75.0)

    all_damages = Damage.query.all()
    obs_dir = Path(current_app.config["OBSERVATIONS_UPLOAD_DIR"])
    norm_type = (damage_type or "").strip().lower()

    candidates = []
    for dmg in all_damages:
        dist = haversine_meters(latitude, longitude, dmg.latitude, dmg.longitude)
        if dist > search_radius:
            continue

        # Geographic distance score (0..45)
        if dist <= max_distance:
            dist_score = 45.0 * (1.0 - (dist / max(max_distance, 1.0)) * 0.45)
        else:
            # Soft tail beyond preferred threshold up to search_radius
            ratio = (dist - max_distance) / max(search_radius - max_distance, 1.0)
            dist_score = max(0.0, 24.0 * (1.0 - ratio))

        # Category compatibility score (0..25)
        dmg_type_lower = (dmg.damage_type or "").strip().lower()
        if dmg_type_lower == norm_type:
            type_score = 25.0
            type_reason = "Exact damage type match"
        elif dmg_type_lower in CRACK_FAMILY and norm_type in CRACK_FAMILY:
            type_score = 13.0
            type_reason = "Related crack category"
        else:
            type_score = 0.0
            type_reason = "Different damage category"

        # Visual similarity score (0..30)
        visual_score = 0.0
        visual_compared = False
        visual_note = "No reference image available for visual comparison"
        latest_obs = (
            Observation.query.filter_by(damage_id=dmg.id)
            .filter(Observation.image_path.isnot(None))
            .order_by(Observation.observed_at.desc())
            .first()
        )
        latest_image_url = (
            f"/api/uploads/observations/{latest_obs.image_path}"
            if latest_obs and latest_obs.image_path
            else None
        )
        if candidate_image_path and candidate_image_path.is_file():
            if latest_obs and latest_obs.image_path:
                existing_img_path = resolve_safe_upload_path(obs_dir, latest_obs.image_path)
                if existing_img_path:
                    sim, visual_note = _compute_visual_similarity(
                        candidate_image_path, existing_img_path
                    )
                    visual_score = sim * 30.0
                    visual_compared = True

        # If visual comparison wasn't possible, normalize geo+type out of 70 -> 100
        # but apply a small uncertainty cap so GPS alone cannot auto-merge at 100%
        if visual_compared:
            total_score = round(min(dist_score + type_score + visual_score, 100.0), 1)
        else:
            raw_non_visual = dist_score + type_score  # max 70
            total_score = round(min((raw_non_visual / 70.0) * 82.0, 82.0), 1)

        # Do not suggest merging completely incompatible categories unless extremely close + visual match
        recommended = total_score >= score_threshold and (type_score > 0 or visual_score >= 18.0)
        will_trigger_recurrence = dmg.status in ("Repaired", "Monitoring")

        explanation = (
            f"{dist:.1f}m away (threshold {max_distance:.0f}m); {type_reason}; {visual_note}."
        )
        if will_trigger_recurrence and recommended:
            explanation += " Merging will flag this previously repaired defect as Recurring."

        candidates.append(
            {
                "damage_id": dmg.id,
                "damage_code": dmg.damage_code,
                "damage_type": dmg.damage_type,
                "road_name": dmg.road_name,
                "status": dmg.status,
                "effective_severity": dmg.effective_severity,
                "latitude": dmg.latitude,
                "longitude": dmg.longitude,
                "distance_meters": round(dist, 2),
                "distance_score": round(dist_score, 1),
                "type_score": round(type_score, 1),
                "visual_score": round(visual_score, 1),
                "visual_compared": visual_compared,
                "total_score": total_score,
                "recommended_match": recommended,
                "will_trigger_recurrence": will_trigger_recurrence,
                "explanation": explanation,
                "last_observed_at": dmg.last_observed_at.isoformat() if dmg.last_observed_at else None,
                "recurrence_count": dmg.recurrence_count,
                "latest_image_url": latest_image_url,
            }
        )

    candidates.sort(key=lambda c: (-c["total_score"], c["distance_meters"]))
    return {
        "threshold_score": score_threshold,
        "max_distance_meters": max_distance,
        "candidates": candidates[:8],
    }


def generate_next_damage_code() -> str:
    last = Damage.query.order_by(Damage.id.desc()).first()
    next_num = (last.id + 1) if last else 1
    while True:
        code = f"RS-{next_num:06d}"
        if not Damage.query.filter_by(damage_code=code).first():
            return code
        next_num += 1
