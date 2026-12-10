import json
import time
from pathlib import Path
import cv2
import numpy as np
from flask import current_app
from app.ai.severity import estimate_severity, normalize_damage_type

# Standard COCO class subset used to warn if someone drops in a generic COCO model
GENERIC_COCO_CLASSES = {"person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck"}


def _bbox_iou(box_a: list[float], box_b: list[float]) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _raster_mask(item: dict, width: int, height: int) -> np.ndarray:
    mask = np.zeros((height, width), dtype=np.uint8)
    pts = item.get("_pts_int")
    if pts is not None and len(pts) >= 3:
        cv2.fillPoly(mask, [pts], 1)
        if int(mask.sum()) > 0:
            return mask
    x1, y1, x2, y2 = [int(round(v)) for v in item["det"]["bbox"]]
    cv2.rectangle(mask, (max(0, x1), max(0, y1)), (min(width, x2), min(height, y2)), 1, -1)
    return mask


def _deduplicate_candidates(
    raw_items: list[dict], width: int, height: int
) -> list[dict]:
    """Suppress duplicate or nested overlapping masks of the same class."""
    if len(raw_items) <= 1:
        return raw_items
    ordered = sorted(raw_items, key=lambda x: -float(x["det"]["confidence"]))
    kept: list[dict] = []
    kept_masks: list[np.ndarray] = []

    for item in ordered:
        cand_det = item["det"]
        cand_mask = _raster_mask(item, width, height)
        cand_area = max(int(cand_mask.sum()), 1)
        duplicate = False

        for k_item, k_mask in zip(kept, kept_masks):
            if k_item["det"]["class_name"] != cand_det["class_name"]:
                continue
            b_iou = _bbox_iou(k_item["det"]["bbox"], cand_det["bbox"])
            inter = int(np.sum((k_mask > 0) & (cand_mask > 0)))
            union = int(np.sum((k_mask > 0) | (cand_mask > 0)))
            m_iou = inter / union if union > 0 else 0.0
            k_area = max(int(k_mask.sum()), 1)
            containment = inter / min(cand_area, k_area)

            if b_iou >= 0.55 or m_iou >= 0.50 or containment >= 0.80:
                duplicate = True
                break

        if not duplicate:
            kept.append(item)
            kept_masks.append(cand_mask)

    return kept


