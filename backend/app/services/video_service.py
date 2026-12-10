"""Video road inspection pipeline: frame extraction, YOLOv8 segmentation,
cross-frame temporal damage tracking, GPS/GPX timestamp association, and background queue.
"""

from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import shutil
import cv2
import numpy as np
from flask import current_app
from app.ai import detector_service
from app.ai.severity import estimate_severity
from app.extensions import db
from app.models import (
    Damage,
    DamageHistory,
    Observation,
    VideoDamageCandidate,
    VideoDetection,
    VideoFrame,
    VideoInspection,
)
from app.services.matching import generate_next_damage_code
from app.services.settings_service import get_settings_dict
from app.utils.files import remove_directory_tree, resolve_safe_nested_path, resolve_safe_upload_path
from app.utils.geo import haversine_meters
from app.utils.video_geo import parse_iso_datetime, resolve_gps_for_timestamp

_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="roadsense-video")
SEVERITY_RANK = {"Low": 1, "Moderate": 2, "High": 3, "Critical": 4}


def generate_next_video_code() -> str:
    last = VideoInspection.query.order_by(VideoInspection.id.desc()).first()
    next_num = (last.id + 1) if last else 1
    while True:
        code = f"VID-{next_num:06d}"
        if not VideoInspection.query.filter_by(video_code=code).first():
            return code
        next_num += 1


