import io
import sys
from pathlib import Path
import cv2
import numpy as np
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from app.ai.detector import _deduplicate_candidates, detector_service
from app.ai.repair_verifier import compare_repair_images
from app.extensions import db
from app.models import DamageHistory, Repair
from app.services import create_user_account
from app.utils.security import reset_rate_limits


def _draw_textured_road(width: int = 640, height: int = 480, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    base = np.full((height, width, 3), 108, dtype=np.uint8)
    noise = rng.integers(-16, 17, size=(height, width, 3), dtype=np.int16)
    img = np.clip(base.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    cv2.rectangle(img, (20, 30), (65, 110), (215, 215, 210), -1)
    cv2.rectangle(img, (560, 40), (610, 140), (215, 215, 210), -1)
    cv2.rectangle(img, (25, 360), (85, 445), (210, 210, 205), -1)
    cv2.rectangle(img, (545, 350), (605, 440), (210, 210, 205), -1)
    for x, y, r in [(120, 80, 9), (500, 95, 11), (110, 400, 10), (490, 410, 8), (320, 55, 7)]:
        cv2.circle(img, (x, y), r, (60, 60, 62), -1)
        cv2.circle(img, (x + 18, y + 12), 5, (155, 155, 158), -1)
    return img


def _add_pothole(img: np.ndarray, cx: int, cy: int, rx: int, ry: int) -> np.ndarray:
    out = img.copy()
    cv2.ellipse(out, (cx, cy), (rx, ry), 0, 0, 360, (24, 24, 26), -1)
    cv2.ellipse(out, (cx, cy), (rx, ry), 0, 0, 360, (12, 12, 14), 3)
    return out


def _add_patch(img: np.ndarray, cx: int, cy: int, rx: int, ry: int, dark: bool = False) -> np.ndarray:
    out = img.copy()
    tone = (48, 48, 52) if dark else (78, 78, 82)
    cv2.ellipse(out, (cx, cy), (rx + 18, ry + 14), 0, 0, 360, tone, -1)
    return out


def _poly_det(cx: int, cy: int, rx: int, ry: int, conf: float = 0.88) -> dict:
    angles = np.linspace(0, 2 * np.pi, 16, endpoint=False)
    poly = [[round(float(cx + rx * np.cos(a)), 1), round(float(cy + ry * np.sin(a)), 1)] for a in angles]
    return {
        "raw_class": "Road-Pothole",
        "class_name": "Pothole",
        "confidence": conf,
        "bbox": [float(cx - rx), float(cy - ry), float(cx + rx), float(cy + ry)],
        "area_ratio": round((np.pi * rx * ry) / (640 * 480), 4),
        "mask_area_ratio": round((np.pi * rx * ry) / (640 * 480), 4),
        "has_mask": True,
        "polygon": poly,
    }


class StubSegmentationDetector:
    def __init__(self, mapping: dict[str, list[dict]]):
        self.mapping = mapping

    def get_status(self):
        return {
            "status": "ready",
            "ready": True,
            "active_model": "pothole_segmentation_best.pt",
            "task": "segment",
            "looks_like_generic_coco": False,
        }

    def detect(self, image_path: Path, annotated_output_path: Path, **_kwargs):
        img = cv2.imread(str(image_path))
        cv2.imwrite(str(annotated_output_path), img)
        key = "before" if "_proc_b_" in image_path.name else "after"
        dets = self.mapping.get(key, [])
        return {
            "status": "completed",
            "model_version": "pothole_segmentation_best.pt",
            "task": "segment",
            "detections": dets,
            "detection_count": len(dets),
            "mask_count": sum(1 for d in dets if d.get("has_mask")),
            "inference_time_ms": 5.0,
        }


def _save(tmp_path: Path, name: str, img: np.ndarray) -> Path:
    p = tmp_path / name
    cv2.imwrite(str(p), img)
    return p


def test_reg_1_repaired_fresh_asphalt_detected_as_pothole(tmp_path):
    """RS-000014 regression: fresh dark patch triggers oversized after-masks."""
    road = _draw_textured_road()
    before = _add_pothole(road, 380, 260, 75, 52)
    after = _add_patch(road, 340, 255, 115, 70, dark=True)
    # Model detects oversized shifted region covering fresh asphalt patch
    stub = StubSegmentationDetector(
        {
            "before": [_poly_det(380, 260, 75, 52, conf=0.90)],
            "after": [_poly_det(310, 255, 140, 78, conf=0.88)],
        }
    )

    res = compare_repair_images(
        _save(tmp_path, "b1.jpg", before),
        _save(tmp_path, "a1.jpg", after),
        tmp_path / "d1.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000014", "damage_type": "Pothole"},
    )
    assert res["system_recommendation"] == "Likely Improved"
    assert res["patch_warning"] is not None
    assert res["target_mask_metrics"]["potential_patch_count"] == 1
    assert res["target_mask_metrics"]["matched_after_count"] == 0


def test_reg_2_pothole_remains_after_repair(tmp_path):
    road = _draw_textured_road()
    before = _add_pothole(road, 320, 240, 62, 46)
    after = before.copy()
    det = _poly_det(320, 240, 62, 46)
    stub = StubSegmentationDetector({"before": [det], "after": [det]})

    res = compare_repair_images(
        _save(tmp_path, "b2.jpg", before),
        _save(tmp_path, "a2.jpg", after),
        tmp_path / "d2.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000013", "damage_type": "Pothole"},
    )
    assert res["system_recommendation"] == "Potentially Unsuccessful"
    assert res["target_mask_metrics"]["matched_after_count"] == 1


