"""Damage-specific OpenCV + YOLOv8 segmentation repair verification pipeline.

Tracks the specific target Damage entity (via stored observation geometry and
YOLOv8 segmentation masks) in a unified, aligned coordinate frame.
Distinguishes between:
  - matched_original (residual or persisting target defect)
  - potential_repaired_patch (oversized/shifted mask over changed cavity pixels)
  - newly_detected_nearby (distinct adjacent defect inside ROI)
  - unrelated (defects outside target ROI)

Image comparison alone cannot prove structural durability or compaction;
automated results never set 'Verified by Inspector' and always require review.
"""

from pathlib import Path
import uuid
import cv2
import numpy as np
from app.ai.severity import normalize_damage_type

CRACK_FAMILY = {
    "longitudinal crack",
    "transverse crack",
    "alligator cracking",
    "edge cracking",
}


def _compute_ssim_map(gray_a: np.ndarray, gray_b: np.ndarray) -> np.ndarray:
    a = gray_a.astype(np.float64)
    b = gray_b.astype(np.float64)
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2

    mu1 = cv2.GaussianBlur(a, (11, 11), 1.5)
    mu2 = cv2.GaussianBlur(b, (11, 11), 1.5)
    mu1_sq = mu1 * mu1
    mu2_sq = mu2 * mu2
    mu1_mu2 = mu1 * mu2

    sigma1_sq = cv2.GaussianBlur(a * a, (11, 11), 1.5) - mu1_sq
    sigma2_sq = cv2.GaussianBlur(b * b, (11, 11), 1.5) - mu2_sq
    sigma12 = cv2.GaussianBlur(a * b, (11, 11), 1.5) - mu1_mu2

    numerator = (2 * mu1_mu2 + c1) * (2 * sigma12 + c2)
    denominator = (mu1_sq + mu2_sq + c1) * (sigma1_sq + sigma2_sq + c2)
    return np.clip(numerator / np.maximum(denominator, 1e-8), -1.0, 1.0)


def _align_after_to_before(
    before_bgr: np.ndarray, after_bgr: np.ndarray
) -> tuple[np.ndarray, dict]:
    """Align after-image to before-image via ORB + Lowe ratio + RANSAC homography."""
    h, w = before_bgr.shape[:2]
    resized_after = cv2.resize(after_bgr, (w, h), interpolation=cv2.INTER_AREA)

    gray_before = cv2.cvtColor(before_bgr, cv2.COLOR_BGR2GRAY)
    gray_after = cv2.cvtColor(resized_after, cv2.COLOR_BGR2GRAY)

    orb = cv2.ORB_create(nfeatures=1200)
    kp1, des1 = orb.detectAndCompute(gray_before, None)
    kp2, des2 = orb.detectAndCompute(gray_after, None)

    if des1 is None or des2 is None or len(kp1) < 12 or len(kp2) < 12:
        return resized_after, {
            "method": "resize_fallback",
            "inliers": 0,
            "good_matches": 0,
            "inlier_ratio": 0.0,
            "scale_factor": 1.0,
            "anisotropy": 1.0,
            "reliability": "Low",
            "reason": "Insufficient visual keypoints for homography alignment.",
        }

    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    raw_matches = matcher.knnMatch(des1, des2, k=2)
    good_matches = []
    for pair in raw_matches:
        if len(pair) == 2:
            m, n = pair
            if m.distance < 0.78 * n.distance:
                good_matches.append(m)

    if len(good_matches) < 12:
        return resized_after, {
            "method": "resize_fallback",
            "inliers": 0,
            "good_matches": len(good_matches),
            "inlier_ratio": 0.0,
            "scale_factor": 1.0,
            "anisotropy": 1.0,
            "reliability": "Low",
            "reason": "Too few consistent feature matches across before/after frames.",
        }

    src_pts = np.float32([kp2[m.trainIdx].pt for m in good_matches]).reshape(-1, 1, 2)
    dst_pts = np.float32([kp1[m.queryIdx].pt for m in good_matches]).reshape(-1, 1, 2)

    homography, mask = cv2.findHomography(src_pts, dst_pts, cv2.RANSAC, 4.5)
    inliers = int(mask.sum()) if mask is not None else 0
    inlier_ratio = round(inliers / max(len(good_matches), 1), 3)

    if homography is None or inliers < 10:
        return resized_after, {
            "method": "resize_fallback",
            "inliers": inliers,
            "good_matches": len(good_matches),
            "inlier_ratio": inlier_ratio,
            "scale_factor": 1.0,
            "anisotropy": 1.0,
            "reliability": "Low",
            "reason": "Homography consensus failed; camera angle or scene may differ substantially.",
        }

    try:
        _, singular_vals, _ = np.linalg.svd(homography[:2, :2])
        s_max = float(singular_vals[0])
        s_min = float(singular_vals[1])
        scale_factor = round((s_max + s_min) * 0.5, 3)
        anisotropy = round(s_max / max(s_min, 1e-6), 3)
        if s_min < 0.42 or s_max > 2.35 or anisotropy > 1.85:
            return resized_after, {
                "method": "resize_fallback",
                "inliers": inliers,
                "good_matches": len(good_matches),
                "inlier_ratio": inlier_ratio,
                "scale_factor": scale_factor,
                "anisotropy": anisotropy,
                "reliability": "Low",
                "reason": "Homography rejected due to excessive camera angle or scale distortion.",
            }
    except np.linalg.LinAlgError:
        return resized_after, {
            "method": "resize_fallback",
            "inliers": 0,
            "good_matches": len(good_matches),
            "inlier_ratio": 0.0,
            "scale_factor": 1.0,
            "anisotropy": 1.0,
            "reliability": "Low",
            "reason": "Degenerate homography matrix.",
        }

    warped = cv2.warpPerspective(
        resized_after, homography, (w, h), borderMode=cv2.BORDER_REPLICATE
    )

    if s_min < 0.68 or s_max > 1.48 or anisotropy > 1.40:
        reliability = "Low"
        reason = (
            f"Alignment succeeded with noticeable scale/perspective shift "
            f"(scale={scale_factor}x, anisotropy={anisotropy}); area comparisons are less reliable."
        )
    elif inliers >= 20 and inlier_ratio >= 0.35:
        reliability = "High"
        reason = "Feature-matched homography alignment succeeded with strong consensus."
    else:
        reliability = "Moderate"
        reason = "Feature-matched homography alignment succeeded with moderate consensus."

    return warped, {
        "method": "orb_homography",
        "inliers": inliers,
        "good_matches": len(good_matches),
        "inlier_ratio": inlier_ratio,
        "scale_factor": scale_factor,
        "anisotropy": anisotropy,
        "reliability": reliability,
        "reason": reason,
    }


