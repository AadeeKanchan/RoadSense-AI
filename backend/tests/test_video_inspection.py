import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
import cv2
import numpy as np
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from app.ai import detector_service
from app.extensions import db
from app.models import Damage, Observation, VideoDamageCandidate, VideoDetection, VideoFrame, VideoInspection
from app.services import create_user_account, process_video_job, track_detections_across_frames
from app.utils.security import reset_rate_limits


def _make_road_frame(width: int = 320, height: int = 240, offset: int = 0) -> np.ndarray:
    rng = np.random.default_rng(100 + offset)
    base = np.full((height, width, 3), 110, dtype=np.uint8)
    noise = rng.integers(-12, 13, size=(height, width, 3), dtype=np.int16)
    img = np.clip(base.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    # Moving lane stripe so frames aren't treated as duplicates
    y_stripe = (offset * 18) % max(height - 30, 1)
    cv2.rectangle(img, (20, y_stripe), (45, min(height - 1, y_stripe + 28)), (220, 220, 210), -1)
    return img


def _write_test_video(
    path: Path,
    frames: list[np.ndarray],
    fps: float = 2.0,
    fourcc: str = "mp4v",
) -> bytes:
    h, w = frames[0].shape[:2]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*fourcc), fps, (w, h))
    assert writer.isOpened()
    for fr in frames:
        writer.write(fr)
    writer.release()
    return path.read_bytes()


def _poly_from_box(x1: float, y1: float, x2: float, y2: float) -> list[list[float]]:
    return [
        [round(x1, 1), round(y1, 1)],
        [round(x2, 1), round(y1, 1)],
        [round(x2, 1), round(y2, 1)],
        [round(x1, 1), round(y2, 1)],
    ]


@pytest.fixture
def video_app(tmp_path):
    reset_rate_limits()
    obs_dir = tmp_path / "uploads" / "observations"
    rep_dir = tmp_path / "uploads" / "repairs"
    vid_dir = tmp_path / "uploads" / "videos"
    frm_dir = tmp_path / "uploads" / "video_frames"
    w_dir = tmp_path / "model_weights"
    for d in (obs_dir, rep_dir, vid_dir, frm_dir, w_dir):
        d.mkdir(parents=True, exist_ok=True)

    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-video-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'video_test.db').as_posix()}",
            "OBSERVATIONS_UPLOAD_DIR": obs_dir,
            "REPAIRS_UPLOAD_DIR": rep_dir,
            "VIDEOS_UPLOAD_DIR": vid_dir,
            "VIDEO_FRAMES_UPLOAD_DIR": frm_dir,
            "MODEL_WEIGHTS_DIR": w_dir,
            "MAX_VIDEO_UPLOAD_MB": 20,
            "MAX_VIDEO_DURATION_SECONDS": 30,
        }
    )
    with app.app_context():
        create_user_account("Admin", "admin@video.local", "Password123!", role="ADMIN")
        create_user_account("Inspector", "insp@video.local", "Password123!", role="INSPECTOR")
        create_user_account("Viewer", "crew@video.local", "Password123!", role="MAINTENANCE")
    yield app


def _auth_token(client, email: str = "insp@video.local") -> str:
    res = client.post("/api/auth/login", json={"email": email, "password": "Password123!"})
    assert res.status_code == 200
    return res.get_json()["token"]


def test_1_valid_video_upload_and_auth_media(video_app, tmp_path):
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    frames = [_make_road_frame(offset=i) for i in range(6)]
    mp4_bytes = _write_test_video(tmp_path / "sample.mp4", frames, fps=2.0)

    res = client.post(
        "/api/videos/upload",
        headers=headers,
        data={
            "video": (io.BytesIO(mp4_bytes), "dashcam_road.mp4"),
            "sample_interval_seconds": "1.0",
            "sync": "1",
        },
        content_type="multipart/form-data",
    )
    assert res.status_code == 201
    vid = res.get_json()["video"]
    assert vid["status"] == "Completed"
    assert vid["duration_seconds"] == pytest.approx(3.0, abs=0.5)
    assert vid["frames_extracted"] >= 3
    assert vid["location_source"] == "unavailable"

    # Security: unauthorized video download rejected (401), token allowed (200)
    unauth = client.get(vid["video_url"])
    assert unauth.status_code == 401
    auth_stream = client.get(f"{vid['video_url']}?token={tok}")
    assert auth_stream.status_code == 200
    auth_stream.close()