def test_reg_3_pothole_becomes_smaller_after_repair(tmp_path):
    road = _draw_textured_road()
    before = _add_pothole(road, 320, 240, 70, 50)
    after = _add_pothole(_add_patch(road, 320, 240, 70, 50), 330, 245, 30, 22)
    stub = StubSegmentationDetector(
        {"before": [_poly_det(320, 240, 70, 50)], "after": [_poly_det(330, 245, 30, 22)]}
    )

    res = compare_repair_images(
        _save(tmp_path, "b3.jpg", before),
        _save(tmp_path, "a3.jpg", after),
        tmp_path / "d3.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000013", "damage_type": "Pothole"},
    )
    assert res["system_recommendation"] == "Likely Improved"
    assert res["target_mask_metrics"]["mask_area_change_percent"] < -50.0


def test_reg_4_genuinely_new_pothole_nearby(tmp_path):
    road = _draw_textured_road()
    before = _add_pothole(road, 240, 240, 55, 42)
    # Original pothole patched, new pothole appears nearby inside expanded ROI
    after = _add_pothole(_add_patch(road, 240, 240, 55, 42), 345, 255, 36, 28)
    stub = StubSegmentationDetector(
        {
            "before": [_poly_det(240, 240, 55, 42)],
            "after": [_poly_det(345, 255, 36, 28)],
        }
    )

    res = compare_repair_images(
        _save(tmp_path, "b4.jpg", before),
        _save(tmp_path, "a4.jpg", after),
        tmp_path / "d4.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000013", "damage_type": "Pothole"},
    )
    assert res["system_recommendation"] != "Potentially Unsuccessful"
    assert res["target_mask_metrics"]["newly_detected_count"] == 1
    assert res["target_mask_metrics"]["matched_after_count"] == 0


def test_reg_5_multiple_unrelated_potholes_in_after_image(tmp_path):
    road = _draw_textured_road()
    before = _add_pothole(road, 200, 220, 58, 42)
    after = _add_patch(road, 200, 220, 58, 42)
    for ux, uy in [(490, 150), (510, 340), (120, 360)]:
        after = _add_pothole(after, ux, uy, 40, 30)

    stub = StubSegmentationDetector(
        {
            "before": [_poly_det(200, 220, 58, 42)],
            "after": [
                _poly_det(490, 150, 40, 30),
                _poly_det(510, 340, 40, 30),
                _poly_det(120, 360, 40, 30),
            ],
        }
    )

    res = compare_repair_images(
        _save(tmp_path, "b5.jpg", before),
        _save(tmp_path, "a5.jpg", after),
        tmp_path / "d5.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000013", "damage_type": "Pothole"},
    )
    assert res["system_recommendation"] == "Likely Improved"
    assert res["target_mask_metrics"]["unrelated_after_ignored"] == 3
    assert res["target_mask_metrics"]["after_mask_area_px"] == 0