def _classes_compatible(target_type: str | None, candidate_class: str | None) -> bool:
    if not target_type:
        return True
    t_norm = normalize_damage_type(target_type).lower()
    c_norm = normalize_damage_type(candidate_class or "").lower()
    if t_norm == "other":
        return True
    if t_norm == c_norm:
        return True
    if t_norm in CRACK_FAMILY and c_norm in CRACK_FAMILY:
        return True
    return False


def _bbox_iou(box_a: list[float], box_b: list[float]) -> float:
    ax1, ay1, ax2, ay2 = [float(v) for v in box_a]
    bx1, by1, bx2, by2 = [float(v) for v in box_b]
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _scale_detection(det: dict, sx: float, sy: float, width: int, height: int) -> dict:
    scaled = dict(det)
    x1, y1, x2, y2 = [float(v) for v in (det.get("bbox") or [0, 0, 0, 0])]
    scaled["bbox"] = [
        round(x1 * sx, 2),
        round(y1 * sy, 2),
        round(x2 * sx, 2),
        round(y2 * sy, 2),
    ]
    if det.get("polygon"):
        scaled["polygon"] = [
            [round(float(pt[0]) * sx, 1), round(float(pt[1]) * sy, 1)]
            for pt in det["polygon"]
        ]
    image_area = max(float(width * height), 1.0)
    if det.get("mask_area_ratio") is None and scaled.get("polygon"):
        pts = np.array(scaled["polygon"], dtype=np.float32)
        if len(pts) >= 3:
            scaled["mask_area_ratio"] = round(float(cv2.contourArea(pts)) / image_area, 4)
            scaled["has_mask"] = True
    return scaled


def _detection_to_mask(det: dict, width: int, height: int) -> np.ndarray:
    mask = np.zeros((height, width), dtype=np.uint8)
    poly = det.get("polygon")
    if poly and len(poly) >= 3:
        pts = np.round(np.array(poly, dtype=np.float32)).astype(np.int32)
        cv2.fillPoly(mask, [pts], 1)
        if int(mask.sum()) > 0:
            return mask
    x1, y1, x2, y2 = [int(round(float(v))) for v in (det.get("bbox") or [0, 0, 0, 0])]
    x1, y1 = max(0, min(x1, width - 1)), max(0, min(y1, height - 1))
    x2, y2 = max(x1 + 1, min(x2, width)), max(y1 + 1, min(y2, height))
    cv2.rectangle(mask, (x1, y1), (x2, y2), 1, -1)
    return mask


def _expand_roi(bbox: list[float], width: int, height: int) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = [float(v) for v in bbox]
    bw = max(x2 - x1, 24.0)
    bh = max(y2 - y1, 24.0)
    pad_x = max(bw * 0.35, 24.0)
    pad_y = max(bh * 0.35, 24.0)
    rx1 = max(0, int(round(x1 - pad_x)))
    ry1 = max(0, int(round(y1 - pad_y)))
    rx2 = min(width, int(round(x2 + pad_x)))
    ry2 = min(height, int(round(y2 + pad_y)))
    if rx2 - rx1 < 48:
        cx = (rx1 + rx2) // 2
        rx1 = max(0, cx - 24)
        rx2 = min(width, rx1 + 48)
    if ry2 - ry1 < 48:
        cy = (ry1 + ry2) // 2
        ry1 = max(0, cy - 24)
        ry2 = min(height, ry1 + 48)
    return rx1, ry1, rx2, ry2


def _local_texture_index(gray_roi: np.ndarray) -> float:
    """Illumination-normalized local RGB gradient texture index (NOT physical road roughness)."""
    gx = cv2.Sobel(gray_roi, cv2.CV_64F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_roi, cv2.CV_64F, 0, 1, ksize=3)
    grad_rms = float(np.sqrt(np.mean(gx * gx + gy * gy)))
    mean_luma = float(np.mean(gray_roi))
    return grad_rms / (mean_luma + 28.0)