def _bbox_iou(a: list[float], b: list[float]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _det_mask(det: dict, width: int, height: int, scale_w: int = 160, scale_h: int = 120) -> np.ndarray:
    mask = np.zeros((scale_h, scale_w), dtype=np.uint8)
    sx = scale_w / max(width, 1)
    sy = scale_h / max(height, 1)
    poly = det.get("polygon") or []
    if len(poly) >= 3:
        pts = np.round(np.array([[pt[0] * sx, pt[1] * sy] for pt in poly], dtype=np.float32)).astype(np.int32)
        cv2.fillPoly(mask, [pts], 1)
        if int(mask.sum()) > 0:
            return mask
    bx1, by1, bx2, by2 = det["bbox"]
    cv2.rectangle(
        mask,
        (max(0, int(bx1 * sx)), max(0, int(by1 * sy))),
        (min(scale_w, int(bx2 * sx)), min(scale_h, int(by2 * sy))),
        1,
        -1,
    )
    return mask


def _mask_iou(mask_a: np.ndarray, mask_b: np.ndarray) -> float:
    inter = int(np.sum((mask_a > 0) & (mask_b > 0)))
    if inter == 0:
        return 0.0
    union = int(np.sum((mask_a > 0) | (mask_b > 0)))
    return inter / union if union > 0 else 0.0


def _shift_mask(mask: np.ndarray, dx_scaled: int, dy_scaled: int) -> np.ndarray:
    if dx_scaled == 0 and dy_scaled == 0:
        return mask
    h, w = mask.shape[:2]
    m = np.float32([[1, 0, dx_scaled], [0, 1, dy_scaled]])
    return cv2.warpAffine(mask, m, (w, h), flags=cv2.INTER_NEAREST)


def _compute_frame_signature(frame_bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    small_gray = cv2.resize(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY), (160, 90))
    hist = cv2.calcHist([small_gray], [0], None, [32], [0, 256])
    cv2.normalize(hist, hist)
    return small_gray, hist


def _is_near_duplicate_frame(
    prev_gray: np.ndarray | None,
    prev_hist: np.ndarray | None,
    curr_gray: np.ndarray,
    curr_hist: np.ndarray,
    threshold: float,
) -> bool:
    if prev_gray is None or prev_hist is None:
        return False
    corr = float(cv2.compareHist(prev_hist, curr_hist, cv2.HISTCMP_CORREL))
    mean_diff = float(np.mean(cv2.absdiff(prev_gray, curr_gray)))
    return corr >= threshold and mean_diff <= 3.0


def track_detections_across_frames(
    detections: list[dict],
    frame_width: int,
    frame_height: int,
    sample_interval_seconds: float,
) -> list[dict]:
    """Associate frame detections temporally into unique physical defect candidates.

    Strictly enforces 1-to-1 matching per frame so nearby potholes in the same frame
    never merge together. Uses bbox IoU, mask IoU, class, and velocity-predicted
    centroid displacement. Marks low-overlap/gapped links as 'Uncertain'.
    """
    if not detections:
        return []

    w = max(int(frame_width or 640), 1)
    h = max(int(frame_height or 480), 1)
    diag = max(math.hypot(w, h), 1.0)
    scale_w, scale_h = 160, 120

    # Group chronologically by frame_index
    by_frame: dict[int, list[dict]] = {}
    for d in detections:
        by_frame.setdefault(int(d["frame_index"]), []).append(d)
    ordered_frames = sorted(by_frame.keys())

    max_gap_seconds = max(sample_interval_seconds * 2.6, 3.0)
    tracks: list[dict] = []

    for f_idx in ordered_frames:
        frame_dets = by_frame[f_idx]
        frame_ts = float(frame_dets[0]["timestamp_seconds"])

        # Precompute geometry & masks for current frame detections
        det_infos = []
        for d in frame_dets:
            bx1, by1, bx2, by2 = d["bbox"]
            cx = (bx1 + bx2) * 0.5
            cy = (by1 + by2) * 0.5
            bw = max(bx2 - bx1, 1.0)
            bh = max(by2 - by1, 1.0)
            area = max(float(d.get("mask_area_ratio") or ((bw * bh) / (w * h))), 1e-5)
            mask = _det_mask(d, w, h, scale_w=scale_w, scale_h=scale_h)
            det_infos.append(
                {
                    "det": d,
                    "cx": cx,
                    "cy": cy,
                    "bw": bw,
                    "bh": bh,
                    "area": area,
                    "mask": mask,
                }
            )

        # Build valid candidate edges (track_idx, det_idx, score, link_uncertain, note)
        edges: list[tuple[float, int, int, bool, str]] = []
        for t_idx, tr in enumerate(tracks):
            dt = frame_ts - tr["last_timestamp"]
            if dt <= 0 or dt > max_gap_seconds:
                continue
            gap_frames = int(tr.get("missed_steps", 0))
            pred_cx = tr["last_cx"] + tr["vx"] * dt
            pred_cy = tr["last_cy"] + tr["vy"] * dt
            dx_scaled = int(round((pred_cx - tr["last_cx"]) * (scale_w / w)))
            dy_scaled = int(round((pred_cy - tr["last_cy"]) * (scale_h / h)))
            shifted_tr_mask = _shift_mask(tr["last_mask"], dx_scaled, dy_scaled)

            for d_idx, info in enumerate(det_infos):
                d = info["det"]
                if d["damage_type"].lower() != tr["damage_type"].lower():
                    continue

                b_iou = _bbox_iou(tr["last_bbox"], d["bbox"])
                m_iou_raw = _mask_iou(tr["last_mask"], info["mask"])
                m_iou_shifted = _mask_iou(shifted_tr_mask, info["mask"])
                m_iou = max(m_iou_raw, m_iou_shifted)

                raw_dist_norm = math.hypot(info["cx"] - tr["last_cx"], info["cy"] - tr["last_cy"]) / diag
                pred_dist_norm = math.hypot(info["cx"] - pred_cx, info["cy"] - pred_cy) / diag

                area_ratio = info["area"] / max(tr["last_area"], 1e-6)
                plausible_scale = 0.20 <= area_ratio <= 4.8

                # Gate against merging physically separate defects
                size_norm = max(math.hypot(tr["last_bw"], tr["last_bh"]), math.hypot(info["bw"], info["bh"])) / diag
                max_allowed_dist = max(0.18, min(0.38, size_norm * 2.2 + 0.08 * min(dt, 2.5)))

                strong_overlap = (m_iou_raw >= 0.14 or b_iou >= 0.22) and raw_dist_norm <= 0.22
                motion_track = (
                    (m_iou_shifted >= 0.12 or pred_dist_norm <= max(size_norm * 0.9, 0.09))
                    and raw_dist_norm <= max_allowed_dist
                    and plausible_scale
                )

                if not (strong_overlap or motion_track):
                    continue

                # Composite association score
                dist_component = max(0.0, 1.0 - (pred_dist_norm / max_allowed_dist))
                score = (
                    0.40 * m_iou
                    + 0.30 * b_iou
                    + 0.30 * dist_component
                )
                if b_iou < 0.05 and m_iou < 0.05 and pred_dist_norm > 0.12:
                    continue

                link_uncertain = False
                note = "Continuous overlap/motion match."
                if gap_frames > 0 or dt > sample_interval_seconds * 2.1:
                    link_uncertain = True
                    note = f"Linked across {dt:.1f}s frame gap."
                elif m_iou_raw < 0.08 and b_iou < 0.12:
                    link_uncertain = True
                    note = "Matched via centroid displacement with low static frame overlap."

                edges.append((score, t_idx, d_idx, link_uncertain, note))

        # Greedy 1-to-1 assignment (highest score first) so same-frame defects never merge
        edges.sort(key=lambda e: -e[0])
        matched_tracks: set[int] = set()
        matched_dets: set[int] = set()

        for score, t_idx, d_idx, link_uncertain, note in edges:
            if t_idx in matched_tracks or d_idx in matched_dets:
                continue
            matched_tracks.add(t_idx)
            matched_dets.add(d_idx)

            tr = tracks[t_idx]
            info = det_infos[d_idx]
            d = info["det"]
            dt = max(frame_ts - tr["last_timestamp"], 0.05)

            inst_vx = (info["cx"] - tr["last_cx"]) / dt
            inst_vy = (info["cy"] - tr["last_cy"]) / dt
            # Smoothed velocity estimate
            tr["vx"] = 0.55 * inst_vx + 0.45 * tr["vx"]
            tr["vy"] = 0.55 * inst_vy + 0.45 * tr["vy"]

            tr["last_cx"] = info["cx"]
            tr["last_cy"] = info["cy"]
            tr["last_bw"] = info["bw"]
            tr["last_bh"] = info["bh"]
            tr["last_area"] = info["area"]
            tr["last_bbox"] = d["bbox"]
            tr["last_mask"] = info["mask"]
            tr["last_timestamp"] = frame_ts
            tr["last_frame_index"] = f_idx
            tr["missed_steps"] = 0
            tr["items"].append(info)
            if link_uncertain:
                tr["uncertain"] = True
                tr["uncertainty_reasons"].append(note)

        # Increment missed_steps for unmatched active tracks
        for t_idx, tr in enumerate(tracks):
            if t_idx not in matched_tracks and tr["last_frame_index"] < f_idx:
                tr["missed_steps"] = tr.get("missed_steps", 0) + 1

        # Start new tracks for unmatched detections in this frame
        for d_idx, info in enumerate(det_infos):
            if d_idx in matched_dets:
                continue
            d = info["det"]
            tracks.append(
                {
                    "damage_type": d["damage_type"],
                    "first_frame_index": f_idx,
                    "last_frame_index": f_idx,
                    "first_timestamp": frame_ts,
                    "last_timestamp": frame_ts,
                    "last_cx": info["cx"],
                    "last_cy": info["cy"],
                    "last_bw": info["bw"],
                    "last_bh": info["bh"],
                    "last_area": info["area"],
                    "last_bbox": d["bbox"],
                    "last_mask": info["mask"],
                    "vx": 0.0,
                    "vy": 0.0,
                    "missed_steps": 0,
                    "items": [info],
                    "uncertain": False,
                    "uncertainty_reasons": [],
                }
            )

    # Summarize each track into candidate record dictionaries
    results: list[dict] = []
    for idx, tr in enumerate(tracks, start=1):
        items = tr["items"]
        confs = [float(x["det"]["confidence"]) for x in items]
        best_item = max(
            items,
            key=lambda x: (
                float(x["det"]["confidence"])
                * (1.0 - 0.12 * min(abs(x["cx"] / w - 0.5), 0.5))
            ),
        )
        best_det = best_item["det"]
        highest_sev = max(
            (x["det"].get("predicted_severity") or "Moderate" for x in items),
            key=lambda s: SEVERITY_RANK.get(s, 2),
        )
        if tr["uncertain"]:
            t_conf = "Uncertain"
            unique_reasons = list(dict.fromkeys(tr["uncertainty_reasons"]))
            t_notes = "; ".join(unique_reasons[:3])
        else:
            t_conf = "High"
            t_notes = (
                f"Tracked consistently across {len(items)} sampled frame(s)."
                if len(items) > 1
                else "Observed in a single sampled frame; verify surroundings before confirming."
            )

        results.append(
            {
                "candidate_code": f"CAND-{idx:02d}",
                "damage_type": tr["damage_type"],
                "predicted_severity": highest_sev,
                "max_confidence": round(max(confs), 4),
                "avg_confidence": round(sum(confs) / len(confs), 4),
                "detection_count": len(items),
                "first_frame_index": tr["first_frame_index"],
                "last_frame_index": tr["last_frame_index"],
                "first_timestamp_seconds": round(tr["first_timestamp"], 2),
                "last_timestamp_seconds": round(tr["last_timestamp"], 2),
                "representative": best_det,
                "tracking_confidence": t_conf,
                "tracking_notes": t_notes,
                "member_detection_ids": [x["det"]["id"] for x in items if x["det"].get("id")],
            }
        )
    return results


def _build_annotated_preview(
    video_path: Path,
    frame_rows: list[VideoFrame],
    candidates_by_frame: dict[int, list[dict]],
    output_dir: Path,
    video_code: str,
) -> str | None:
    """Render a compact annotated video preview with segmentation masks and candidate labels."""
    frames_with_files = [fr for fr in frame_rows if fr.frame_path]
    if not frames_with_files:
        return None

    first_frame_path = resolve_safe_nested_path(
        Path(current_app.config["VIDEO_FRAMES_UPLOAD_DIR"]), frames_with_files[0].frame_path
    )
    if not first_frame_path:
        return None
    sample_img = cv2.imread(str(first_frame_path))
    if sample_img is None:
        return None

    src_h, src_w = sample_img.shape[:2]
    max_w = 800
    if src_w > max_w:
        scale = max_w / float(src_w)
        out_w, out_h = max_w, int(round(src_h * scale))
    else:
        out_w, out_h = src_w, src_h
    out_w -= out_w % 2
    out_h -= out_h % 2
    if out_w < 64 or out_h < 64:
        return None

    output_dir.mkdir(parents=True, exist_ok=True)
    webm_name = f"ann_{video_code}.webm"
    webm_path = (output_dir / webm_name).resolve()

    writer = cv2.VideoWriter(str(webm_path), cv2.VideoWriter_fourcc(*"VP80"), 2.0, (out_w, out_h))
    out_name = webm_name
    out_path = webm_path
    if not writer.isOpened():
        writer.release()
        mp4_name = f"ann_{video_code}.mp4"
        mp4_path = (output_dir / mp4_name).resolve()
        writer = cv2.VideoWriter(str(mp4_path), cv2.VideoWriter_fourcc(*"mp4v"), 2.0, (out_w, out_h))
        out_name = mp4_name
        out_path = mp4_path

    if not writer.isOpened():
        writer.release()
        return None

    frames_root = Path(current_app.config["VIDEO_FRAMES_UPLOAD_DIR"])
    written = 0
    try:
        for fr in frames_with_files:
            rel_for_preview = fr.annotated_frame_path or fr.frame_path
            fp = resolve_safe_nested_path(frames_root, rel_for_preview)
            if not fp:
                continue
            img = cv2.imread(str(fp))
            if img is None:
                continue
            if (img.shape[1], img.shape[0]) != (out_w, out_h):
                img = cv2.resize(img, (out_w, out_h), interpolation=cv2.INTER_AREA)

            # Stamp timestamp + candidate ID badges
            cands = candidates_by_frame.get(fr.id, [])
            badge = f"{video_code} | t={fr.timestamp_seconds:.1f}s"
            if cands:
                badge += " | " + ", ".join(c["candidate_code"] for c in cands[:4])
            cv2.rectangle(img, (8, 8), (min(out_w - 8, 8 + len(badge) * 8 + 16), 32), (18, 18, 22), -1)
            cv2.putText(img, badge, (16, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (250, 250, 250), 1, cv2.LINE_AA)
            writer.write(img)
            written += 1
    finally:
        writer.release()

    if written == 0 or not out_path.is_file() or out_path.stat().st_size == 0:
        out_path.unlink(missing_ok=True)
        return None
    return out_name


def _cleanup_empty_sampled_frames(video_id: int, frames_root: Path) -> int:
    """Remove temporary frame image files that have 0 detections to save disk space."""
    removed = 0
    empty_frames = VideoFrame.query.filter_by(video_inspection_id=video_id, detection_count=0).all()
    for fr in empty_frames:
        for attr in ("frame_path", "annotated_frame_path"):
            rel = getattr(fr, attr)
            if rel:
                p = resolve_safe_nested_path(frames_root, rel)
                if p:
                    p.unlink(missing_ok=True)
                    removed += 1
                setattr(fr, attr, None)
    return removed


def process_video_job(
    video_id: int,
    max_frames_per_run: int | None = None,
) -> dict:
    """Execute or resume frame extraction, YOLO segmentation, tracking, and preview build."""
    video = db.session.get(VideoInspection, video_id)
    if not video:
        return {"status": "missing"}

    videos_dir = Path(current_app.config["VIDEOS_UPLOAD_DIR"])
    frames_root = Path(current_app.config["VIDEO_FRAMES_UPLOAD_DIR"])
    video_path = resolve_safe_upload_path(videos_dir, video.video_path)
    if not video_path:
        video.status = "Failed"
        video.error_message = "Stored video file could not be resolved safely."
        db.session.commit()
        return {"status": "Failed", "error": video.error_message}

    video.status = "Processing"
    if not video.started_at:
        video.started_at = datetime.now(timezone.utc)
    video.error_message = None
    db.session.commit()

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        video.status = "Failed"
        video.error_message = "Failed to open video stream during processing."
        db.session.commit()
        return {"status": "Failed", "error": video.error_message}

    try:
        fps = float(video.fps or cap.get(cv2.CAP_PROP_FPS) or 30.0)
        if fps <= 0 or fps > 240:
            fps = 30.0
        sample_interval = max(float(video.sample_interval_seconds or 1.0), 0.25)
        frame_step = max(1, int(round(fps * sample_interval)))
        sim_threshold = float(current_app.config.get("VIDEO_FRAME_SIMILARITY_THRESHOLD", 0.985))

        embedded_meta = None
        if video.embedded_gps_json:
            try:
                embedded_meta = json.loads(video.embedded_gps_json)
            except ValueError:
                embedded_meta = None

        gpx_points = None
        if video.gpx_points_json:
            try:
                gpx_points = json.loads(video.gpx_points_json)
            except ValueError:
                gpx_points = None

        manual_location = None
        if video.manual_latitude is not None and video.manual_longitude is not None:
            manual_location = {
                "latitude": video.manual_latitude,
                "longitude": video.manual_longitude,
                "gps_accuracy_meters": video.manual_gps_accuracy_meters,
            }

        frame_subdir = frames_root / video.video_code
        frame_subdir.mkdir(parents=True, exist_ok=True)

        # Initialize duplicate baseline from previous processed frame if resuming
        prev_gray = None
        prev_hist = None
        resume_after = int(video.last_processed_frame_idx if video.last_processed_frame_idx is not None else -1)
        if resume_after >= 0:
            last_saved = (
                VideoFrame.query.filter_by(video_inspection_id=video.id)
                .filter(VideoFrame.frame_path.isnot(None))
                .order_by(VideoFrame.frame_index.desc())
                .first()
            )
            if last_saved and last_saved.frame_path:
                lp = resolve_safe_nested_path(frames_root, last_saved.frame_path)
                if lp:
                    prev_img = cv2.imread(str(lp))
                    if prev_img is not None:
                        prev_gray, prev_hist = _compute_frame_signature(prev_img)

        total_est = max(int(video.total_frames or 1), 1)
        batch_counter = 0
        run_processed = 0
        frame_idx = 0
        interrupted_early = False

        while True:
            # Skip un-sampled frames quickly with cap.grab() (avoids full JPEG/BGR decode)
            if frame_idx % frame_step != 0 or frame_idx <= resume_after:
                grabbed = cap.grab()
                if not grabbed:
                    break
                frame_idx += 1
                continue

            ok, frame_bgr = cap.read()
            if not ok or frame_bgr is None or frame_bgr.size == 0:
                break

            ts_sec = round(frame_idx / fps, 2)
            curr_gray, curr_hist = _compute_frame_signature(frame_bgr)
            is_dup = _is_near_duplicate_frame(prev_gray, prev_hist, curr_gray, curr_hist, sim_threshold)

            gps_info = resolve_gps_for_timestamp(
                offset_seconds=ts_sec,
                recording_start_time=video.recording_start_time,
                gpx_points=gpx_points,
                embedded_meta=embedded_meta,
                manual_location=manual_location,
            )
            gps_dt = parse_iso_datetime(gps_info.get("gps_timestamp"))

            if is_dup:
                vf = VideoFrame(
                    video_inspection_id=video.id,
                    frame_index=frame_idx,
                    timestamp_seconds=ts_sec,
                    frame_path=None,
                    annotated_frame_path=None,
                    detection_count=0,
                    is_duplicate_skipped=True,
                    latitude=gps_info["latitude"],
                    longitude=gps_info["longitude"],
                    gps_accuracy_meters=gps_info["gps_accuracy_meters"],
                    location_source=gps_info["location_source"],
                    gps_timestamp=gps_dt,
                )
                db.session.add(vf)
                video.frames_extracted = (video.frames_extracted or 0) + 1
                video.frames_skipped_duplicate = (video.frames_skipped_duplicate or 0) + 1
            else:
                prev_gray, prev_hist = curr_gray, curr_hist
                orig_name = f"frame_{frame_idx:06d}.jpg"
                ann_name = f"ann_frame_{frame_idx:06d}.jpg"
                orig_rel = f"{video.video_code}/{orig_name}"
                ann_rel = f"{video.video_code}/{ann_name}"
                orig_abs = (frame_subdir / orig_name).resolve()
                ann_abs = (frame_subdir / ann_name).resolve()
                cv2.imwrite(str(orig_abs), frame_bgr)

                det_res = detector_service.detect(
                    image_path=orig_abs,
                    annotated_output_path=ann_abs,
                    model_name=video.model_version,
                    conf_threshold=video.confidence_threshold,
                    road_context=video.manual_road_name,
                )
                dets = det_res.get("detections") or []
                ann_created = bool(det_res.get("annotated_image_created")) and ann_abs.is_file()
                if not ann_created:
                    ann_rel = None

                vf = VideoFrame(
                    video_inspection_id=video.id,
                    frame_index=frame_idx,
                    timestamp_seconds=ts_sec,
                    frame_path=orig_rel,
                    annotated_frame_path=ann_rel,
                    detection_count=len(dets),
                    is_duplicate_skipped=False,
                    latitude=gps_info["latitude"],
                    longitude=gps_info["longitude"],
                    gps_accuracy_meters=gps_info["gps_accuracy_meters"],
                    location_source=gps_info["location_source"],
                    gps_timestamp=gps_dt,
                )
                db.session.add(vf)
                db.session.flush()

                for d in dets:
                    single_sev = estimate_severity([d], video.width or 640, video.height or 480, video.manual_road_name)
                    db.session.add(
                        VideoDetection(
                            video_inspection_id=video.id,
                            video_frame_id=vf.id,
                            frame_index=frame_idx,
                            timestamp_seconds=ts_sec,
                            damage_type=d["class_name"],
                            confidence=float(d["confidence"]),
                            bbox_json=json.dumps(d["bbox"]),
                            polygon_json=json.dumps(d.get("polygon") or []),
                            mask_area_ratio=d.get("mask_area_ratio") or d.get("area_ratio"),
                            predicted_severity=single_sev["predicted_severity"],
                        )
                    )

                video.frames_extracted = (video.frames_extracted or 0) + 1
                video.frames_processed = (video.frames_processed or 0) + 1

            video.last_processed_frame_idx = frame_idx
            video.progress_percent = round(min(92.0, ((frame_idx + 1) / total_est) * 92.0), 1)
            batch_counter += 1
            run_processed += 1

            if batch_counter >= 5:
                db.session.commit()
                batch_counter = 0

            if max_frames_per_run is not None and run_processed >= max_frames_per_run:
                interrupted_early = True
                break

            frame_idx += 1

        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        video = db.session.get(VideoInspection, video_id)
        if video:
            video.status = "Failed"
            video.error_message = f"Video processing error: {exc}"
            db.session.commit()
            try:
                from app.services.notification_service import notify_workflow_failure

                notify_workflow_failure(
                    title=f"Video processing failed: {video.video_code}",
                    message=video.error_message,
                    link_path="/detection",
                    dedup_key=f"video_fail:{video.id}:{video.retry_count}",
                )
                db.session.commit()
            except Exception:
                db.session.rollback()
        return {"status": "Failed", "error": str(exc)}
    finally:
        cap.release()

    if interrupted_early:
        video = db.session.get(VideoInspection, video_id)
        if video:
            video.status = "Failed"
            video.error_message = "Processing paused/interrupted cleanly before completion; ready to resume."
            db.session.commit()
        return {"status": "Failed", "interrupted": True, "last_processed_frame_idx": video.last_processed_frame_idx}

    # Temporal tracking across ALL detections belonging to this video inspection
    video = db.session.get(VideoInspection, video_id)
    all_frames = {
        fr.id: fr
        for fr in VideoFrame.query.filter_by(video_inspection_id=video.id).order_by(VideoFrame.frame_index.asc()).all()
    }
    raw_det_rows = (
        VideoDetection.query.filter_by(video_inspection_id=video.id)
        .order_by(VideoDetection.frame_index.asc(), VideoDetection.id.asc())
        .all()
    )

    # Clear unconfirmed candidates if rebuilding on retry/resume
    existing_confirmed = VideoDamageCandidate.query.filter_by(
        video_inspection_id=video.id, status="Confirmed"
    ).all()
    confirmed_det_ids = set()
    if not existing_confirmed:
        VideoDetection.query.filter_by(video_inspection_id=video.id).update({"candidate_id": None})
        VideoDamageCandidate.query.filter_by(video_inspection_id=video.id).delete()
    else:
        for vd in raw_det_rows:
            if vd.candidate_id:
                confirmed_det_ids.add(vd.candidate_id)
        VideoDamageCandidate.query.filter(
            VideoDamageCandidate.video_inspection_id == video.id,
            VideoDamageCandidate.status != "Confirmed",
        ).delete()

    det_dicts = []
    for vd in raw_det_rows:
        if vd.candidate_id and vd.candidate_id in confirmed_det_ids:
            continue
        det_dicts.append(
            {
                "id": vd.id,
                "video_frame_id": vd.video_frame_id,
                "frame_index": vd.frame_index,
                "timestamp_seconds": vd.timestamp_seconds,
                "damage_type": vd.damage_type,
                "confidence": vd.confidence,
                "bbox": json.loads(vd.bbox_json or "[]"),
                "polygon": json.loads(vd.polygon_json or "[]"),
                "mask_area_ratio": vd.mask_area_ratio,
                "predicted_severity": vd.predicted_severity,
            }
        )

    tracked_groups = track_detections_across_frames(
        det_dicts,
        frame_width=video.width,
        frame_height=video.height,
        sample_interval_seconds=video.sample_interval_seconds,
    )

    offset_idx = len(existing_confirmed)
    candidates_by_frame: dict[int, list[dict]] = {}
    det_row_map = {vd.id: vd for vd in raw_det_rows}

    for i, grp in enumerate(tracked_groups, start=1):
        rep_det = grp["representative"]
        rep_frame = all_frames.get(rep_det["video_frame_id"])
        rep_payload = {
            "class_name": rep_det["damage_type"],
            "confidence": rep_det["confidence"],
            "bbox": rep_det["bbox"],
            "polygon": rep_det.get("polygon") or [],
            "mask_area_ratio": rep_det.get("mask_area_ratio"),
            "area_ratio": rep_det.get("mask_area_ratio") or 0.0,
            "has_mask": bool(rep_det.get("polygon")),
        }

        cand = VideoDamageCandidate(
            video_inspection_id=video.id,
            candidate_code=f"CAND-{offset_idx + i:02d}",
            damage_type=grp["damage_type"],
            predicted_severity=grp["predicted_severity"],
            max_confidence=grp["max_confidence"],
            avg_confidence=grp["avg_confidence"],
            detection_count=grp["detection_count"],
            first_frame_index=grp["first_frame_index"],
            last_frame_index=grp["last_frame_index"],
            first_timestamp_seconds=grp["first_timestamp_seconds"],
            last_timestamp_seconds=grp["last_timestamp_seconds"],
            representative_frame_id=rep_frame.id if rep_frame else None,
            representative_frame_path=rep_frame.frame_path if rep_frame else None,
            representative_annotated_frame_path=rep_frame.annotated_frame_path if rep_frame else None,
            representative_bbox_json=json.dumps(rep_det["bbox"]),
            representative_polygon_json=json.dumps(rep_det.get("polygon") or []),
            representative_detection_json=json.dumps(rep_payload),
            tracking_confidence=grp["tracking_confidence"],
            tracking_notes=grp["tracking_notes"],
            latitude=rep_frame.latitude if rep_frame else None,
            longitude=rep_frame.longitude if rep_frame else None,
            gps_accuracy_meters=rep_frame.gps_accuracy_meters if rep_frame else None,
            location_source=(rep_frame.location_source if rep_frame and rep_frame.location_source else "unavailable"),
            gps_timestamp=rep_frame.gps_timestamp if rep_frame else None,
            status="Pending Review",
        )
        db.session.add(cand)
        db.session.flush()

        for det_id in grp["member_detection_ids"]:
            vd = det_row_map.get(det_id)
            if vd:
                vd.candidate_id = cand.id
                candidates_by_frame.setdefault(vd.video_frame_id, []).append(
                    {"candidate_code": cand.candidate_code}
                )

    db.session.commit()

    # Build annotated video preview from processed frames BEFORE pruning zero-detection temp JPEGs
    ordered_frames = list(all_frames.values())
    ann_vid_name = _build_annotated_preview(
        video_path=video_path,
        frame_rows=ordered_frames,
        candidates_by_frame=candidates_by_frame,
        output_dir=videos_dir,
        video_code=video.video_code,
    )
    if ann_vid_name:
        video.annotated_video_path = ann_vid_name

    # Clean up temporary extracted frames that have 0 detections to preserve storage
    cleaned_files = _cleanup_empty_sampled_frames(video.id, frames_root)

    model_status = detector_service.get_status(video.model_version)
    existing_stats = {}
    if video.processing_stats_json:
        try:
            existing_stats = json.loads(video.processing_stats_json)
        except ValueError:
            existing_stats = {}

    existing_stats.update(
        {
            "total_detections": len(raw_det_rows),
            "unique_candidates": len(tracked_groups) + len(existing_confirmed),
            "model_status": model_status.get("status"),
            "model_task": model_status.get("task"),
            "cleaned_empty_frame_files": cleaned_files,
        }
    )
    video.processing_stats_json = json.dumps(existing_stats)
    video.status = "Completed"
    video.progress_percent = 100.0
    video.completed_at = datetime.now(timezone.utc)
    db.session.commit()

    if video.auto_inspection_enabled:
        run_automatic_inspection(video.id)

    return {"status": "Completed", "video_id": video.id, "candidates": len(tracked_groups)}


SUPPORTED_AUTO_CATEGORIES = {
    "pothole",
    "longitudinal crack",
    "transverse crack",
    "alligator cracking",
    "crack",
    "surface deterioration",
    "rutting",
    "edge crack",
    "edge cracking",
    "road damage",
}


def _measure_frame_image_quality(frame_path_rel: str | None, frames_root: Path) -> dict:
    """Measure real Laplacian sharpness & exposure luma on candidate's representative frame."""
    if not frame_path_rel:
        return {"available": False, "sharpness": None, "mean_luma": None}
    abs_path = resolve_safe_nested_path(frames_root, frame_path_rel)
    if not abs_path or not abs_path.is_file():
        return {"available": False, "sharpness": None, "mean_luma": None}
    img = cv2.imread(str(abs_path), cv2.IMREAD_GRAYSCALE)
    if img is None or img.size == 0:
        return {"available": False, "sharpness": None, "mean_luma": None}
    sharpness = float(cv2.Laplacian(img, cv2.CV_64F).var())
    mean_luma = float(np.mean(img))
    return {
        "available": True,
        "sharpness": round(sharpness, 2),
        "mean_luma": round(mean_luma, 2),
    }


def _compute_candidate_duplicate_risk(
    cand: VideoDamageCandidate,
    peers: list[VideoDamageCandidate],
    frame_w: int,
    frame_h: int,
) -> tuple[float, str | None]:
    """Estimate probability that this candidate duplicates another candidate in the same video."""
    bbox_a = json.loads(cand.representative_bbox_json or "[]")
    if len(bbox_a) != 4:
        return 0.0, None
    cx_a = (bbox_a[0] + bbox_a[2]) * 0.5 / max(frame_w, 1)
    cy_a = (bbox_a[1] + bbox_a[3]) * 0.5 / max(frame_h, 1)

    max_risk = 0.0
    dup_code = None
    for other in peers:
        if other.id == cand.id:
            continue
        if other.status in ("Dismissed", "Rejected"):
            continue
        if (other.damage_type or "").lower() != (cand.damage_type or "").lower():
            continue

        # Check overlapping or closely adjacent temporal window
        frames_overlap = not (
            cand.last_frame_index < other.first_frame_index
            or other.last_frame_index < cand.first_frame_index
        )
        time_gap = max(
            0.0,
            max(cand.first_timestamp_seconds, other.first_timestamp_seconds)
            - min(cand.last_timestamp_seconds, other.last_timestamp_seconds),
        )
        if not frames_overlap and time_gap > 2.5:
            continue

        bbox_b = json.loads(other.representative_bbox_json or "[]")
        if len(bbox_b) != 4:
            continue
        iou = _bbox_iou(bbox_a, bbox_b)
        cx_b = (bbox_b[0] + bbox_b[2]) * 0.5 / max(frame_w, 1)
        cy_b = (bbox_b[1] + bbox_b[3]) * 0.5 / max(frame_h, 1)
        dist = math.hypot(cx_a - cx_b, cy_a - cy_b)

        gps_close = False
        if (
            cand.latitude is not None
            and cand.longitude is not None
            and other.latitude is not None
            and other.longitude is not None
        ):
            if haversine_meters(cand.latitude, cand.longitude, other.latitude, other.longitude) <= 4.0:
                gps_close = True

        # Prioritizing confirmed/accepted peers avoids rejecting the primary instance
        priority_bonus = 0.1 if other.status in ("Confirmed", "Automatically Accepted") or other.id < cand.id else 0.0
        if iou >= 0.45:
            risk = min(1.0, 0.55 + 0.4 * iou + priority_bonus)
        elif dist <= 0.08 and frames_overlap:
            risk = min(1.0, 0.55 + priority_bonus)
        elif dist <= 0.12 and gps_close and time_gap <= 1.5:
            risk = min(1.0, 0.6 + priority_bonus)
        else:
            risk = min(0.45, iou * 0.6)

        if risk > max_risk:
            max_risk = risk
            dup_code = other.candidate_code

    return round(max_risk, 3), dup_code


def evaluate_candidate_auto_inspection(
    cand: VideoDamageCandidate,
    peers: list[VideoDamageCandidate],
    video: VideoInspection,
    settings: dict[str, float],
    frames_root: Path,
) -> dict:
    """Evaluate a single VideoDamageCandidate with multi-factor transparent rules.

    Never uses confidence alone to auto-accept, never fabricates GPS/severity,
    never discards uncertain tracking silently, and preserves complete reasoning.
    """
    accept_conf = float(settings.get("auto_inspect_accept_conf", 0.72))
    min_frames = max(1, int(settings.get("auto_inspect_min_frames", 2)))
    reject_conf = float(settings.get("auto_inspect_reject_conf", 0.30))
    min_mask_ratio = float(settings.get("auto_inspect_min_mask_ratio", 0.003))
    min_sharpness = float(settings.get("auto_inspect_min_sharpness", 25.0))
    min_poly_pts = max(3, int(settings.get("auto_inspect_min_polygon_pts", 4)))

    rep_det = {}
    if cand.representative_detection_json:
        try:
            rep_det = json.loads(cand.representative_detection_json) or {}
        except ValueError:
            rep_det = {}
    bbox = json.loads(cand.representative_bbox_json or "[]")
    poly = json.loads(cand.representative_polygon_json or "[]")

    frame_w = max(int(video.width or 640), 1)
    frame_h = max(int(video.height or 480), 1)
    frame_area = float(frame_w * frame_h)

    has_mask = bool(rep_det.get("has_mask") or (isinstance(poly, list) and len(poly) >= 3))
    poly_pts = len(poly) if isinstance(poly, list) else 0
    mask_ratio = rep_det.get("mask_area_ratio") or rep_det.get("area_ratio")
    aspect_ratio = 1.0
    if len(bbox) == 4:
        bw = max(float(bbox[2]) - float(bbox[0]), 1.0)
        bh = max(float(bbox[3]) - float(bbox[1]), 1.0)
        aspect_ratio = max(bw / bh, bh / bw)
        if mask_ratio is None:
            mask_ratio = (bw * bh) / frame_area
    mask_ratio = float(mask_ratio or 0.0)

    img_q = _measure_frame_image_quality(cand.representative_frame_path, frames_root)
    dup_prob, dup_code = _compute_candidate_duplicate_risk(cand, peers, frame_w, frame_h)
    cat_valid = (cand.damage_type or "").strip().lower() in SUPPORTED_AUTO_CATEGORIES
    location_available = (
        cand.latitude is not None
        and cand.longitude is not None
        and (cand.location_source or "unavailable") != "unavailable"
    )

    reject_reasons: list[str] = []
    review_reasons: list[str] = []
    pass_notes: list[str] = []

    # 1. Invalid / false-positive rejection rules
    if cand.max_confidence < reject_conf:
        reject_reasons.append(
            f"Max confidence ({cand.max_confidence:.0%}) is below minimum threshold ({reject_conf:.0%})."
        )
    if mask_ratio < (min_mask_ratio * 0.4) and cand.detection_count < min_frames:
        reject_reasons.append(
            f"Region area ({mask_ratio:.4f}) across {cand.detection_count} frame is consistent with a tiny noise artifact."
        )
    if img_q["available"]:
        luma = float(img_q["mean_luma"])
        sharp = float(img_q["sharpness"])
        if luma < 18.0 or luma > 245.0:
            reject_reasons.append(f"Extreme frame exposure (mean luma {luma:.0f}/255) prevents reliable defect evidence.")
        elif sharp < 10.0 and cand.detection_count == 1:
            reject_reasons.append(f"Severe single-frame motion blur (sharpness {sharp:.1f}) without multi-frame corroboration.")

    # 2. Manual review / uncertainty triggers (only evaluated if not already rejected)
    if cand.tracking_confidence == "Uncertain":
        review_reasons.append("Cross-frame tracking is marked Uncertain.")
    if cand.detection_count < min_frames:
        review_reasons.append(
            f"Detected in only {cand.detection_count} frame(s); at least {min_frames} consistent frames required for auto-acceptance."
        )
    if cand.max_confidence < accept_conf or cand.avg_confidence < max(0.35, accept_conf - 0.14):
        review_reasons.append(
            f"Confidence (max {cand.max_confidence:.0%}, avg {cand.avg_confidence:.0%}) requires manual verification below {accept_conf:.0%}."
        )
    if not has_mask or poly_pts < min_poly_pts or mask_ratio < min_mask_ratio:
        review_reasons.append(
            f"Segmentation geometry insufficient (mask={has_mask}, pts={poly_pts}, area={mask_ratio:.4f})."
        )
    if not cat_valid:
        review_reasons.append(f"Unrecognized defect category '{cand.damage_type}'.")
    if img_q["available"]:
        luma = float(img_q["mean_luma"])
        sharp = float(img_q["sharpness"])
        if sharp < min_sharpness:
            review_reasons.append(f"Low frame sharpness ({sharp:.1f} < {min_sharpness:.0f}).")
        if luma < 35.0 or luma > 225.0:
            review_reasons.append(f"Challenging frame lighting (luma {luma:.0f}/255).")
    if dup_prob >= 0.55 and dup_code:
        review_reasons.append(
            f"High duplicate overlap probability ({dup_prob:.0%}) with {dup_code}."
        )
    if (cand.damage_type or "").strip().lower() == "pothole" and aspect_ratio > 12.0:
        review_reasons.append(f"Elongated pothole box aspect ratio ({aspect_ratio:.1f}:1) needs inspection.")

    if reject_reasons:
        decision = "Rejected"
        reason = " ".join(reject_reasons)
    elif review_reasons:
        decision = "Needs Manual Review"
        reason = " ".join(review_reasons)
    else:
        decision = "Automatically Accepted"
        pass_notes.append(
            f"Consistent {cand.damage_type} across {cand.detection_count} frames "
            f"(max {cand.max_confidence:.0%}, avg {cand.avg_confidence:.0%}) with valid {poly_pts}-pt segmentation mask."
        )
        if location_available:
            pass_notes.append(f"GPS attached ({cand.location_source}).")
        else:
            pass_notes.append("No GPS attached; inspector coordinates needed if creating map Damage ID.")
        reason = " ".join(pass_notes)

    quality_payload = {
        "max_confidence": round(float(cand.max_confidence), 4),
        "avg_confidence": round(float(cand.avg_confidence), 4),
        "detection_count": int(cand.detection_count),
        "tracking_confidence": cand.tracking_confidence,
        "has_mask": has_mask,
        "polygon_points": poly_pts,
        "mask_area_ratio": round(mask_ratio, 5),
        "aspect_ratio": round(aspect_ratio, 2),
        "image_quality": img_q,
        "duplicate_probability": dup_prob,
        "duplicate_with_code": dup_code,
        "category_valid": cat_valid,
        "location_available": location_available,
        "location_source": cand.location_source,
    }
    return {
        "auto_decision": decision,
        "reason": reason,
        "quality": quality_payload,
    }


def run_automatic_inspection(video_id: int) -> dict | None:
    """Run rule-based Automatic Inspection across a completed video's candidates.

    Preserves inspector manual decisions (`decision_source == 'Inspector'`) and computes
    a concise summary stored on VideoInspection.auto_inspection_summary_json.
    """
    video = db.session.get(VideoInspection, video_id)
    if not video:
        return None

    settings = get_settings_dict()
    frames_root = Path(current_app.config["VIDEO_FRAMES_UPLOAD_DIR"])
    candidates = (
        VideoDamageCandidate.query.filter_by(video_inspection_id=video.id)
        .order_by(VideoDamageCandidate.first_timestamp_seconds.asc(), VideoDamageCandidate.id.asc())
        .all()
    )

    for cand in candidates:
        ev = evaluate_candidate_auto_inspection(cand, candidates, video, settings, frames_root)
        cand.auto_decision = ev["auto_decision"]
        cand.auto_decision_reason = ev["reason"]
        cand.auto_quality_json = json.dumps(ev["quality"])

        # Never overwrite an existing manual Inspector decision during automatic inspection
        if cand.decision_source != "Inspector" and cand.status not in ("Confirmed", "Dismissed", "Rejected"):
            cand.status = ev["auto_decision"]
            cand.decision_source = "AI"

    # Recompute concise summary reflecting current candidate breakdown
    auto_accepted = sum(1 for c in candidates if c.auto_decision == "Automatically Accepted")
    needs_review = sum(1 for c in candidates if c.auto_decision == "Needs Manual Review")
    auto_rejected = sum(1 for c in candidates if c.auto_decision == "Rejected")

    summary = {
        "total_candidates": len(candidates),
        "automatically_accepted": auto_accepted,
        "needs_manual_review": needs_review,
        "automatically_rejected": auto_rejected,
        "pending_attention": sum(
            1 for c in candidates if c.status in ("Pending Review", "Needs Manual Review")
        ),
        "duration_seconds": round(float(video.duration_seconds or 0.0), 2),
        "processing_status": video.status,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }
    video.auto_inspection_enabled = True
    video.auto_inspection_summary_json = json.dumps(summary)
    db.session.commit()
    return summary


def submit_video_job(app, video_id: int) -> None:
    """Enqueue background video processing without blocking HTTP request thread."""
    def _runner():
        with app.app_context():
            try:
                process_video_job(video_id)
            except Exception:
                app.logger.exception("Background video job %s crashed", video_id)
            finally:
                db.session.remove()

    _EXECUTOR.submit(_runner)


def confirm_candidate_to_damage(
    candidate: VideoDamageCandidate,
    user_id: int,
    latitude: float,
    longitude: float,
    gps_accuracy_meters: float | None = None,
    location_source: str | None = None,
    road_name: str | None = None,
    ward_or_zone: str | None = None,
    address: dict | None = None,
    damage_type: str | None = None,
    reviewed_severity: str | None = None,
    notes: str | None = None,
    merge_damage_id: int | None = None,
) -> tuple[Damage, Observation, bool]:
    """Promote an inspector-confirmed video candidate into a permanent Damage + Observation."""
    if candidate.status == "Confirmed" and candidate.linked_damage_id:
        existing_dmg = db.session.get(Damage, candidate.linked_damage_id)
        existing_obs = Observation.query.filter_by(video_candidate_id=candidate.id).first()
        if existing_dmg and existing_obs:
            return existing_dmg, existing_obs, False

    effective_type = (damage_type or "").strip() or candidate.damage_type

    frames_root = Path(current_app.config["VIDEO_FRAMES_UPLOAD_DIR"])
    obs_dir = Path(current_app.config["OBSERVATIONS_UPLOAD_DIR"])
    obs_dir.mkdir(parents=True, exist_ok=True)

    obs_img_name = None
    ann_obs_img_name = None
    if candidate.representative_frame_path:
        src = resolve_safe_nested_path(frames_root, candidate.representative_frame_path)
        if src:
            obs_img_name = f"vid_obs_{candidate.video_inspection_id}_{candidate.id}.jpg"
            shutil.copy2(src, obs_dir / obs_img_name)
    if candidate.representative_annotated_frame_path:
        src_ann = resolve_safe_nested_path(frames_root, candidate.representative_annotated_frame_path)
        if src_ann:
            ann_obs_img_name = f"ann_vid_obs_{candidate.video_inspection_id}_{candidate.id}.jpg"
            shutil.copy2(src_ann, obs_dir / ann_obs_img_name)

    video = candidate.video_inspection
    now = datetime.now(timezone.utc)
    final_sev = reviewed_severity or candidate.predicted_severity
    addr_json = json.dumps(address) if address else None
    recurrence_triggered = False

    if merge_damage_id is not None:
        dmg = db.session.get(Damage, int(merge_damage_id))
        if not dmg:
            raise ValueError("Target damage record not found for merge.")
        dmg.last_observed_at = now
        if road_name and not dmg.road_name:
            dmg.road_name = road_name
        if ward_or_zone and not dmg.ward_or_zone:
            dmg.ward_or_zone = ward_or_zone
        if addr_json and not dmg.address_json:
            dmg.address_json = addr_json
        if dmg.status in ("Repaired", "Monitoring"):
            dmg.recurrence_count = (dmg.recurrence_count or 0) + 1
            dmg.status = "Recurring"
            recurrence_triggered = True
            db.session.add(
                DamageHistory(
                    damage_id=dmg.id,
                    event_type="RECURRING_DETECTED",
                    description=(
                        f"Confirmed video candidate {candidate.candidate_code} ({video.video_code}) "
                        f"matched {dmg.damage_code}; recurrence count is now {dmg.recurrence_count}."
                    ),
                    actor_id=user_id,
                    timestamp=now,
                )
            )
        else:
            db.session.add(
                DamageHistory(
                    damage_id=dmg.id,
                    event_type="OBSERVATION_ADDED",
                    description=f"Confirmed video candidate {candidate.candidate_code} ({video.video_code}) linked to {dmg.damage_code}.",
                    actor_id=user_id,
                    timestamp=now,
                )
            )
    else:
        dmg = Damage(
            damage_code=generate_next_damage_code(),
            damage_type=effective_type,
            road_name=road_name or video.manual_road_name,
            ward_or_zone=ward_or_zone or video.manual_ward_or_zone,
            latitude=latitude,
            longitude=longitude,
            gps_accuracy_meters=gps_accuracy_meters,
            address_json=addr_json or video.manual_address_json,
            initial_severity=candidate.predicted_severity,
            reviewed_severity=final_sev if final_sev != candidate.predicted_severity else None,
            severity_reviewer_id=user_id if final_sev != candidate.predicted_severity else None,
            severity_reviewed_at=now if final_sev != candidate.predicted_severity else None,
            severity_change_reason=(
                "Inspector reviewed from video candidate."
                if final_sev != candidate.predicted_severity
                else None
            ),
            status="Verified",
            first_observed_at=now,
            last_observed_at=now,
            created_by_id=user_id,
        )
        db.session.add(dmg)
        db.session.flush()
        db.session.add(
            DamageHistory(
                damage_id=dmg.id,
                event_type="CREATED",
                description=(
                    f"Damage {dmg.damage_code} created from confirmed video candidate "
                    f"{candidate.candidate_code} ({video.video_code} @ {candidate.first_timestamp_seconds:.1f}s)."
                ),
                actor_id=user_id,
                timestamp=now,
            )
        )

    rep_det = []
    if candidate.representative_detection_json:
        try:
            rep_det = [json.loads(candidate.representative_detection_json)]
        except ValueError:
            rep_det = []

    obs = Observation(
        damage_id=dmg.id,
        image_path=obs_img_name,
        annotated_image_path=ann_obs_img_name,
        damage_type=effective_type,
        confidence=candidate.max_confidence,
        bbox_json=json.dumps(rep_det) if rep_det else None,
        detection_model=video.model_version or "video_inspection",
        predicted_severity=final_sev,
        latitude=latitude,
        longitude=longitude,
        gps_accuracy_meters=gps_accuracy_meters,
        gps_timestamp=candidate.gps_timestamp,
        road_name=road_name or video.manual_road_name,
        address_json=addr_json or video.manual_address_json,
        video_candidate_id=candidate.id,
        location_source=location_source or candidate.location_source,
        notes=notes or f"From {video.video_code} {candidate.candidate_code} (t={candidate.first_timestamp_seconds:.1f}s-{candidate.last_timestamp_seconds:.1f}s)",
        observed_by_id=user_id,
        observed_at=now,
    )
    db.session.add(obs)

    candidate.status = "Confirmed"
    candidate.decision_source = "Inspector"
    candidate.reviewed_damage_type = (
        effective_type if effective_type != candidate.damage_type else None
    )
    candidate.reviewed_severity = (
        final_sev if final_sev != candidate.predicted_severity else None
    )
    candidate.linked_damage_id = dmg.id
    candidate.reviewed_by_id = user_id
    candidate.reviewed_at = now
    candidate.latitude = latitude
    candidate.longitude = longitude
    if location_source:
        candidate.location_source = location_source
    if notes:
        candidate.review_notes = notes
    db.session.commit()
    return dmg, obs, recurrence_triggered


def delete_video_inspection(video: VideoInspection) -> None:
    videos_dir = Path(current_app.config["VIDEOS_UPLOAD_DIR"])
    frames_root = Path(current_app.config["VIDEO_FRAMES_UPLOAD_DIR"])

    for fname in (video.video_path, video.annotated_video_path, video.gpx_path):
        if fname:
            p = resolve_safe_upload_path(videos_dir, fname)
            if p:
                p.unlink(missing_ok=True)

    remove_directory_tree((frames_root / video.video_code).resolve())
    db.session.delete(video)
    db.session.commit()