def test_reg_6_lighting_and_shadows_change_considerably(tmp_path):
    road = _draw_textured_road()
    before = _add_pothole(road, 320, 240, 62, 46)
    dark_shadow = (before.astype(np.float32) * 0.14).astype(np.uint8)
    stub = StubSegmentationDetector({"before": [_poly_det(320, 240, 62, 46)], "after": []})

    res = compare_repair_images(
        _save(tmp_path, "b6.jpg", before),
        _save(tmp_path, "a6.jpg", dark_shadow),
        tmp_path / "d6.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000013", "damage_type": "Pothole"},
    )
    assert res["system_recommendation"] == "Inconclusive"


def test_reg_7_camera_angle_changes_substantially(tmp_path):
    road = _draw_textured_road()
    before = _add_pothole(road, 320, 240, 62, 46)
    pts1 = np.float32([[0, 0], [640, 0], [0, 480], [640, 480]])
    pts2 = np.float32([[140, 20], [510, 110], [10, 460], [630, 350]])
    M = cv2.getPerspectiveTransform(pts1, pts2)
    after_warped = cv2.warpPerspective(_add_patch(road, 320, 240, 62, 46), M, (640, 480))[
        30:440, 120:420
    ]

    stub = StubSegmentationDetector({"before": [_poly_det(320, 240, 62, 46)], "after": []})
    res = compare_repair_images(
        _save(tmp_path, "b7.jpg", before),
        _save(tmp_path, "a7.jpg", after_warped),
        tmp_path / "d7.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000013", "damage_type": "Pothole"},
    )
    assert res["system_recommendation"] == "Inconclusive"
    assert res["areas_comparable"] is False


def test_reg_8_alignment_produces_unreliable_transformation(tmp_path):
    road_a = _draw_textured_road(seed=7)
    before = _add_pothole(road_a, 320, 240, 62, 46)
    rng = np.random.default_rng(999)
    unrelated_after = rng.integers(30, 220, size=(480, 640, 3), dtype=np.uint8)
    stub = StubSegmentationDetector({"before": [_poly_det(320, 240, 62, 46)], "after": []})

    res = compare_repair_images(
        _save(tmp_path, "b8.jpg", before),
        _save(tmp_path, "a8.jpg", unrelated_after),
        tmp_path / "d8.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000013", "damage_type": "Pothole"},
    )
    assert res["system_recommendation"] == "Inconclusive"
    assert res["alignment_quality"] == "Poor"
    assert res["areas_comparable"] is False


def test_reg_9_different_resolutions_normalized_accurately(tmp_path):
    road = _draw_textured_road(640, 480)
    before = _add_pothole(road, 320, 240, 62, 46)
    after_small = _add_patch(road, 320, 240, 62, 46)
    # Upscale after image ~3x resolution (like RS-000014's 1600x2538 vs 440x698)
    after_hires = cv2.resize(after_small, (1920, 1440), interpolation=cv2.INTER_CUBIC)
    stub = StubSegmentationDetector({"before": [_poly_det(320, 240, 62, 46)], "after": []})

    res = compare_repair_images(
        _save(tmp_path, "b9.jpg", before),
        _save(tmp_path, "a9.jpg", after_hires),
        tmp_path / "d9.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000013", "damage_type": "Pothole"},
    )
    assert res["normalization_resolution"] == "640x480"
    assert res["areas_comparable"] is True
    assert res["system_recommendation"] == "Likely Improved"


def test_reg_10_original_not_identifiable_other_detections_remain(tmp_path):
    road = _draw_textured_road()
    before = _add_pothole(road, 190, 200, 55, 40)
    after = _add_pothole(_add_patch(road, 190, 200, 55, 40), 500, 360, 45, 35)
    stub = StubSegmentationDetector(
        {
            "before": [_poly_det(190, 200, 55, 40)],
            "after": [_poly_det(500, 360, 45, 35)],
        }
    )

    res = compare_repair_images(
        _save(tmp_path, "b10.jpg", before),
        _save(tmp_path, "a10.jpg", after),
        tmp_path / "d10.jpg",
        detector=stub,
        target_damage={"damage_code": "RS-000013", "damage_type": "Pothole"},
    )
    assert res["system_recommendation"] == "Likely Improved"
    assert res["target_mask_metrics"]["matched_after_count"] == 0
    assert res["target_mask_metrics"]["unrelated_after_ignored"] == 1