def test_2_invalid_video_format_rejected(video_app):
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    bad_ext = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(b"RIFF....AVI LIST"), "clip.avi")},
        content_type="multipart/form-data",
    )
    assert bad_ext.status_code == 400

    disguised = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(b"\x89PNG\r\n\x1a\nfakeimage"), "fake.mp4")},
        content_type="multipart/form-data",
    )
    assert disguised.status_code == 400


def test_3_corrupted_video_rejected(video_app):
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    # ISO BMFF ftyp header followed by corrupted garbage
    corrupt_mp4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + (b"\xff\x00\xaa\x55" * 128)
    res = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(corrupt_mp4), "corrupt.mp4")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 400
    # Ensure no orphaned files saved on failure
    assert list(Path(video_app.config["VIDEOS_UPLOAD_DIR"]).glob("*")) == []


def test_4_empty_video_rejected(video_app):
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    res = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(b""), "empty.mp4")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 400


def test_5_large_or_overlong_video_rejected(video_app, tmp_path):
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    # 1) Reject file exceeding configured size limit
    video_app.config["MAX_VIDEO_UPLOAD_MB"] = 1
    big_bytes = b"\x00\x00\x00\x18ftypisom" + (b"\x00" * (1024 * 1024 + 4096))
    oversized = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(big_bytes), "huge.mp4")},
        content_type="multipart/form-data",
    )
    assert oversized.status_code == 400

    # 2) Reject video exceeding MAX_VIDEO_DURATION_SECONDS
    video_app.config["MAX_VIDEO_UPLOAD_MB"] = 20
    video_app.config["MAX_VIDEO_DURATION_SECONDS"] = 2.0
    frames = [_make_road_frame(offset=i) for i in range(8)]
    long_bytes = _write_test_video(tmp_path / "overlong.mp4", frames, fps=2.0)  # 4.0s
    overlong = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(long_bytes), "overlong.mp4")},
        content_type="multipart/form-data",
    )
    assert overlong.status_code == 400
    assert "duration" in overlong.get_json()["error"].lower()