class RoadDamageDetector:
    """Manages local YOLOv8 road damage weight discovery, loading, and inference."""

    def __init__(self):
        self._model_cache: dict[str, object] = {}

    def _weights_dir(self) -> Path:
        return Path(current_app.config["MODEL_WEIGHTS_DIR"])

    def _registry_metadata(self) -> dict:
        reg_path = self._weights_dir() / "models.json"
        if reg_path.is_file():
            try:
                return json.loads(reg_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
        return {}

    def list_available_models(self) -> list[dict]:
        weights_dir = self._weights_dir()
        if not weights_dir.exists():
            return []
        meta = self._registry_metadata()
        models = []
        for pt_file in sorted(weights_dir.glob("*.pt")):
            info = meta.get(pt_file.name, {})
            models.append(
                {
                    "name": pt_file.name,
                    "display_name": info.get("display_name", pt_file.stem),
                    "description": info.get(
                        "description", "Local YOLOv8 PyTorch weights file"
                    ),
                    "size_mb": round(pt_file.stat().st_size / (1024 * 1024), 2),
                    "is_default": pt_file.name
                    == current_app.config.get("DEFAULT_MODEL_WEIGHTS"),
                }
            )
        models.sort(key=lambda m: (not m["is_default"], m["name"]))
        return models

    def _resolve_model_path(self, model_name: str | None = None) -> Path | None:
        weights_dir = self._weights_dir()
        available = self.list_available_models()
        if not available:
            return None

        target_name = model_name or current_app.config.get("DEFAULT_MODEL_WEIGHTS")
        if target_name:
            # Guard against path traversal
            if "/" in target_name or "\\" in target_name or ".." in target_name:
                return None
            candidate = (weights_dir / target_name).resolve()
            if candidate.parent == weights_dir.resolve() and candidate.is_file():
                return candidate

        # Fallback to the first valid .pt file in model_weights/
        return (weights_dir / available[0]["name"]).resolve()

    def _load_model(self, weight_path: Path):
        key = str(weight_path)
        if key not in self._model_cache:
            from ultralytics import YOLO

            self._model_cache[key] = YOLO(key)
        return self._model_cache[key]

    def get_status(self, model_name: str | None = None) -> dict:
        available = self.list_available_models()
        selected_path = self._resolve_model_path(model_name)
        if not selected_path:
            return {
                "status": "weights_missing",
                "ready": False,
                "active_model": None,
                "available_models": [],
                "supported_classes": [],
                "message": (
                    "No trained road-damage YOLOv8 weights (.pt) were found in "
                    f"'{self._weights_dir().name}/'. Place trained weights (for example "
                    "RDD2022 or pothole YOLOv8 weights) in backend/model_weights/ to enable "
                    "automated inference. Fabricated detections are never generated."
                ),
            }

        try:
            model = self._load_model(selected_path)
            raw_names = getattr(model, "names", {}) or {}
            if isinstance(raw_names, dict):
                class_list = [str(v) for _, v in sorted(raw_names.items())]
            else:
                class_list = [str(v) for v in raw_names]
            lower_set = {c.lower() for c in class_list}
            looks_like_coco = len(lower_set.intersection(GENERIC_COCO_CLASSES)) >= 4
            return {
                "status": "ready" if not looks_like_coco else "generic_coco_warning",
                "ready": True,
                "active_model": selected_path.name,
                "task": getattr(model, "task", "detect"),
                "available_models": available,
                "supported_classes": class_list,
                "looks_like_generic_coco": looks_like_coco,
                "message": (
                    "Warning: Loaded weights appear to use generic COCO classes rather "
                    "than road-damage classes."
                    if looks_like_coco
                    else f"Model '{selected_path.name}' ({getattr(model, 'task', 'detect')}) is loaded and ready."
                ),
            }
        except Exception as exc:
            return {
                "status": "load_error",
                "ready": False,
                "active_model": selected_path.name,
                "available_models": available,
                "supported_classes": [],
                "message": f"Failed to load model '{selected_path.name}': {exc}",
            }

    def detect(
        self,
        image_path: Path,
        annotated_output_path: Path,
        model_name: str | None = None,
        conf_threshold: float | None = None,
        road_context: str | None = None,
    ) -> dict:
        selected_path = self._resolve_model_path(model_name)
        if not selected_path:
            return {
                "status": "weights_missing",
                "model_version": None,
                "supported_classes": [],
                "detections": [],
                "detection_count": 0,
                "inference_time_ms": 0.0,
                "annotated_image_created": False,
                "severity_assessment": estimate_severity([], 1, 1, road_context),
                "message": (
                    "Trained road-damage YOLOv8 weights are missing from "
                    "backend/model_weights/. Cannot run automated detection without "
                    "valid model weights."
                ),
            }

        conf = (
            float(conf_threshold)
            if conf_threshold is not None
            else float(current_app.config.get("CONFIDENCE_THRESHOLD", 0.25))
        )
        img = cv2.imread(str(image_path))
        if img is None:
            raise ValueError("OpenCV could not decode image for inference.")
        height, width = img.shape[:2]

        model = self._load_model(selected_path)
        raw_names = getattr(model, "names", {}) or {}
        if isinstance(raw_names, dict):
            supported_classes = [str(v) for _, v in sorted(raw_names.items())]
        else:
            supported_classes = [str(v) for v in raw_names]

        t0 = time.perf_counter()
        results = model.predict(source=str(image_path), conf=conf, iou=0.50, verbose=False)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        raw_candidates: list[dict] = []
        annotated = img.copy()
        mask_overlay = img.copy()
        model_task = getattr(model, "task", "detect")

        if results:
            res = results[0]
            boxes = getattr(res, "boxes", None)
            masks = getattr(res, "masks", None)
            mask_polys = getattr(masks, "xy", None) if masks is not None else None

            if boxes is not None and len(boxes) > 0:
                xyxy_list = boxes.xyxy.tolist()
                conf_list = boxes.conf.tolist()
                cls_list = boxes.cls.tolist()
                image_area = max(float(width * height), 1.0)

                for det_idx, (xyxy, score, cls_idx) in enumerate(
                    zip(xyxy_list, conf_list, cls_list)
                ):
                    idx = int(cls_idx)
                    raw_label = (
                        raw_names.get(idx, f"class_{idx}")
                        if isinstance(raw_names, dict)
                        else str(raw_names[idx])
                    )
                    norm_label = normalize_damage_type(raw_label)
                    x1, y1, x2, y2 = [round(float(v), 2) for v in xyxy]
                    bbox_area_ratio = round(
                        max(0.0, (x2 - x1) * (y2 - y1)) / image_area,
                        4,
                    )

                    polygon_pts: list[list[float]] | None = None
                    mask_area_ratio: float | None = None
                    has_mask = False
                    pts_int = None
                    color = (68, 68, 239) if "pothole" in norm_label.lower() else (11, 158, 245)

                    if mask_polys is not None and det_idx < len(mask_polys):
                        raw_poly = mask_polys[det_idx]
                        if raw_poly is not None and len(raw_poly) >= 3:
                            has_mask = True
                            poly_f32 = raw_poly.astype(np.float32)
                            poly_area = float(cv2.contourArea(poly_f32))
                            mask_area_ratio = round(
                                min(max(poly_area / image_area, 0.0), 1.0), 4
                            )
                            step = max(1, len(raw_poly) // 80)
                            polygon_pts = [
                                [round(float(pt[0]), 1), round(float(pt[1]), 1)]
                                for pt in raw_poly[::step]
                            ]
                            pts_int = np.round(raw_poly).astype(np.int32)

                    effective_area_ratio = (
                        mask_area_ratio if mask_area_ratio is not None else bbox_area_ratio
                    )

                    det_item = {
                        "raw_class": raw_label,
                        "class_name": norm_label,
                        "confidence": round(float(score), 4),
                        "bbox": [x1, y1, x2, y2],
                        "bbox_area_ratio": bbox_area_ratio,
                        "area_ratio": effective_area_ratio,
                        "has_mask": has_mask,
                    }
                    if has_mask:
                        det_item["mask_area_ratio"] = mask_area_ratio
                        det_item["polygon"] = polygon_pts
                        det_item["polygon_points"] = len(polygon_pts or [])
                    raw_candidates.append(
                        {"det": det_item, "_pts_int": pts_int, "color": color}
                    )

        unique_items = _deduplicate_candidates(raw_candidates, width, height)
        suppressed_duplicates = len(raw_candidates) - len(unique_items)
        detections: list[dict] = [item["det"] for item in unique_items]
        draw_items: list[tuple[dict, np.ndarray | None, tuple[int, int, int]]] = [
            (item["det"], item["_pts_int"], item["color"]) for item in unique_items
        ]
        mask_count = sum(1 for d in detections if d.get("has_mask"))

        for _, pts_int, color in draw_items:
            if pts_int is not None:
                cv2.fillPoly(mask_overlay, [pts_int], color)

        if mask_count > 0:
            annotated = cv2.addWeighted(mask_overlay, 0.34, annotated, 0.66, 0)

        for det_item, pts_int, color in draw_items:
            if pts_int is not None:
                cv2.polylines(annotated, [pts_int], isClosed=True, color=color, thickness=2)
            x1, y1, x2, y2 = det_item["bbox"]
            pt1 = (int(x1), int(y1))
            pt2 = (int(x2), int(y2))
            cv2.rectangle(annotated, pt1, pt2, color, 1 if det_item["has_mask"] else 2)
            label_txt = f"{det_item['class_name']} {det_item['confidence']:.2f}"
            (tw, th), _ = cv2.getTextSize(label_txt, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
            label_y = max(pt1[1] - 8, th + 8)
            cv2.rectangle(
                annotated,
                (pt1[0], label_y - th - 6),
                (pt1[0] + tw + 10, label_y + 4),
                (24, 24, 27),
                -1,
            )
            cv2.putText(
                annotated,
                label_txt,
                (pt1[0] + 5, label_y - 2),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (250, 250, 250),
                1,
                cv2.LINE_AA,
            )

        annotated_output_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(annotated_output_path), annotated)

        severity = estimate_severity(detections, width, height, road_context)
        return {
            "status": "completed",
            "model_version": selected_path.name,
            "task": model_task,
            "supported_classes": supported_classes,
            "image_dimensions": {"width": width, "height": height},
            "detections": detections,
            "detection_count": len(detections),
            "suppressed_duplicates": suppressed_duplicates,
            "mask_count": mask_count,
            "inference_time_ms": elapsed_ms,
            "annotated_image_created": True,
            "severity_assessment": severity,
            "message": (
                f"Detected {len(detections)} defect(s)"
                f"{f' with {mask_count} segmentation mask(s)' if mask_count else ''} using {selected_path.name}."
                if detections
                else f"Inference completed with {selected_path.name}; no defects exceeded confidence threshold {conf:.2f}."
            ),
        }


detector_service = RoadDamageDetector()