def test_reassessment_preserves_history_and_never_auto_verifies(tmp_path):
    reset_rate_limits()
    obs_dir = tmp_path / "uploads" / "observations"
    rep_dir = tmp_path / "uploads" / "repairs"
    weights_dir = tmp_path / "model_weights"
    obs_dir.mkdir(parents=True)
    rep_dir.mkdir(parents=True)
    weights_dir.mkdir(parents=True)

    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'repair_hist.db').as_posix()}",
            "OBSERVATIONS_UPLOAD_DIR": obs_dir,
            "REPAIRS_UPLOAD_DIR": rep_dir,
            "MODEL_WEIGHTS_DIR": weights_dir,
        }
    )
    with app.app_context():
        create_user_account("Insp", "insp@test.local", "Password123!", role="INSPECTOR")

    client = app.test_client()
    tok = client.post(
        "/api/auth/login", json={"email": "insp@test.local", "password": "Password123!"}
    ).get_json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    road = _draw_textured_road()
    before = _add_pothole(road, 320, 240, 62, 46)
    after = _add_patch(road, 320, 240, 62, 46)
    ok_b, buf_b = cv2.imencode(".jpg", before)
    ok_a, buf_a = cv2.imencode(".jpg", after)
    assert ok_b and ok_a

    dmg_id = client.post(
        "/api/damages",
        headers=headers,
        json={
            "latitude": 23.23,
            "longitude": 77.43,
            "damage_type": "Pothole",
            "predicted_severity": "High",
            "detections": [_poly_det(320, 240, 62, 46)],
        },
    ).get_json()["damage"]["id"]

    rep_id = client.post(
        "/api/repairs/initiate",
        headers=headers,
        data={"damage_id": str(dmg_id), "before_image": (io.BytesIO(buf_b.tobytes()), "b.jpg")},
        content_type="multipart/form-data",
    ).get_json()["repair"]["id"]

    sub1 = client.post(
        f"/api/repairs/{rep_id}/submit",
        headers=headers,
        data={"after_image": (io.BytesIO(buf_a.tobytes()), "a1.jpg")},
        content_type="multipart/form-data",
    )
    assert sub1.status_code == 200
    assert sub1.get_json()["repair"]["verification_status"] != "Verified by Inspector"

    sub2 = client.post(
        f"/api/repairs/{rep_id}/submit",
        headers=headers,
        data={"after_image": (io.BytesIO(buf_a.tobytes()), "a2.jpg")},
        content_type="multipart/form-data",
    )
    assert sub2.status_code == 200
    with app.app_context():
        reassess_events = DamageHistory.query.filter_by(
            damage_id=dmg_id, event_type="REPAIR_REASSESSED"
        ).all()
        assert len(reassess_events) == 1
        assert reassess_events[0].metadata_json is not None
        rep = db.session.get(Repair, rep_id)
        assert rep.reviewer_id is None


def test_duplicate_segmentation_predictions_suppressed():
    """Overlapping duplicate masks of the same defect collapse to 1 while distant defects remain separate."""
    def _item(cx, cy, rx, ry, conf):
        det = _poly_det(cx, cy, rx, ry, conf=conf)
        pts = np.round(np.array(det["polygon"], dtype=np.float32)).astype(np.int32)
        return {"det": det, "_pts_int": pts, "color": (0, 255, 0)}

    raw_items = [
        _item(320, 240, 120, 75, 0.90),
        _item(324, 242, 118, 74, 0.79),  # near-identical duplicate
        _item(318, 238, 92, 60, 0.40),   # nested smaller duplicate
        _item(80, 90, 35, 25, 0.81),     # genuinely separate pothole
    ]
    kept = _deduplicate_candidates(raw_items, width=640, height=480)
    assert len(kept) == 2
    assert [k["det"]["confidence"] for k in kept] == [0.90, 0.81]