def test_6_7_8_tracking_multiple_same_and_two_separate_potholes(video_app, tmp_path, monkeypatch):
    """Covers tests 6, 7 & 8:
    - Same pothole shifting down across consecutive frames -> 1 grouped candidate
    - Two close potholes appearing in the same frames -> 2 distinct candidates (never merged!)
    """
    # Part A: Pure tracker verification for 1 moving pothole over 5 frames vs 2 side-by-side potholes
    same_pothole_dets = []
    for f_idx in range(5):
        y1 = 60.0 + f_idx * 14.0
        same_pothole_dets.append(
            {
                "id": f_idx + 1,
                "video_frame_id": f_idx + 1,
                "frame_index": f_idx * 2,
                "timestamp_seconds": float(f_idx),
                "damage_type": "Pothole",
                "confidence": 0.85 + 0.01 * f_idx,
                "bbox": [120.0, y1, 200.0, y1 + 48.0],
                "polygon": _poly_from_box(120.0, y1, 200.0, y1 + 48.0),
                "mask_area_ratio": 0.05,
                "predicted_severity": "High",
            }
        )
    grouped_one = track_detections_across_frames(same_pothole_dets, 320, 240, sample_interval_seconds=1.0)
    assert len(grouped_one) == 1
    assert grouped_one[0]["detection_count"] == 5
    assert grouped_one[0]["first_timestamp_seconds"] == 0.0
    assert grouped_one[0]["last_timestamp_seconds"] == 4.0

    # Two close potholes in same frames (must never collapse into 1!)
    two_close_dets = []
    did = 1
    for f_idx in range(4):
        y = 80.0 + f_idx * 8.0
        two_close_dets.append(
            {
                "id": did,
                "video_frame_id": f_idx + 1,
                "frame_index": f_idx * 2,
                "timestamp_seconds": float(f_idx),
                "damage_type": "Pothole",
                "confidence": 0.88,
                "bbox": [60.0, y, 120.0, y + 40.0],
                "polygon": _poly_from_box(60.0, y, 120.0, y + 40.0),
                "mask_area_ratio": 0.03,
                "predicted_severity": "Moderate",
            }
        )
        did += 1
        two_close_dets.append(
            {
                "id": did,
                "video_frame_id": f_idx + 1,
                "frame_index": f_idx * 2,
                "timestamp_seconds": float(f_idx),
                "damage_type": "Pothole",
                "confidence": 0.82,
                "bbox": [132.0, y, 192.0, y + 40.0],  # close right next to left pothole
                "polygon": _poly_from_box(132.0, y, 192.0, y + 40.0),
                "mask_area_ratio": 0.03,
                "predicted_severity": "Moderate",
            }
        )
        did += 1

    grouped_two = track_detections_across_frames(two_close_dets, 320, 240, sample_interval_seconds=1.0)
    assert len(grouped_two) == 2
    assert grouped_two[0]["detection_count"] == 4
    assert grouped_two[1]["detection_count"] == 4

    # Part B: End-to-end pipeline with stubbed detector returning 2 close potholes across 3 frames
    call_num = {"n": 0}

    def fake_detect(image_path: Path, annotated_output_path: Path, **_kw):
        idx = call_num["n"]
        call_num["n"] += 1
        img = cv2.imread(str(image_path))
        cv2.imwrite(str(annotated_output_path), img)
        y = 70.0 + idx * 10.0
        dets = [
            {
                "raw_class": "Road-Pothole",
                "class_name": "Pothole",
                "confidence": 0.91,
                "bbox": [40.0, y, 100.0, y + 42.0],
                "area_ratio": 0.035,
                "mask_area_ratio": 0.035,
                "has_mask": True,
                "polygon": _poly_from_box(40.0, y, 100.0, y + 42.0),
            },
            {
                "raw_class": "Road-Pothole",
                "class_name": "Pothole",
                "confidence": 0.84,
                "bbox": [112.0, y, 174.0, y + 42.0],
                "area_ratio": 0.035,
                "mask_area_ratio": 0.035,
                "has_mask": True,
                "polygon": _poly_from_box(112.0, y, 174.0, y + 42.0),
            },
        ]
        return {
            "status": "completed",
            "model_version": "pothole_segmentation_best.pt",
            "task": "segment",
            "detections": dets,
            "detection_count": 2,
            "annotated_image_created": True,
        }

    monkeypatch.setattr(detector_service, "detect", fake_detect)

    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    frames = [_make_road_frame(offset=i) for i in range(6)]
    mp4_bytes = _write_test_video(tmp_path / "multi.mp4", frames, fps=2.0)

    res = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(mp4_bytes), "multi.mp4"), "sync": "1"},
        content_type="multipart/form-data",
    )
    assert res.status_code == 201
    vid = res.get_json()["video"]
    assert vid["total_detections"] == 6
    assert len(vid["candidates"]) == 2
    # Permanent Damage table remains untouched until inspector confirms!
    with video_app.app_context():
        assert Damage.query.count() == 0


