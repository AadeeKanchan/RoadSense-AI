"""Modular road damage severity estimation.

Note: Bounding-box area relative to image dimensions is only a visual proxy
and does not represent true physical pothole depth or dimensions.
Initial severity is always treated as an estimate subject to inspector review.
"""

CLASS_BASE_WEIGHT = {
    "pothole": 1.35,
    "alligator cracking": 1.25,
    "alligator crack": 1.25,
    "rutting": 1.15,
    "surface rutting": 1.15,
    "transverse crack": 1.0,
    "longitudinal crack": 0.95,
    "edge cracking": 1.0,
    "repair": 0.6,
}


def normalize_damage_type(raw_label: str) -> str:
    label = (raw_label or "").strip()
    lower = label.lower().replace("_", " ").replace("-", " ")
    mapping = {
        "d00": "Longitudinal Crack",
        "d10": "Transverse Crack",
        "d20": "Alligator Cracking",
        "d40": "Pothole",
        "pothole": "Pothole",
        "potholes": "Pothole",
        "road pothole": "Pothole",
        "longitudinal crack": "Longitudinal Crack",
        "transverse crack": "Transverse Crack",
        "alligator crack": "Alligator Cracking",
        "alligator cracking": "Alligator Cracking",
        "edge cracking": "Edge Cracking",
        "rutting": "Surface Rutting",
        "surface rutting": "Surface Rutting",
    }
    return mapping.get(lower, label.title() if label else "Other")


def estimate_severity(
    detections: list[dict],
    image_width: int,
    image_height: int,
    road_context: str | None = None,
) -> dict:
    if not detections:
        return {
            "predicted_severity": "Low",
            "score": 0.0,
            "is_estimated": True,
            "disclaimer": (
                "Initial severity is an automated visual estimate and does not "
                "represent actual physical defect dimensions."
            ),
            "factors": {
                "max_area_ratio": 0.0,
                "total_area_ratio": 0.0,
                "primary_class": None,
                "max_confidence": 0.0,
                "detection_count": 0,
            },
        }

    image_area = max(float(image_width * image_height), 1.0)
    total_area = 0.0
    max_area_ratio = 0.0
    max_conf = 0.0
    weighted_score = 0.0
    primary_det = detections[0]

    has_masks = any(det.get("has_mask") for det in detections)

    for det in detections:
        bbox = det.get("bbox") or [0, 0, 0, 0]
        box_w = max(0.0, float(bbox[2]) - float(bbox[0]))
        box_h = max(0.0, float(bbox[3]) - float(bbox[1]))
        bbox_ratio = (box_w * box_h) / image_area
        area_ratio = float(det.get("mask_area_ratio") or det.get("area_ratio") or bbox_ratio)
        total_area += area_ratio
        conf = float(det.get("confidence", 0.5))
        cls_name = str(det.get("class_name", "Other")).lower()
        class_weight = CLASS_BASE_WEIGHT.get(cls_name, 1.0)

        det_score = (min(area_ratio * 4.5, 1.0) * 60.0 + conf * 25.0) * class_weight
        if det_score > weighted_score:
            weighted_score = det_score
            primary_det = det
        if area_ratio > max_area_ratio:
            max_area_ratio = area_ratio
        if conf > max_conf:
            max_conf = conf

    # Account for multiple defects in a single frame
    multi_bonus = min(max(len(detections) - 1, 0) * 6.0, 18.0)
    context_bonus = 5.0 if road_context and "arterial" in road_context.lower() else 0.0
    final_score = round(min(weighted_score + multi_bonus + context_bonus, 100.0), 2)

    if final_score >= 72.0 or max_area_ratio >= 0.18:
        severity = "Critical"
    elif final_score >= 48.0 or max_area_ratio >= 0.08:
        severity = "High"
    elif final_score >= 25.0 or max_area_ratio >= 0.025:
        severity = "Moderate"
    else:
        severity = "Low"

    return {
        "predicted_severity": severity,
        "score": final_score,
        "is_estimated": True,
        "disclaimer": (
            "Initial severity is an estimated visual classification from relative "
            f"{'segmentation mask' if has_masks else 'bounding-box'} area, defect class, "
            "and confidence; it is not a physical measurement."
        ),
        "factors": {
            "max_area_ratio": round(max_area_ratio, 4),
            "total_area_ratio": round(min(total_area, 1.0), 4),
            "primary_class": primary_det.get("class_name"),
            "max_confidence": round(max_conf, 4),
            "detection_count": len(detections),
        },
    }