def test_inspector_decisions_approve_reject_and_reinspect_persist(tmp_path):
    """Inspector approval, rejection, re-inspection, and overview KPIs reflect live DB state."""
    reset_rate_limits()
    obs_dir = tmp_path / "uploads" / "observations"
    rep_dir = tmp_path / "uploads" / "repairs"
    weights_dir = tmp_path / "model_weights"
    obs_dir.mkdir(parents=True)
    rep_dir.mkdir(parents=True)
    weights_dir.mkdir(parents=True)

    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'decisions.db').as_posix()}",
            "OBSERVATIONS_UPLOAD_DIR": obs_dir,
            "REPAIRS_UPLOAD_DIR": rep_dir,
            "MODEL_WEIGHTS_DIR": weights_dir,
        }
    )
    with app.app_context():
        create_user_account("Insp", "insp2@test.local", "Password123!", role="INSPECTOR")

    client = app.test_client()
    tok = client.post(
        "/api/auth/login", json={"email": "insp2@test.local", "password": "Password123!"}
    ).get_json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    road = _draw_textured_road()
    before = _add_pothole(road, 320, 240, 62, 46)
    after = _add_patch(road, 320, 240, 62, 46)
    ok_b, buf_b = cv2.imencode(".jpg", before)
    ok_a, buf_a = cv2.imencode(".jpg", after)
    assert ok_b and ok_a

    # Create two damages and inspect initial overview
    dmg1 = client.post(
        "/api/damages",
        headers=headers,
        json={
            "latitude": 23.23,
            "longitude": 77.43,
            "damage_type": "Pothole",
            "predicted_severity": "High",
            "detections": [_poly_det(320, 240, 62, 46)],
        },
    ).get_json()["damage"]["id"]
    dmg2 = client.post(
        "/api/damages",
        headers=headers,
        json={
            "latitude": 23.24,
            "longitude": 77.44,
            "damage_type": "Pothole",
            "predicted_severity": "Moderate",
            "detections": [_poly_det(200, 200, 40, 30)],
        },
    ).get_json()["damage"]["id"]

    rep1 = client.post(
        "/api/repairs/initiate",
        headers=headers,
        data={"damage_id": str(dmg1), "before_image": (io.BytesIO(buf_b.tobytes()), "b1.jpg")},
        content_type="multipart/form-data",
    ).get_json()["repair"]["id"]
    rep2 = client.post(
        "/api/repairs/initiate",
        headers=headers,
        data={"damage_id": str(dmg2), "before_image": (io.BytesIO(buf_b.tobytes()), "b2.jpg")},
        content_type="multipart/form-data",
    ).get_json()["repair"]["id"]

    client.post(
        f"/api/repairs/{rep1}/submit",
        headers=headers,
        data={"after_image": (io.BytesIO(buf_a.tobytes()), "a1.jpg")},
        content_type="multipart/form-data",
    )
    client.post(
        f"/api/repairs/{rep2}/submit",
        headers=headers,
        data={"after_image": (io.BytesIO(buf_a.tobytes()), "a2.jpg")},
        content_type="multipart/form-data",
    )

    ov_before = client.get("/api/analytics/overview", headers=headers).get_json()
    assert ov_before["kpis"]["total_defects"] == 2
    assert ov_before["kpis"]["open_damages"] == 2
    assert "repairs_likely_improved" in ov_before["kpis"]
    assert len(ov_before["recent_observations"]) == 2

    # 1) Approve repair 1 -> persisted as Verified by Inspector and damage becomes Repaired
    v1 = client.post(
        f"/api/repairs/{rep1}/verify",
        headers=headers,
        json={"decision": "approve", "verification_notes": "Surface sealed cleanly."},
    )
    assert v1.status_code == 200
    assert v1.get_json()["repair"]["verification_status"] == "Verified by Inspector"
    assert v1.get_json()["damage"]["status"] == "Repaired"

    # 2) Request another inspection on repair 2 -> returns to Pending Review / Repair Initiated
    v2_re = client.post(
        f"/api/repairs/{rep2}/verify",
        headers=headers,
        json={"decision": "re_inspect", "verification_notes": "Capture daylight photo."},
    )
    assert v2_re.status_code == 200
    assert v2_re.get_json()["repair"]["verification_status"] == "Pending Review"
    assert v2_re.get_json()["repair"]["repair_status"] == "In Progress"
    assert v2_re.get_json()["damage"]["status"] == "Repair Initiated"

    # 3) Reject repair 2 -> persisted as Rejected by Inspector and damage Verified (active)
    v2_rej = client.post(
        f"/api/repairs/{rep2}/verify",
        headers=headers,
        json={"decision": "reject", "verification_notes": "Edge depression visible."},
    )
    assert v2_rej.status_code == 200
    assert v2_rej.get_json()["repair"]["verification_status"] == "Rejected by Inspector"
    assert v2_rej.get_json()["damage"]["status"] == "Verified"

    ov_after = client.get("/api/analytics/overview", headers=headers).get_json()
    assert ov_after["kpis"]["open_damages"] == 1
    assert ov_after["kpis"]["verified_repairs"] == 1