def _draw_labeled_contours(
    canvas: np.ndarray,
    mask: np.ndarray,
    bbox: list[float],
    color: tuple[int, int, int],
    label: str,
    fill_alpha: float = 0.25,
) -> None:
    if int(mask.sum()) > 0:
        overlay = canvas.copy()
        overlay[mask > 0] = color
        cv2.addWeighted(overlay, fill_alpha, canvas, 1.0 - fill_alpha, 0, dst=canvas)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(canvas, contours, -1, color, 2)
    x1, y1, x2, y2 = [int(round(float(v))) for v in bbox]
    cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 1)
    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
    ly = max(y1 - 6, th + 6)
    cv2.rectangle(canvas, (x1, ly - th - 5), (x1 + tw + 8, ly + 3), (24, 24, 27), -1)
    cv2.putText(
        canvas, label, (x1 + 4, ly - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (250, 250, 250), 1, cv2.LINE_AA
    )


def compare_repair_images(
    before_path: Path,
    after_path: Path,
    diff_output_path: Path,
    detector=None,
    before_annotated_path: Path | None = None,
    after_annotated_path: Path | None = None,
    target_damage: dict | None = None,
    thresholds: dict | None = None,
) -> dict:
    before_img = cv2.imread(str(before_path))
    after_img = cv2.imread(str(after_path))
    if before_img is None or after_img is None:
        raise ValueError("Could not decode before or after image for comparison.")

    cfg = thresholds or {}
    min_roi_change_pct = float(cfg.get("verify_min_roi_change_pct", 8.0))
    improved_reduction_pct = float(cfg.get("verify_improved_reduction_pct", 50.0))
    unsuccessful_residual_pct = float(cfg.get("verify_unsuccessful_residual_pct", 70.0))

    bh, bw = before_img.shape[:2]
    ah, aw = after_img.shape[:2]
    suitability_warnings: list[str] = []
    if min(bw, bh) < 160 or min(aw, ah) < 160:
        suitability_warnings.append("One or both images have very low resolution (<160px).")
    aspect_before = bw / max(bh, 1)
    aspect_after = aw / max(ah, 1)
    aspect_diff = abs(aspect_before - aspect_after)
    if aspect_diff > 0.55:
        suitability_warnings.append(
            "Before and after aspect ratios differ significantly; framing may not match."
        )

    # Normalize both images to identical processing dimensions (max width 960)
    if bw > 960:
        scale = 960.0 / bw
        pw, ph = 960, max(int(round(bh * scale)), 1)
        before_proc = cv2.resize(before_img, (pw, ph), interpolation=cv2.INTER_AREA)
    else:
        pw, ph = bw, bh
        before_proc = before_img.copy()

    sx, sy = pw / max(bw, 1), ph / max(bh, 1)
    norm_image_area = max(float(pw * ph), 1.0)

    aligned_after, align_info = _align_after_to_before(before_proc, after_img)
    alignment_method = align_info["method"]
    inliers = align_info["inliers"]

    gray_before = cv2.cvtColor(before_proc, cv2.COLOR_BGR2GRAY)
    gray_after = cv2.cvtColor(aligned_after, cv2.COLOR_BGR2GRAY)
    ssim_map = _compute_ssim_map(gray_before, gray_after)
    full_ssim = round(float(np.mean(ssim_map)), 4)

    target_type = (target_damage or {}).get("damage_type")
    stored_dets_raw = (target_damage or {}).get("stored_detections") or []
    stored_dets = [_scale_detection(d, sx, sy, pw, ph) for d in stored_dets_raw]

    detector_available = False
    model_version = None
    model_task = "detect"
    before_dets: list[dict] = []
    after_dets: list[dict] = []

    if detector is not None:
        status = detector.get_status()
        if status.get("ready") and not status.get("looks_like_generic_coco"):
            detector_available = True
            tmp_id = uuid.uuid4().hex
            tmp_b_in = diff_output_path.with_name(f"_proc_b_{tmp_id}.jpg")
            tmp_a_in = diff_output_path.with_name(f"_proc_a_{tmp_id}.jpg")
            tmp_b_ann = diff_output_path.with_name(f"_raw_ann_b_{tmp_id}.jpg")
            tmp_a_ann = diff_output_path.with_name(f"_raw_ann_a_{tmp_id}.jpg")
            try:
                cv2.imwrite(str(tmp_b_in), before_proc)
                cv2.imwrite(str(tmp_a_in), aligned_after)
                b_res = detector.detect(tmp_b_in, tmp_b_ann)
                a_res = detector.detect(tmp_a_in, tmp_a_ann)
                model_version = b_res.get("model_version")
                model_task = b_res.get("task", "detect")
                before_dets = b_res.get("detections", [])
                after_dets = a_res.get("detections", [])
            finally:
                for tmp_f in (tmp_b_in, tmp_a_in, tmp_b_ann, tmp_a_ann):
                    try:
                        if tmp_f.exists():
                            tmp_f.unlink()
                    except OSError:
                        pass

    # Step 1: Identify ONLY the target damage in the before image
    compat_before = [d for d in before_dets if _classes_compatible(target_type, d.get("class_name"))]
    compat_stored = [d for d in stored_dets if _classes_compatible(target_type, d.get("class_name"))]
    ref_stored = (
        max(
            compat_stored,
            key=lambda d: float(d.get("confidence", 0.5)) * (float(d.get("area_ratio", 0.01)) ** 0.5),
        )
        if compat_stored
        else None
    )

    target_before_det: dict | None = None
    target_source = "none"
    if compat_before:
        if ref_stored:
            def _stored_match_score(cand: dict) -> float:
                iou = _bbox_iou(ref_stored["bbox"], cand["bbox"])
                cx_r = (ref_stored["bbox"][0] + ref_stored["bbox"][2]) * 0.5
                cy_r = (ref_stored["bbox"][1] + ref_stored["bbox"][3]) * 0.5
                cx_c = (cand["bbox"][0] + cand["bbox"][2]) * 0.5
                cy_c = (cand["bbox"][1] + cand["bbox"][3]) * 0.5
                dist = ((cx_r - cx_c) ** 2 + (cy_r - cy_c) ** 2) ** 0.5 / max(pw, ph, 1)
                return iou * 2.0 - dist + float(cand.get("confidence", 0.0)) * 0.25

            target_before_det = max(compat_before, key=_stored_match_score)
            target_source = "detector_matched_to_observation"
        else:
            def _primary_score(cand: dict) -> float:
                cx = (cand["bbox"][0] + cand["bbox"][2]) * 0.5 / max(pw, 1)
                cy = (cand["bbox"][1] + cand["bbox"][3]) * 0.5 / max(ph, 1)
                center_bonus = max(0.0, 1.0 - (((cx - 0.5) ** 2 + (cy - 0.5) ** 2) ** 0.5))
                return (
                    float(cand.get("confidence", 0.5)) * 0.55
                    + min(float(cand.get("area_ratio", 0.01)) * 3.0, 0.35)
                    + center_bonus * 0.25
                )

            target_before_det = max(compat_before, key=_primary_score)
            target_source = "detector_primary"
    elif ref_stored:
        target_before_det = ref_stored
        target_source = "stored_observation"

    # Step 2: Target mask & Target ROI
    if target_before_det is not None:
        before_target_mask = _detection_to_mask(target_before_det, pw, ph)
        before_mask_area_px = int(np.sum(before_target_mask > 0))
        before_confidence = float(target_before_det.get("confidence", 0.0))
        rx1, ry1, rx2, ry2 = _expand_roi(target_before_det["bbox"], pw, ph)
        target_identified_before = True
    else:
        rx1, ry1, rx2, ry2 = int(pw * 0.2), int(ph * 0.2), int(pw * 0.8), int(ph * 0.8)
        before_target_mask = np.zeros((ph, pw), dtype=np.uint8)
        before_mask_area_px = 0
        before_confidence = None
        target_identified_before = False

    # Step 3: Outer-frame & ROI OpenCV measurements
    outer_mask = np.ones((ph, pw), dtype=bool)
    outer_mask[ry1:ry2, rx1:rx2] = False
    if int(np.sum(outer_mask)) > 100:
        outer_ssim = round(float(np.mean(ssim_map[outer_mask])), 4)
        outer_luma_shift = round(
            abs(float(np.mean(gray_after[outer_mask])) - float(np.mean(gray_before[outer_mask]))),
            2,
        )
    else:
        outer_ssim = full_ssim
        outer_luma_shift = round(abs(float(np.mean(gray_after)) - float(np.mean(gray_before))), 2)

    if alignment_method == "orb_homography":
        if align_info["reliability"] == "Low":
            alignment_quality = "Poor (Scale/Perspective Distortion)"
        elif inliers >= 20 and align_info["inlier_ratio"] >= 0.35:
            alignment_quality = "Good"
        else:
            alignment_quality = "Fair"
    else:
        if outer_ssim >= 0.55 and aspect_diff <= 0.15 and outer_luma_shift <= 45.0:
            alignment_quality = "Fair (Same Framing)"
        else:
            alignment_quality = "Poor"

    areas_comparable = (
        len(suitability_warnings) == 0
        and alignment_quality != "Poor"
        and "Scale/Perspective Distortion" not in alignment_quality
    )

    roi_before = gray_before[ry1:ry2, rx1:rx2]
    roi_after = gray_after[ry1:ry2, rx1:rx2]
    roi_ssim = round(float(np.mean(ssim_map[ry1:ry2, rx1:rx2])), 4)

    hsv_before_roi = cv2.cvtColor(before_proc[ry1:ry2, rx1:rx2], cv2.COLOR_BGR2HSV)
    hsv_after_roi = cv2.cvtColor(aligned_after[ry1:ry2, rx1:rx2], cv2.COLOR_BGR2HSV)
    hist_b = cv2.calcHist([hsv_before_roi], [0, 1], None, [32, 32], [0, 180, 0, 256])
    hist_a = cv2.calcHist([hsv_after_roi], [0, 1], None, [32, 32], [0, 180, 0, 256])
    cv2.normalize(hist_b, hist_b)
    cv2.normalize(hist_a, hist_a)
    roi_hist_corr = round(float(cv2.compareHist(hist_b, hist_a, cv2.HISTCMP_CORREL)), 4)

    tex_before = _local_texture_index(roi_before)
    tex_after = _local_texture_index(roi_after)
    local_texture_change_pct = round(
        float(np.clip(((tex_after - tex_before) / max(tex_before, 0.25)) * 100.0, -95.0, 200.0)),
        2,
    )

    edges_before = float(np.mean(cv2.Canny(roi_before, 60, 150) > 0))
    edges_after = float(np.mean(cv2.Canny(roi_after, 60, 150) > 0))
    edge_density_delta = round((edges_after - edges_before) * 100.0, 2)

    abs_diff = cv2.absdiff(gray_before, gray_after)
    blurred_diff = cv2.GaussianBlur(abs_diff, (9, 9), 0)
    full_changed_ratio = round(float(np.mean(blurred_diff > 28)) * 100.0, 2)
    roi_changed_ratio = round(float(np.mean(blurred_diff[ry1:ry2, rx1:rx2] > 28)) * 100.0, 2)

    # Exact pixel change strictly inside the original pothole mask cavity
    if before_mask_area_px > 0:
        cavity_changed_pct = round(
            float(np.mean(abs_diff[before_target_mask > 0] > 18)) * 100.0, 2
        )
    else:
        cavity_changed_pct = roi_changed_ratio

    # Step 4: Target-Specific After-Detection Classification
    # Distinguish: matched_original | potential_repaired_patch | newly_detected_nearby | unrelated
    matched_original: list[dict] = []
    potential_patch_cands: list[dict] = []
    newly_detected_cands: list[dict] = []
    unrelated_after_cands: list[dict] = []

    matched_after_union = np.zeros((ph, pw), dtype=np.uint8)
    patch_after_union = np.zeros((ph, pw), dtype=np.uint8)
    candidate_details: list[dict] = []

    max_mask_iou = 0.0
    max_bbox_iou = 0.0

    if target_identified_before and after_dets:
        bx1, by1, bx2, by2 = target_before_det["bbox"]
        bcx, bcy = (bx1 + bx2) * 0.5, (by1 + by2) * 0.5
        b_diag = max(((bx2 - bx1) ** 2 + (by2 - by1) ** 2) ** 0.5, 24.0)

        for idx_a, a_det in enumerate(after_dets):
            a_mask = _detection_to_mask(a_det, pw, ph)
            a_area_px = int(np.sum(a_mask > 0))
            ax1, ay1, ax2, ay2 = a_det["bbox"]
            acx, acy = (ax1 + ax2) * 0.5, (ay1 + ay2) * 0.5
            center_in_roi = (rx1 <= acx <= rx2) and (ry1 <= acy <= ry2)
            centroid_shift_norm = round((((acx - bcx) ** 2 + (acy - bcy) ** 2) ** 0.5) / b_diag, 3)

            if not _classes_compatible(target_type, a_det.get("class_name")):
                unrelated_after_cands.append((a_det, a_mask))
                candidate_details.append(
                    {
                        "index": idx_a,
                        "role": "unrelated",
                        "class_name": a_det.get("class_name"),
                        "confidence": a_det.get("confidence"),
                        "area_px": a_area_px,
                        "mask_iou": 0.0,
                        "note": "Incompatible defect class outside target defect.",
                    }
                )
                continue

            inter = int(np.sum((before_target_mask > 0) & (a_mask > 0)))
            union = int(np.sum((before_target_mask > 0) | (a_mask > 0)))
            m_iou = round(inter / union, 4) if union > 0 else 0.0
            b_iou = round(_bbox_iou(target_before_det["bbox"], a_det["bbox"]), 4)
            recall_orig = round(inter / max(before_mask_area_px, 1), 4)
            precision_orig = round(inter / max(a_area_px, 1), 4)
            area_ratio = round(a_area_px / max(before_mask_area_px, 1), 3)

            overlaps_original = recall_orig >= 0.22 or m_iou >= 0.14 or b_iou >= 0.15

            if overlaps_original:
                # Detect potential repaired asphalt patch false-positive:
                # Never treat a genuinely smaller residual strictly inside the original mask
                # (area_ratio < 0.75 and precision_orig >= 0.70) as a sprawling patch.
                is_smaller_residual = area_ratio < 0.75 and precision_orig >= 0.70
                sprawls_outside = (
                    area_ratio > 1.45
                    or (precision_orig < 0.48 and area_ratio > 1.15)
                    or (centroid_shift_norm > 0.25 and area_ratio > 1.25)
                )
                surface_patched_conflict = (
                    not is_smaller_residual
                    and cavity_changed_pct >= 30.0
                    and roi_hist_corr < 0.85
                    and (precision_orig < 0.65 or m_iou < 0.62 or sprawls_outside)
                )
                extreme_sprawl = area_ratio > 1.75 or (
                    precision_orig < 0.45 and area_ratio > 1.35 and centroid_shift_norm > 0.22
                )
                if (sprawls_outside and cavity_changed_pct >= 20.0) or surface_patched_conflict or extreme_sprawl:
                    role = "potential_repaired_patch"
                    potential_patch_cands.append((a_det, a_mask))
                    patch_after_union = np.maximum(patch_after_union, a_mask)
                    note = (
                        f"Overlaps original defect (recall {recall_orig:.0%}, precision {precision_orig:.0%}, "
                        f"{area_ratio:.2f}x area, shift {centroid_shift_norm:.2f}) while original cavity changed "
                        f"{cavity_changed_pct:.1f}% — may represent a repaired asphalt patch."
                    )
                else:
                    role = "matched_original"
                    matched_original.append((a_det, a_mask))
                    matched_after_union = np.maximum(matched_after_union, a_mask)
                    max_mask_iou = max(max_mask_iou, m_iou)
                    max_bbox_iou = max(max_bbox_iou, b_iou)
                    note = f"Spatially matches original target defect (IoU {m_iou:.2f}, area ratio {area_ratio:.2f}x)."
            elif center_in_roi or centroid_shift_norm <= 0.90:
                role = "newly_detected_nearby"
                newly_detected_cands.append((a_det, a_mask))
                note = "Detected inside ROI with minimal overlap to original defect; treated as a separate nearby defect."
            else:
                role = "unrelated"
                unrelated_after_cands.append((a_det, a_mask))
                note = "Located outside target damage ROI; excluded from repair outcome."

            candidate_details.append(
                {
                    "index": idx_a,
                    "role": role,
                    "class_name": a_det.get("class_name"),
                    "confidence": a_det.get("confidence"),
                    "area_px": a_area_px,
                    "area_pct": round((a_area_px / norm_image_area) * 100.0, 2),
                    "mask_iou": m_iou,
                    "recall_on_original": recall_orig,
                    "precision_on_original": precision_orig,
                    "centroid_shift_norm": centroid_shift_norm,
                    "note": note,
                }
            )
    elif after_dets:
        for idx_a, a_det in enumerate(after_dets):
            a_mask = _detection_to_mask(a_det, pw, ph)
            unrelated_after_cands.append((a_det, a_mask))
            candidate_details.append(
                {
                    "index": idx_a,
                    "role": "unrelated",
                    "class_name": a_det.get("class_name"),
                    "confidence": a_det.get("confidence"),
                    "area_px": int(np.sum(a_mask > 0)),
                    "mask_iou": 0.0,
                    "note": "Target not localized before repair; cannot match.",
                }
            )

    after_mask_area_px = int(np.sum(matched_after_union > 0))
    patch_mask_area_px = int(np.sum(patch_after_union > 0))
    before_mask_area_pct = round((before_mask_area_px / norm_image_area) * 100.0, 2)
    after_mask_area_pct = round((after_mask_area_px / norm_image_area) * 100.0, 2)

    after_confidence = (
        round(max(float(d.get("confidence", 0.0)) for d, _ in matched_original), 4)
        if matched_original
        else (0.0 if detector_available and target_identified_before else None)
    )
    patch_confidence = (
        round(max(float(d.get("confidence", 0.0)) for d, _ in potential_patch_cands), 4)
        if potential_patch_cands
        else None
    )

    if (
        before_mask_area_px > 0
        and areas_comparable
        and not (potential_patch_cands and not matched_original)
    ):
        mask_area_change_pct = round(
            ((after_mask_area_px - before_mask_area_px) / before_mask_area_px) * 100.0, 2
        )
    else:
        mask_area_change_pct = None

    unrelated_before = max(
        0,
        len(before_dets) - (1 if target_source.startswith("detector_") else 0),
    )
    unrelated_after = len(unrelated_after_cands)

    # Step 5: Render clear visual annotations on before, after, and diff images
    if before_annotated_path is not None:
        b_canvas = before_proc.copy()
        for b_det in before_dets:
            if target_before_det is not None and b_det is target_before_det:
                continue
            b_m = _detection_to_mask(b_det, pw, ph)
            _draw_labeled_contours(b_canvas, b_m, b_det["bbox"], (140, 140, 145), "Unrelated", 0.15)
        if target_identified_before:
            _draw_labeled_contours(
                b_canvas,
                before_target_mask,
                target_before_det["bbox"],
                (68, 68, 239),
                f"Target {target_damage.get('damage_code', '')} {(before_confidence or 0):.2f}".strip(),
                0.30,
            )
        cv2.rectangle(b_canvas, (rx1, ry1), (rx2, ry2), (250, 250, 250), 1)
        before_annotated_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(before_annotated_path), b_canvas)

    if after_annotated_path is not None:
        a_canvas = aligned_after.copy()
        for u_det, u_m in unrelated_after_cands:
            _draw_labeled_contours(a_canvas, u_m, u_det["bbox"], (140, 140, 145), "Unrelated", 0.15)
        for n_det, n_m in newly_detected_cands:
            _draw_labeled_contours(
                a_canvas, n_m, n_det["bbox"], (235, 165, 55), f"New Nearby {n_det['confidence']:.2f}", 0.24
            )
        for p_det, p_m in potential_patch_cands:
            _draw_labeled_contours(
                a_canvas, p_m, p_det["bbox"], (11, 158, 245), f"Potential Patch? {p_det['confidence']:.2f}", 0.24
            )
        for m_det, m_m in matched_original:
            _draw_labeled_contours(
                a_canvas, m_m, m_det["bbox"], (68, 68, 239), f"Residual Defect {m_det['confidence']:.2f}", 0.34
            )
        # Overlay original target boundary dashed/thin yellow reference
        if target_identified_before:
            orig_c, _ = cv2.findContours(before_target_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(a_canvas, orig_c, -1, (255, 230, 90), 1)
        cv2.rectangle(a_canvas, (rx1, ry1), (rx2, ry2), (250, 250, 250), 1)
        after_annotated_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(after_annotated_path), a_canvas)

    heatmap = cv2.applyColorMap(blurred_diff, cv2.COLORMAP_INFERNO)
    diff_overlay = cv2.addWeighted(aligned_after, 0.58, heatmap, 0.42, 0)
    if target_identified_before:
        b_contours, _ = cv2.findContours(before_target_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(diff_overlay, b_contours, -1, (255, 220, 90), 2)
    if after_mask_area_px > 0:
        a_contours, _ = cv2.findContours(matched_after_union, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(diff_overlay, a_contours, -1, (68, 68, 255), 2)
    elif patch_mask_area_px > 0:
        p_contours, _ = cv2.findContours(patch_after_union, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(diff_overlay, p_contours, -1, (11, 158, 245), 2)
    cv2.rectangle(diff_overlay, (rx1, ry1), (rx2, ry2), (250, 250, 250), 2)
    diff_output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(diff_output_path), diff_overlay)

    # Step 6: Evidence-Based Assessment Logic
    damage_code = (target_damage or {}).get("damage_code") or "Target Damage"
    evidence_items: list[str] = []
    patch_warning: str | None = None

    if target_identified_before:
        evidence_items.append(
            f"Original {damage_code} identified ({before_mask_area_px:,} px / {before_mask_area_pct}% at {pw}x{ph}"
            + (f", {before_confidence:.0%} confidence)." if before_confidence is not None else ").")
        )
    else:
        evidence_items.append(
            f"Original {damage_code} could not be localized by AI or stored observation geometry."
        )

    evidence_items.append(
        f"Alignment: {alignment_quality} ({alignment_method}, {inliers} inliers, scale={align_info['scale_factor']}x)."
    )
    if unrelated_before > 0 or unrelated_after > 0:
        evidence_items.append(
            f"Excluded {unrelated_before} before / {unrelated_after} after unrelated detection(s) outside target ROI."
        )
    if newly_detected_cands:
        evidence_items.append(
            f"Observed {len(newly_detected_cands)} newly detected nearby defect(s) inside ROI with low overlap to the original defect."
        )

    lighting_conflict = outer_luma_shift > 55.0 or outer_ssim < 0.30

    if suitability_warnings or not areas_comparable:
        recommendation = "Inconclusive"
        reasons = suitability_warnings + [align_info["reason"]]
        rationale = (
            "Comparison is inconclusive because measurements are not reliably comparable across frames: "
            + " ".join(r for r in reasons if r)
        )
    elif lighting_conflict and detector_available and not matched_original:
        recommendation = "Inconclusive"
        evidence_items.append(
            f"Substantial global lighting/shadow shift detected across background pavement (outer SSIM {outer_ssim:.2f}, luma shift {outer_luma_shift:.1f})."
        )
        rationale = (
            "Severe lighting or shadow shift across the scene reduces confidence in visual and segmentation comparison. Inspector review required."
        )
    elif detector_available:
        if not target_identified_before:
            recommendation = "Inconclusive"
            rationale = (
                f"Unable to identify {damage_code} in the before-repair image, so repair outcome cannot be matched reliably."
            )
        elif potential_patch_cands and not matched_original:
            # Original pothole contour is no longer matched, while an oversized/shifted
            # patch-like detection appeared over the changed cavity.
            strong_cavity_repair_evidence = (
                cavity_changed_pct >= 35.0
                and (roi_hist_corr < 0.84 or roi_changed_ratio >= 28.0)
            )
            if strong_cavity_repair_evidence:
                recommendation = "Likely Improved"
                patch_warning = (
                    "Possible asphalt-patch false positive: the model detected a broad overlapping "
                    f"region ({patch_mask_area_px:,} px), which can occur on fresh dark asphalt patches."
                )
                evidence_items.append(
                    f"Original cavity changed {cavity_changed_pct:.1f}% (ROI hist corr {roi_hist_corr:.2f}); "
                    f"broad overlapping candidate ({patch_mask_area_px:,} px) did not match the original pothole contour."
                )
                rationale = (
                    "The original pothole is no longer clearly identifiable in the repaired region. "
                    "A possible asphalt-patch detection remains uncertain."
                )
            else:
                recommendation = "Inconclusive"
                patch_warning = (
                    "Potential repaired asphalt patch detected without decisive cavity change; inspector review required."
                )
                evidence_items.append(
                    f"Ambiguous overlapping candidate ({patch_mask_area_px:,} px) with moderate cavity change ({cavity_changed_pct:.1f}%)."
                )
                rationale = (
                    f"Segmentation flagged a shifted/oversized region over {damage_code} with moderate surface change "
                    f"({cavity_changed_pct:.1f}%). Inspector verification required."
                )
        elif after_mask_area_px == 0:
            if cavity_changed_pct >= min_roi_change_pct or roi_changed_ratio >= min_roi_change_pct or roi_ssim < 0.88:
                recommendation = "Likely Improved"
                evidence_items.append(
                    f"Original defect not detected in aligned after-image; cavity changed {cavity_changed_pct:.1f}% (ROI change {roi_changed_ratio:.1f}%, SSIM {roi_ssim:.2f})."
                )
                rationale = (
                    f"{damage_code} is no longer identifiable in the aligned target region, "
                    f"consistent with {cavity_changed_pct:.1f}% visual surface change inside the original cavity."
                )
            else:
                recommendation = "Inconclusive"
                evidence_items.append(
                    f"Conflicting signal: AI found 0 matching defects after repair, yet original cavity changed only {cavity_changed_pct:.1f}% (SSIM {roi_ssim:.2f})."
                )
                rationale = (
                    "Conflicting AI and visual evidence inside the target cavity (detection dropped without matching surface change). Inspector review required."
                )
        else:
            reduction_pct = -(mask_area_change_pct or 0.0)
            residual_pct = (after_mask_area_px / max(before_mask_area_px, 1)) * 100.0
            if reduction_pct >= improved_reduction_pct and (
                cavity_changed_pct >= 5.0 or roi_changed_ratio >= 5.0 or roi_ssim < 0.88
            ):
                recommendation = "Likely Improved"
                evidence_items.append(
                    f"Matched target mask reduced by {reduction_pct:.1f}% ({before_mask_area_px:,} → {after_mask_area_px:,} px); residual edge anomaly requires inspection."
                )
                rationale = (
                    f"{damage_code} matched mask area decreased by {reduction_pct:.1f}% ({before_mask_area_px:,} → {after_mask_area_px:,} px), "
                    "indicating partial improvement with residual defect requiring inspector verification."
                )
            elif residual_pct >= unsuccessful_residual_pct:
                recommendation = "Potentially Unsuccessful"
                evidence_items.append(
                    f"Matched target defect persists at its original location ({after_mask_area_px:,} px vs {before_mask_area_px:,} px before; {residual_pct:.0f}% residual, mask IoU {max_mask_iou:.2f})."
                )
                rationale = (
                    f"{damage_code} remains identifiable at the original defect location with {residual_pct:.0f}% of original mask area "
                    f"({before_mask_area_px:,} → {after_mask_area_px:,} px)."
                )
            else:
                recommendation = "Inconclusive"
                evidence_items.append(
                    f"Partial residual mask remains ({before_mask_area_px:,} → {after_mask_area_px:,} px; {reduction_pct:.1f}% reduction)."
                )
                rationale = (
                    f"Partial mask change ({reduction_pct:.1f}% reduction) is inconclusive without field inspection."
                )
    else:
        if roi_changed_ratio >= 12.0 and (local_texture_change_pct <= -10.0 or edge_density_delta <= -2.0):
            recommendation = "Likely Improved"
            evidence_items.append(
                f"Target ROI changed {roi_changed_ratio}% with reduced local RGB texture ({local_texture_change_pct:+.1f}%)."
            )
            rationale = (
                f"Target ROI changed across {roi_changed_ratio}% with smoother local RGB texture ({local_texture_change_pct:+.1f}%). "
                "AI weights not loaded; visual evidence only."
            )
        elif roi_changed_ratio < 5.0 and roi_ssim >= 0.88:
            recommendation = "Potentially Unsuccessful"
            evidence_items.append(
                f"Target ROI shows minimal visual change ({roi_changed_ratio}%, ROI SSIM {roi_ssim:.2f})."
            )
            rationale = (
                f"Minimal visual change inside target ROI ({roi_changed_ratio}%, SSIM {roi_ssim:.2f}) indicates defect likely remains."
            )
        else:
            recommendation = "Inconclusive"
            evidence_items.append(
                f"ROI changed {roi_changed_ratio}% (SSIM {roi_ssim:.2f}) without decisive texture smoothing."
            )
            rationale = "OpenCV ROI metrics alone are inconclusive; human inspector verification required."

    return {
        "target_damage_code": (target_damage or {}).get("damage_code"),
        "target_damage_type": target_type,
        "target_identified_before": target_identified_before,
        "target_source": target_source,
        "target_roi": [rx1, ry1, rx2, ry2],
        "normalization_resolution": f"{pw}x{ph}",
        "areas_comparable": areas_comparable,
        "alignment_method": alignment_method,
        "alignment_quality": alignment_quality,
        "alignment_reliability": align_info["reliability"],
        "alignment_scale_factor": align_info["scale_factor"],
        "alignment_anisotropy": align_info["anisotropy"],
        "alignment_inliers": inliers,
        "alignment_inlier_ratio": align_info["inlier_ratio"],
        "ssim_score": full_ssim,
        "roi_ssim_score": roi_ssim,
        "outer_ssim_score": outer_ssim,
        "outer_luma_shift": outer_luma_shift,
        "histogram_correlation": roi_hist_corr,
        "changed_area_percent": full_changed_ratio,
        "roi_changed_area_percent": roi_changed_ratio,
        "cavity_changed_percent": cavity_changed_pct,
        "local_texture_change_percent": local_texture_change_pct,
        "local_texture_note": (
            "Measures local RGB gradient texture variation inside the target ROI; "
            "not a physical road roughness (IRI) or subsurface compaction measurement."
        ),
        "edge_density_delta_percent": edge_density_delta,
        "suitability_warnings": suitability_warnings,
        "patch_warning": patch_warning,
        "candidate_detections": candidate_details,
        "target_mask_metrics": {
            "before_mask_area_px": before_mask_area_px,
            "before_mask_area_pct": before_mask_area_pct,
            "after_mask_area_px": after_mask_area_px,
            "after_mask_area_pct": after_mask_area_pct,
            "patch_candidate_area_px": patch_mask_area_px,
            "mask_area_change_percent": mask_area_change_pct,
            "before_confidence": round(before_confidence, 4) if before_confidence is not None else None,
            "after_confidence": after_confidence,
            "patch_confidence": patch_confidence,
            "max_mask_iou": round(max_mask_iou, 4),
            "max_bbox_iou": round(max_bbox_iou, 4),
            "matched_after_count": len(matched_original),
            "potential_patch_count": len(potential_patch_cands),
            "newly_detected_count": len(newly_detected_cands),
            "unrelated_before_ignored": unrelated_before,
            "unrelated_after_ignored": unrelated_after,
        },
        "ai_comparison": {
            "detector_available": detector_available,
            "model_version": model_version,
            "task": model_task,
            "before_detections": len(before_dets) if detector_available else None,
            "after_detections": len(after_dets) if detector_available else None,
            "target_before_area_px": before_mask_area_px,
            "target_after_area_px": after_mask_area_px,
        },
        "evidence_summary": evidence_items,
        "system_recommendation": recommendation,
        "rationale": rationale,
        "verification_disclaimer": (
            "Automated visual and mask comparison cannot verify subsurface compaction or long-term "
            "repair durability. Disappearance from an image or a patch warning is not definitive proof; inspector review is mandatory."
        ),
    }