def test_9_missing_gps_and_manual_confirmation(video_app, tmp_path, monkeypatch):
    def fake_detect(image_path: Path, annotated_output_path: Path, **_kw):
        img = cv2.imread(str(image_path))
        cv2.imwrite(str(annotated_output_path), img)
        dets = [
            {
                "raw_class": "Road-Pothole",
                "class_name": "Pothole",
                "confidence": 0.89,
                "bbox": [80.0, 70.0, 170.0, 140.0],
                "area_ratio": 0.08,
                "mask_area_ratio": 0.08,
                "has_mask": True,
                "polygon": _poly_from_box(80.0, 70.0, 170.0, 140.0),
            }
        ]
        return {
            "status": "completed",
            "model_version": "pothole_segmentation_best.pt",
            "task": "segment",
            "detections": dets,
            "detection_count": 1,
            "annotated_image_created": True,
        }

    monkeypatch.setattr(detector_service, "detect", fake_detect)
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    frames = [_make_road_frame(offset=i) for i in range(4)]
    mp4_bytes = _write_test_video(tmp_path / "nogps.mp4", frames, fps=2.0)

    up = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(mp4_bytes), "nogps.mp4"), "sync": "1"},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    cand = up.get_json()["video"]["candidates"][0]
    assert cand["latitude"] is None
    assert cand["location_source"] == "unavailable"

    # Confirming without coordinates fails honestly (no fabricated GPS!)
    no_gps_confirm = client.post(
        f"/api/videos/candidates/{cand['id']}/confirm",
        headers=headers,
        json={},
    )
    assert no_gps_confirm.status_code == 400

    # Confirming with inspector manual coordinates creates Damage + Observation
    manual_confirm = client.post(
        f"/api/videos/candidates/{cand['id']}/confirm",
        headers=headers,
        json={
            "latitude": 23.2599,
            "longitude": 77.4126,
            "road_name": "VIP Road",
            "reviewed_severity": "Critical",
        },
    )
    assert manual_confirm.status_code == 201
    payload = manual_confirm.get_json()
    assert payload["damage"]["damage_code"].startswith("RS-")
    assert payload["observation"]["location_source"] == "manual"
    assert payload["observation"]["image_path"] is not None


def test_10_gpx_timestamp_mismatch_and_valid_sync(video_app, tmp_path, monkeypatch):
    def fake_detect(image_path: Path, annotated_output_path: Path, **_kw):
        img = cv2.imread(str(image_path))
        cv2.imwrite(str(annotated_output_path), img)
        dets = [
            {
                "raw_class": "Road-Pothole",
                "class_name": "Pothole",
                "confidence": 0.87,
                "bbox": [90.0, 90.0, 160.0, 145.0],
                "area_ratio": 0.05,
                "mask_area_ratio": 0.05,
                "has_mask": True,
                "polygon": _poly_from_box(90.0, 90.0, 160.0, 145.0),
            }
        ]
        return {
            "status": "completed",
            "model_version": "pothole_segmentation_best.pt",
            "task": "segment",
            "detections": dets,
            "detection_count": 1,
            "annotated_image_created": True,
        }

    monkeypatch.setattr(detector_service, "detect", fake_detect)
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    frames = [_make_road_frame(offset=i) for i in range(4)]
    mp4_bytes = _write_test_video(tmp_path / "gpx_test.mp4", frames, fps=2.0)

    gpx_xml = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="RoadSenseTest">
  <trk><trkseg>
    <trkpt lat="23.2300" lon="77.4300"><hdop>1.2</hdop><time>2026-10-01T10:00:00Z</time></trkpt>
    <trkpt lat="23.2320" lon="77.4320"><hdop>1.2</hdop><time>2026-10-01T10:00:10Z</time></trkpt>
  </trkseg></trk>