def test_real_rs000015_segmentation_if_present(tmp_path):
    """Validate real YOLOv8 segmentation weights + actual RS-000015 before/after imagery."""
    weights = BACKEND_DIR / "model_weights" / "pothole_segmentation_best.pt"
    before = BACKEND_DIR / "uploads" / "repairs" / "before_67fd3b43165c456d8509f6bfb9444c02.jpg"
    after = BACKEND_DIR / "uploads" / "repairs" / "after_d4f9776554d94f908199d81ef6a1b077.webp"
    if not (weights.is_file() and before.is_file() and after.is_file()):
        pytest.skip("Real RS-000015 images or segmentation weights not available locally.")

    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'real_rs15.db').as_posix()}",
            "MODEL_WEIGHTS_DIR": BACKEND_DIR / "model_weights",
        }
    )
    with app.app_context():
        res = compare_repair_images(
            before_path=before,
            after_path=after,
            diff_output_path=tmp_path / "rs15_diff.jpg",
            detector=detector_service,
            before_annotated_path=tmp_path / "rs15_b_ann.jpg",
            after_annotated_path=tmp_path / "rs15_a_ann.jpg",
            target_damage={"damage_code": "RS-000015", "damage_type": "Pothole"},
        )
    assert res["alignment_quality"] == "Good"
    assert res["areas_comparable"] is True
    assert len(res["candidate_detections"]) == 1
    assert res["system_recommendation"] == "Likely Improved"


def test_sequential_inspection_workflow_queue_and_concurrency_guards(tmp_path):
    """End-to-end sequential queue: Reported -> Confirm -> Initiate -> Submit -> Verify -> Completed,
    plus duplicate active repair blocking and concurrent inspector overwrite guards.
    """
    reset_rate_limits()
    obs_dir = tmp_path / "uploads" / "observations"
    rep_dir = tmp_path / "uploads" / "repairs"
    weights_dir = tmp_path / "model_weights"
    obs_dir.mkdir(parents=True)
    rep_dir.mkdir(parents=True)
    weights_dir.mkdir(parents=True)

    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-seq-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'seq_queue.db').as_posix()}",
            "OBSERVATIONS_UPLOAD_DIR": obs_dir,
            "REPAIRS_UPLOAD_DIR": rep_dir,
            "MODEL_WEIGHTS_DIR": weights_dir,
        }
    )
    with app.app_context():
        create_user_account("PublicReporter", "pub@seq.local", "Password123!", role="PUBLIC")
        create_user_account("Inspector A", "inspa@seq.local", "Password123!", role="INSPECTOR")
        create_user_account("Inspector B", "inspb@seq.local", "Password123!", role="INSPECTOR")

    client = app.test_client()
    pub_tok = client.post("/api/auth/login", json={"email": "pub@seq.local", "password": "Password123!"}).get_json()["token"]
    insp_a_tok = client.post("/api/auth/login", json={"email": "inspa@seq.local", "password": "Password123!"}).get_json()["token"]
    insp_b_tok = client.post("/api/auth/login", json={"email": "inspb@seq.local", "password": "Password123!"}).get_json()["token"]

    pub_h = {"Authorization": f"Bearer {pub_tok}"}
    ha = {"Authorization": f"Bearer {insp_a_tok}"}
    hb = {"Authorization": f"Bearer {insp_b_tok}"}

    road = _draw_textured_road()
    before = _add_pothole(road, 320, 240, 62, 46)
    after = _add_patch(road, 320, 240, 62, 46)
    ok_b, buf_b = cv2.imencode(".jpg", before)
    ok_a, buf_a = cv2.imencode(".jpg", after)
    assert ok_b and ok_a

    # 1. Damage detected by PUBLIC -> Reported
    d1 = client.post(
        "/api/damages",
        headers=pub_h,
        json={"latitude": 23.23, "longitude": 77.43, "damage_type": "Pothole", "predicted_severity": "High"},
    ).get_json()["damage"]["id"]
    d2 = client.post(
        "/api/damages",
        headers=ha,
        json={"latitude": 23.24, "longitude": 77.44, "damage_type": "Pothole", "predicted_severity": "Moderate"},
    ).get_json()["damage"]["id"]

    q1 = client.get("/api/repairs/queue?scope=pending", headers=ha).get_json()
    assert q1["pending_count"] == 2
    assert [i["queue_id"] for i in q1["items"]] == [d1, d2]  # deterministic Damage.id ASC
    assert q1["items"][0]["stage"] == "confirm_damage"
    assert q1["items"][1]["stage"] == "initiate_repair"

    # 2. Confirm Reported damage inline
    conf_res = client.patch(f"/api/damages/{d1}", headers=ha, json={"status": "Verified"})
    assert conf_res.status_code == 200

    q2 = client.get("/api/repairs/queue?scope=pending", headers=ha).get_json()
    assert q2["items"][0]["stage"] == "initiate_repair"

    # 3. Initiate Repair inline -> creates repair & prevents duplicate active repair (409)
    init_res = client.post(
        "/api/repairs/initiate",
        headers=ha,
        data={"damage_id": str(d1), "before_image": (io.BytesIO(buf_b.tobytes()), "b.jpg")},
        content_type="multipart/form-data",
    )
    assert init_res.status_code == 201
    rep1_id = init_res.get_json()["repair"]["id"]

    dup_res = client.post("/api/repairs/initiate", headers=ha, json={"damage_id": d1})
    assert dup_res.status_code == 409
    assert dup_res.get_json()["active_repair_id"] == rep1_id

    q3 = client.get("/api/repairs/queue?scope=pending", headers=ha).get_json()
    assert q3["items"][0]["stage"] == "awaiting_repair_evidence"

    # 4. Record repair completion -> OpenCV comparison -> verify_repair stage
    sub_res = client.post(
        f"/api/repairs/{rep1_id}/submit",
        headers=ha,
        data={"after_image": (io.BytesIO(buf_a.tobytes()), "a.jpg")},
        content_type="multipart/form-data",
    )
    assert sub_res.status_code == 200
    rep_after_sub = sub_res.get_json()["repair"]
    auto_rec = rep_after_sub["system_recommendation"]

    q4 = client.get("/api/repairs/queue?scope=pending", headers=ha).get_json()
    assert q4["items"][0]["stage"] == "verify_repair"

    # 5. Inspector A verifies -> Inspector B concurrent stale update rejected cleanly (409)
    ver_a = client.post(
        f"/api/repairs/{rep1_id}/verify",
        headers=ha,
        json={
            "decision": "approve",
            "damage_status": "Monitoring",
            "expected_updated_at": rep_after_sub["updated_at"],
        },
    )
    assert ver_a.status_code == 200
    assert ver_a.get_json()["repair"]["verification_status"] == "Verified by Inspector"
    assert ver_a.get_json()["repair"]["system_recommendation"] == auto_rec

    ver_b_stale = client.post(
        f"/api/repairs/{rep1_id}/verify",
        headers=hb,
        json={
            "decision": "reject",
            "expected_updated_at": rep_after_sub["updated_at"],
        },
    )
    assert ver_b_stale.status_code == 409

    # Queue now omits completed d1 cleanly and leaves only d2 pending
    q5 = client.get("/api/repairs/queue?scope=pending", headers=ha).get_json()
    assert q5["pending_count"] == 1
    assert [i["queue_id"] for i in q5["items"]] == [d2]

    # Completed scope displays d1 cleanly & allows explicit reopen from completed records
    q_comp = client.get("/api/repairs/queue?scope=completed", headers=ha).get_json()
    assert [i["queue_id"] for i in q_comp["items"]] == [d1]
    reopen_res = client.post(
        f"/api/repairs/{rep1_id}/verify",
        headers=hb,
        json={"decision": "re_inspect", "allow_reopen": True},
    )
    assert reopen_res.status_code == 200
    assert reopen_res.get_json()["repair"]["verification_status"] == "Pending Review"