</gpx>""".encode("utf-8")

    # 1) Timestamp mismatch (recording window next day) -> GPS MUST NOT be forced
    mismatch = client.post(
        "/api/videos/upload",
        headers=headers,
        data={
            "video": (io.BytesIO(mp4_bytes), "mismatch.mp4"),
            "gpx": (io.BytesIO(gpx_xml), "track.gpx"),
            "recording_start_time": "2026-10-02T10:00:00Z",
            "sync": "1",
        },
        content_type="multipart/form-data",
    )
    assert mismatch.status_code == 201
    m_data = mismatch.get_json()
    assert m_data["gps_sync"]["status"] == "timestamp_mismatch"
    assert m_data["video"]["location_source"] == "unavailable"
    assert m_data["video"]["candidates"][0]["latitude"] is None

    # 2) Properly aligned recording start time -> interpolates accurate GPX coordinates
    synced = client.post(
        "/api/videos/upload",
        headers=headers,
        data={
            "video": (io.BytesIO(mp4_bytes), "synced.mp4"),
            "gpx": (io.BytesIO(gpx_xml), "track.gpx"),
            "recording_start_time": "2026-10-01T10:00:00Z",
            "sync": "1",
        },
        content_type="multipart/form-data",
    )
    assert synced.status_code == 201
    s_data = synced.get_json()
    assert s_data["gps_sync"]["status"] == "synced"
    assert s_data["video"]["location_source"] == "gpx_track"
    c_synced = s_data["video"]["candidates"][0]
    assert 23.2300 <= c_synced["latitude"] <= 23.2320
    assert c_synced["gps_accuracy_meters"] == pytest.approx(6.0, abs=0.1)


def test_11_12_interrupted_processing_failed_and_retry(video_app, tmp_path, monkeypatch):
    def fake_detect(image_path: Path, annotated_output_path: Path, **_kw):
        img = cv2.imread(str(image_path))
        cv2.imwrite(str(annotated_output_path), img)
        dets = [
            {
                "raw_class": "Road-Pothole",
                "class_name": "Pothole",
                "confidence": 0.90,
                "bbox": [100.0, 80.0, 175.0, 140.0],
                "area_ratio": 0.055,
                "mask_area_ratio": 0.055,
                "has_mask": True,
                "polygon": _poly_from_box(100.0, 80.0, 175.0, 140.0),
            }
        ]
        return {
            "status": "completed",
            "model_version": "pothole_segmentation_best.pt",
            "task": "segment",
            "detections": dets,
            "detection_count": 1,
            "annotated_image_created": True,
        }

    import app.routes.videos as videos_routes
    monkeypatch.setattr(videos_routes, "submit_video_job", lambda _app, _vid_id: None)
    monkeypatch.setattr(detector_service, "detect", fake_detect)
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    frames = [_make_road_frame(offset=i) for i in range(8)]
    mp4_bytes = _write_test_video(tmp_path / "resume.mp4", frames, fps=2.0)

    up = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(mp4_bytes), "resume.mp4")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    vid_id = up.get_json()["video"]["id"]

    with video_app.app_context():
        vid = db.session.get(VideoInspection, vid_id)
        partial = process_video_job(vid_id, max_frames_per_run=2)
        assert partial["status"] == "Failed"
        assert partial["interrupted"] is True
        db.session.refresh(vid)
        assert vid.frames_extracted == 2
        checkpoint_idx = vid.last_processed_frame_idx
        assert checkpoint_idx >= 2

    # Retry synchronously via API endpoint -> resumes cleanly from checkpoint without duplicating frames!
    retry_res = client.post(f"/api/videos/{vid_id}/retry?sync=1", headers=headers)
    assert retry_res.status_code == 200
    repaired_vid = retry_res.get_json()["video"]
    assert repaired_vid["status"] == "Completed"
    assert repaired_vid["retry_count"] >= 1
    assert repaired_vid["frames_extracted"] == 4
    assert len(repaired_vid["candidates"]) == 1


def test_real_yolo_video_inference_if_weights_present(video_app, tmp_path):
    """Run real YOLOv8 weights over an actual video file if local weights exist."""
    real_weights = BACKEND_DIR / "model_weights" / "pothole_segmentation_best.pt"
    if not real_weights.is_file():
        pytest.skip("Real pothole_segmentation_best.pt not present.")

    video_app.config["MODEL_WEIGHTS_DIR"] = BACKEND_DIR / "model_weights"
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    frames = [_make_road_frame(640, 480, offset=i) for i in range(4)]
    mp4_bytes = _write_test_video(tmp_path / "real_model.mp4", frames, fps=2.0)

    res = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(mp4_bytes), "real_model.mp4"), "sync": "1"},
        content_type="multipart/form-data",
    )
    assert res.status_code == 201
    vid = res.get_json()["video"]
    assert vid["status"] == "Completed"
    assert vid["model_version"] == "pothole_segmentation_best.pt"


def test_duplicate_frames_skipped_and_webm_supported(video_app, tmp_path):
    """Identical stationary frames are skipped cleanly and WebM VP8 videos are accepted."""
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    static_frame = _make_road_frame(320, 240, offset=0)
    frames = [static_frame.copy() for _ in range(8)]  # 4s identical clip @ 2 fps
    webm_bytes = _write_test_video(tmp_path / "static.webm", frames, fps=2.0, fourcc="VP80")

    res = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(webm_bytes), "static.webm"), "sync": "1"},
        content_type="multipart/form-data",
    )
    assert res.status_code == 201
    vid = res.get_json()["video"]
    assert vid["status"] == "Completed"
    assert vid["frames_extracted"] >= 4
    assert vid["frames_processed"] == 1
    assert vid["frames_skipped_duplicate"] >= 3


def test_duplicate_video_upload_prevented_and_member_frames_returned(video_app, tmp_path, monkeypatch):
    """Uploading the exact same video & settings twice prevents duplicate processing,
    and candidates include their full list of associated member_frames."""
    call_num = {"n": 0}

    def fake_detect(image_path: Path, annotated_output_path: Path, **_kw):
        idx = call_num["n"]
        call_num["n"] += 1
        img = cv2.imread(str(image_path))
        cv2.imwrite(str(annotated_output_path), img)
        y = 70.0 + idx * 12.0
        return {
            "status": "completed",
            "model_version": "pothole_segmentation_best.pt",
            "task": "segment",
            "detections": [
                {
                    "raw_class": "Road-Pothole",
                    "class_name": "Pothole",
                    "confidence": 0.88,
                    "bbox": [90.0, y, 165.0, y + 48.0],
                    "area_ratio": 0.045,
                    "mask_area_ratio": 0.045,
                    "has_mask": True,
                    "polygon": _poly_from_box(90.0, y, 165.0, y + 48.0),
                }
            ],
            "detection_count": 1,
            "annotated_image_created": True,
        }

    monkeypatch.setattr(detector_service, "detect", fake_detect)
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    frames = [_make_road_frame(offset=i) for i in range(6)]
    mp4_bytes = _write_test_video(tmp_path / "dup.mp4", frames, fps=2.0)

    first = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(mp4_bytes), "dup.mp4"), "sync": "1"},
        content_type="multipart/form-data",
    )
    assert first.status_code == 201
    v1 = first.get_json()["video"]
    assert v1["file_hash"]
    assert len(v1["candidates"]) == 1
    cand = v1["candidates"][0]
    assert len(cand["member_frames"]) == 3
    assert cand["member_frames"][0]["frame_url"] is not None
    assert cand["member_frames"][0]["annotated_frame_url"] is not None

    # Second identical upload should reuse v1 instead of reprocessing
    second = client.post(
        "/api/videos/upload",
        headers=headers,
        data={"video": (io.BytesIO(mp4_bytes), "dup_copy.mp4"), "sync": "1"},
        content_type="multipart/form-data",
    )
    assert second.status_code == 200
    s_json = second.get_json()
    assert s_json["duplicate_prevented"] is True
    assert s_json["video"]["id"] == v1["id"]
    with video_app.app_context():
        assert VideoInspection.query.count() == 1


def test_automatic_inspection_rules_summary_and_manual_overrides(video_app, tmp_path, monkeypatch):
    """Verifies multi-factor Automatic Inspection classification, summary counts,
    no confidence-only auto-accept, uncertain preservation, and manual Inspector overrides."""
    call_num = {"n": 0}

    def fake_detect(image_path: Path, annotated_output_path: Path, **_kw):
        idx = call_num["n"]
        call_num["n"] += 1
        img = cv2.imread(str(image_path))
        cv2.imwrite(str(annotated_output_path), img)
        dets = [
            # Strong pothole consistently present across all 3 sampled frames -> Automatically Accepted
            {
                "raw_class": "Road-Pothole",
                "class_name": "Pothole",
                "confidence": 0.89,
                "bbox": [40.0, 50.0 + idx * 8.0, 120.0, 110.0 + idx * 8.0],
                "area_ratio": 0.06,
                "mask_area_ratio": 0.06,
                "has_mask": True,
                "polygon": _poly_from_box(40.0, 50.0 + idx * 8.0, 120.0, 110.0 + idx * 8.0),
            }
        ]
        if idx == 1:
            # High-confidence single-frame detection without segmentation mask -> Needs Manual Review (never auto-accepted by confidence alone!)
            dets.append(
                {
                    "raw_class": "Crack",
                    "class_name": "Longitudinal Crack",
                    "confidence": 0.94,
                    "bbox": [190.0, 30.0, 240.0, 110.0],
                    "area_ratio": 0.05,
                    "mask_area_ratio": 0.05,
                    "has_mask": False,
                    "polygon": [],
                }
            )
            # Tiny low-confidence noise speck -> Automatically Rejected
            dets.append(
                {
                    "raw_class": "Road-Pothole",
                    "class_name": "Pothole",
                    "confidence": 0.24,
                    "bbox": [275.0, 180.0, 282.0, 186.0],
                    "area_ratio": 0.0005,
                    "mask_area_ratio": 0.0005,
                    "has_mask": False,
                    "polygon": [],
                }
            )
        return {
            "status": "completed",
            "model_version": "pothole_segmentation_best.pt",
            "task": "segment",
            "detections": dets,
            "detection_count": len(dets),
            "annotated_image_created": True,
        }

    monkeypatch.setattr(detector_service, "detect", fake_detect)
    client = video_app.test_client()
    tok = _auth_token(client)
    headers = {"Authorization": f"Bearer {tok}"}

    frames = [_make_road_frame(offset=i) for i in range(6)]
    mp4_bytes = _write_test_video(tmp_path / "auto_eval.mp4", frames, fps=2.0)

    up = client.post(
        "/api/videos/upload",
        headers=headers,
        data={
            "video": (io.BytesIO(mp4_bytes), "auto_eval.mp4"),
            "auto_inspect": "1",
            "latitude": "23.2512",
            "longitude": "77.4105",
            "road_name": "Station Road",
            "sync": "1",
        },
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    vid = up.get_json()["video"]
    summary = vid["auto_inspection_summary"]
    assert summary is not None
    assert summary["total_candidates"] == 3
    assert summary["automatically_accepted"] == 1
    assert summary["needs_manual_review"] == 1
    assert summary["automatically_rejected"] == 1
    assert summary["processing_status"] == "Completed"

    cands = {c["candidate_code"]: c for c in vid["candidates"]}
    auto_ok = [c for c in cands.values() if c["status"] == "Automatically Accepted"][0]
    needs_rev = [c for c in cands.values() if c["status"] == "Needs Manual Review"][0]
    auto_rej = [c for c in cands.values() if c["status"] == "Rejected"][0]

    assert auto_ok["decision_source"] == "AI"
    assert auto_ok["auto_decision"] == "Automatically Accepted"
    assert needs_rev["max_confidence"] == pytest.approx(0.94, abs=0.01)
    assert needs_rev["decision_source"] == "AI"
    assert "insufficient" in needs_rev["auto_decision_reason"].lower() or "frame" in needs_rev["auto_decision_reason"].lower()
    assert auto_rej["decision_source"] == "AI"
    assert auto_rej["auto_decision"] == "Rejected"

    # Manual Inspector override: accept/override single-frame crack with edited category & severity
    conf_res = client.post(
        f"/api/videos/candidates/{needs_rev['id']}/confirm",
        headers=headers,
        json={
            "damage_type": "Alligator Cracking",
            "reviewed_severity": "High",
            "notes": "Verified by sequential inspector override.",
        },
    )
    assert conf_res.status_code == 201
    conf_data = conf_res.get_json()
    assert conf_data["candidate"]["status"] == "Confirmed"
    assert conf_data["candidate"]["decision_source"] == "Inspector"
    assert conf_data["candidate"]["reviewed_damage_type"] == "Alligator Cracking"
    assert conf_data["candidate"]["reviewed_severity"] == "High"
    assert conf_data["candidate"]["auto_decision"] == "Needs Manual Review"
    assert conf_data["damage"]["damage_type"] == "Alligator Cracking"

    # Manual Inspector override on AI-rejected candidate -> reopen then reject explicitly as Inspector
    reopen_res = client.post(
        f"/api/videos/candidates/{auto_rej['id']}/override",
        headers=headers,
        json={"status": "Needs Manual Review", "review_notes": "Double checking shadow spot."},
    )
    assert reopen_res.status_code == 200
    assert reopen_res.get_json()["candidate"]["status"] == "Needs Manual Review"
    assert reopen_res.get_json()["candidate"]["decision_source"] == "Inspector"

    rej_res = client.post(
        f"/api/videos/candidates/{auto_rej['id']}/reject",
        headers=headers,
        json={"review_notes": "Confirmed false positive shadow."},
    )
    assert rej_res.status_code == 200
    assert rej_res.get_json()["candidate"]["status"] == "Rejected"
    assert rej_res.get_json()["candidate"]["decision_source"] == "Inspector"
    assert rej_res.get_json()["candidate"]["auto_decision"] == "Rejected"

    # Re-running automatic inspection preserves Inspector decisions without overwriting!
    rerun = client.post(f"/api/videos/{vid['id']}/auto-inspect", headers=headers)
    assert rerun.status_code == 200
    after_cands = {c["id"]: c for c in rerun.get_json()["video"]["candidates"]}
    assert after_cands[needs_rev["id"]]["status"] == "Confirmed"
    assert after_cands[needs_rev["id"]]["decision_source"] == "Inspector"
    assert after_cands[auto_rej["id"]]["decision_source"] == "Inspector"


def test_uncertain_tracking_candidate_always_needs_manual_review(video_app, tmp_path, monkeypatch):
    """Uncertain tracking candidates must always map to Needs Manual Review in auto inspection."""
    with video_app.app_context():
        vid = VideoInspection(
            video_code="VID-UNCERTAIN-01",
            original_filename="uncertain.mp4",
            video_path="uncertain.mp4",
            duration_seconds=5.0,
            fps=2.0,
            width=640,
            height=480,
            total_frames=10,
            status="Completed",
        )
        db.session.add(vid)
        db.session.flush()
        cand = VideoDamageCandidate(
            video_inspection_id=vid.id,
            candidate_code="CAND-01",
            damage_type="Pothole",
            predicted_severity="High",
            max_confidence=0.91,
            avg_confidence=0.88,
            detection_count=3,
            first_frame_index=0,
            last_frame_index=4,
            first_timestamp_seconds=0.0,
            last_timestamp_seconds=2.0,
            representative_bbox_json=json.dumps([100.0, 100.0, 220.0, 190.0]),
            representative_polygon_json=json.dumps(_poly_from_box(100.0, 100.0, 220.0, 190.0)),
            representative_detection_json=json.dumps({"has_mask": True, "mask_area_ratio": 0.04}),
            tracking_confidence="Uncertain",
            tracking_notes="Split candidate due to sudden bounding-box shift.",
            status="Pending Review",
        )
        db.session.add(cand)
        db.session.commit()
        vid_id = vid.id
        cand_id = cand.id

    client = video_app.test_client()
    tok = _auth_token(client)
    res = client.post(
        f"/api/videos/{vid_id}/auto-inspect",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert res.status_code == 200
    updated = [c for c in res.get_json()["video"]["candidates"] if c["id"] == cand_id][0]
    assert updated["status"] == "Needs Manual Review"
    assert updated["auto_decision"] == "Needs Manual Review"
    assert "uncertain" in updated["auto_decision_reason"].lower()
