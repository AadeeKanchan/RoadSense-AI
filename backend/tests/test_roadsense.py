import io
import os
import sys
from pathlib import Path
import cv2
import numpy as np
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from app.extensions import db
from app.services import create_user_account
from app.utils.security import reset_rate_limits


def _make_road_image_bytes(rough: bool = True) -> bytes:
    """Create a synthetic BGR JPEG image in memory using OpenCV."""
    img = np.full((320, 480, 3), 90, dtype=np.uint8)
    if rough:
        # Simulate dark irregular pothole/crack patch
        cv2.circle(img, (240, 160), 55, (28, 28, 30), -1)
        cv2.line(img, (150, 140), (330, 190), (20, 20, 22), 3)
        cv2.rectangle(img, (200, 130), (280, 185), (42, 42, 45), 2)
    else:
        # Smooth patched asphalt surface
        cv2.circle(img, (240, 160), 60, (72, 72, 74), -1)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


@pytest.fixture()
def test_app(tmp_path):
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
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
            "OBSERVATIONS_UPLOAD_DIR": obs_dir,
            "REPAIRS_UPLOAD_DIR": rep_dir,
            "MODEL_WEIGHTS_DIR": weights_dir,
        }
    )

    with app.app_context():
        create_user_account("Admin User", "admin@test.local", "Password123!", role="ADMIN")
        create_user_account("Inspector User", "inspector@test.local", "Password123!", role="INSPECTOR")
        create_user_account("Crew User", "crew@test.local", "Password123!", role="MAINTENANCE")
        create_user_account("Citizen User", "public@test.local", "Password123!", role="PUBLIC")

    yield app


def _login(client, email: str, password: str = "Password123!") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    token = res.get_json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_auth_and_rbac(test_app):
    client = test_app.test_client()

    # Cannot self-register as ADMIN
    r = client.post(
        "/api/auth/register",
        json={
            "name": "Fake Admin",
            "email": "fake@test.local",
            "password": "Password123!",
            "role": "ADMIN",
        },
    )
    assert r.status_code == 403

    # Valid registration as INSPECTOR works
    r = client.post(
        "/api/auth/register",
        json={
            "name": "New Inspector",
            "email": "newinsp@test.local",
            "password": "Password123!",
            "role": "INSPECTOR",
        },
    )
    assert r.status_code == 201
    assert r.get_json()["user"]["role"] == "INSPECTOR"

    # Unauthenticated request rejected
    assert client.get("/api/damages").status_code == 401

    # Non-admin cannot access /api/users
    insp_headers = _login(client, "inspector@test.local")
    assert client.get("/api/users", headers=insp_headers).status_code == 403

    admin_headers = _login(client, "admin@test.local")
    assert client.get("/api/users", headers=admin_headers).status_code == 200


def test_upload_validation_and_honest_missing_weights(test_app):
    client = test_app.test_client()
    headers = _login(client, "inspector@test.local")

    # Model status honestly reports weights_missing
    status_res = client.get("/api/detections/models", headers=headers)
    assert status_res.status_code == 200
    assert status_res.get_json()["status"] == "weights_missing"

    # Reject invalid extension
    bad_ext = client.post(
        "/api/detections/analyze",
        headers=headers,
        data={"image": (io.BytesIO(b"hello"), "script.exe")},
        content_type="multipart/form-data",
    )
    assert bad_ext.status_code == 400

    # Reject corrupted bytes disguised as .jpg
    bad_bytes = client.post(
        "/api/detections/analyze",
        headers=headers,
        data={"image": (io.BytesIO(b"not-an-image"), "fake.jpg")},
        content_type="multipart/form-data",
    )
    assert bad_bytes.status_code == 400

    # Valid JPEG upload succeeds and returns zero fabricated detections
    img_bytes = _make_road_image_bytes(rough=True)
    ok_res = client.post(
        "/api/detections/analyze",
        headers=headers,
        data={"image": (io.BytesIO(img_bytes), "pothole.jpg")},
        content_type="multipart/form-data",
    )
    assert ok_res.status_code == 200
    payload = ok_res.get_json()
    assert payload["status"] == "weights_missing"
    assert payload["detections"] == []
    assert payload["image_path"].endswith(".jpg")

    # Path traversal blocked on upload serving
    trav = client.get("/api/uploads/observations/..%2Ftest.db")
    assert trav.status_code == 404


def test_full_damage_matching_repair_verification_and_recurrence_workflow(test_app):
    client = test_app.test_client()
    insp_headers = _login(client, "inspector@test.local")
    crew_headers = _login(client, "crew@test.local")

    # 1. Analyze / register before-image
    before_bytes = _make_road_image_bytes(rough=True)
    up_res = client.post(
        "/api/detections/analyze",
        headers=insp_headers,
        data={"image": (io.BytesIO(before_bytes), "road_before.jpg")},
        content_type="multipart/form-data",
    )
    assert up_res.status_code == 200
    img_path = up_res.get_json()["image_path"]

    # 2. Create permanent Damage record
    create_res = client.post(
        "/api/damages",
        headers=insp_headers,
        json={
            "latitude": 23.2313,
            "longitude": 77.4326,
            "damage_type": "Pothole",
            "predicted_severity": "High",
            "reviewed_severity": "Critical",
            "severity_change_reason": "Deep lane hazard",
            "image_path": img_path,
            "road_name": "Hoshangabad Road",
            "notes": "Initial observation",
        },
    )
    assert create_res.status_code == 201
    dmg = create_res.get_json()["damage"]
    dmg_id = dmg["id"]
    assert dmg["damage_code"].startswith("RS-")

    # 3. Check matching candidates for nearby observation (~5m away)
    match_res = client.post(
        "/api/damages/match-candidates",
        headers=insp_headers,
        json={
            "latitude": 23.23134,
            "longitude": 77.43262,
            "damage_type": "Pothole",
            "image_path": img_path,
        },
    )
    assert match_res.status_code == 200
    candidates = match_res.get_json()["candidates"]
    assert len(candidates) >= 1
    assert candidates[0]["damage_id"] == dmg_id
    assert candidates[0]["recommended_match"] is True

    # 4. Initiate repair
    init_res = client.post(
        "/api/repairs/initiate",
        headers=crew_headers,
        json={"damage_id": dmg_id, "notes": "Crew dispatched"},
    )
    assert init_res.status_code == 201
    repair_id = init_res.get_json()["repair"]["id"]

    # 5. Submit after-repair image and run OpenCV comparison
    after_bytes = _make_road_image_bytes(rough=False)
    sub_res = client.post(
        f"/api/repairs/{repair_id}/submit",
        headers=crew_headers,
        data={
            "after_image": (io.BytesIO(after_bytes), "road_after.jpg"),
            "notes": "Hot mix asphalt patch applied",
        },
        content_type="multipart/form-data",
    )
    assert sub_res.status_code == 200
    rep_data = sub_res.get_json()["repair"]
    assert rep_data["diff_image_url"] is not None
    assert rep_data["comparison_metrics"]["ssim_score"] is not None
    assert rep_data["verification_status"] != "Verified by Inspector"

    # Maintenance crew cannot self-verify repair
    forbidden_verify = client.post(
        f"/api/repairs/{repair_id}/verify",
        headers=crew_headers,
        json={"decision": "approve"},
    )
    assert forbidden_verify.status_code == 403

    # 6. Inspector verifies repair
    ver_res = client.post(
        f"/api/repairs/{repair_id}/verify",
        headers=insp_headers,
        json={"decision": "approve", "damage_status": "Monitoring", "verification_notes": "Patch looks even"},
    )
    assert ver_res.status_code == 200
    assert ver_res.get_json()["damage"]["status"] == "Monitoring"

    # 7. Later observation merged into same Damage ID triggers Recurrence
    rec_res = client.post(
        "/api/damages",
        headers=insp_headers,
        json={
            "latitude": 23.23131,
            "longitude": 77.43261,
            "damage_type": "Pothole",
            "predicted_severity": "High",
            "merge_damage_id": dmg_id,
            "notes": "Patch raveled after rainfall",
        },
    )
    assert rec_res.status_code == 200
    rec_payload = rec_res.get_json()
    assert rec_payload["recurrence_triggered"] is True
    assert rec_payload["damage"]["status"] == "Recurring"
    assert rec_payload["damage"]["recurrence_count"] == 1

    # 8. Analytics & Reports reflect the live DB records
    ov = client.get("/api/analytics/overview", headers=insp_headers)
    assert ov.status_code == 200
    assert ov.get_json()["kpis"]["recurring_defects"] == 1

    csv_res = client.get("/api/reports/export?format=csv", headers=insp_headers)
    assert csv_res.status_code == 200
    assert b"RS-000001" in csv_res.data

    pdf_res = client.get("/api/reports/export?format=pdf", headers=insp_headers)
    assert pdf_res.status_code == 200
    assert pdf_res.data.startswith(b"%PDF")


def test_reverse_geocoding_and_gps_metadata_persistence(test_app, monkeypatch):
    from app.services import geocoding

    geocoding.clear_geocoding_cache()
    client = test_app.test_client()
    insp_headers = _login(client, "inspector@test.local")

    # Unauthenticated request is rejected
    assert client.get("/api/geo/reverse-geocode?lat=23.2313&lon=77.4326").status_code == 401

    # Invalid coordinates rejected
    bad_coord = client.get("/api/geo/reverse-geocode?lat=999&lon=77.43", headers=insp_headers)
    assert bad_coord.status_code == 400

    # Mock Nominatim response with missing postcode to test graceful partial extraction + cache
    call_counter = {"count": 0}

    class FakeResp:
        ok = True
        status_code = 200

        def json(self):
            return {
                "display_name": "Hoshangabad Road, MP Nagar, Bhopal, Madhya Pradesh, India",
                "address": {
                    "road": "Hoshangabad Road",
                    "suburb": "MP Nagar",
                    "city": "Bhopal",
                    "state_district": "Bhopal",
                    "state": "Madhya Pradesh",
                    "country": "India",
                },
            }

    def fake_get(*args, **kwargs):
        call_counter["count"] += 1
        assert "User-Agent" in kwargs.get("headers", {})
        return FakeResp()

    monkeypatch.setattr(geocoding.requests, "get", fake_get)

    r1 = client.get("/api/geo/reverse-geocode?lat=23.231301&lon=77.432601", headers=insp_headers)
    assert r1.status_code == 200
    body1 = r1.get_json()
    assert body1["address"]["road"] == "Hoshangabad Road"
    assert body1["address"]["postcode"] is None
    assert "postcode" in body1["address"]["missing_fields"]
    assert body1["address"]["cached"] is False

    # Second call at same 5-decimal coord hits cache without another HTTP call
    r2 = client.get("/api/geo/reverse-geocode?lat=23.231304&lon=77.432604", headers=insp_headers)
    assert r2.status_code == 200
    assert r2.get_json()["address"]["cached"] is True
    assert call_counter["count"] == 1

    # Save observation with GPS accuracy, timestamp, and address metadata
    create_res = client.post(
        "/api/damages",
        headers=insp_headers,
        json={
            "latitude": 23.231301,
            "longitude": 77.432601,
            "gps_accuracy_meters": 14.5,
            "gps_timestamp": "2026-12-10T02:50:00Z",
            "address": body1["address"],
            "damage_type": "Pothole",
            "predicted_severity": "Moderate",
            "road_name": "Hoshangabad Road",
            "ward_or_zone": "MP Nagar",
        },
    )
    assert create_res.status_code == 201
    dmg_id = create_res.get_json()["damage"]["id"]

    detail_res = client.get(f"/api/damages/{dmg_id}", headers=insp_headers)
    assert detail_res.status_code == 200
    detail = detail_res.get_json()
    assert detail["gps_accuracy_meters"] == 14.5
    assert detail["address"]["city"] == "Bhopal"
    assert detail["observations"][0]["gps_accuracy_meters"] == 14.5
    assert detail["observations"][0]["gps_timestamp"] is not None
    assert detail["observations"][0]["address"]["road"] == "Hoshangabad Road"


def test_segmentation_severity_and_label_normalization():
    from app.ai.severity import estimate_severity, normalize_damage_type

    assert normalize_damage_type("Road-Pothole") == "Pothole"
    sev = estimate_severity(
        [
            {
                "class_name": "Pothole",
                "confidence": 0.85,
                "bbox": [100, 100, 300, 300],
                "mask_area_ratio": 0.05,
                "has_mask": True,
            }
        ],
        640,
        640,
    )
    assert sev["predicted_severity"] in ("Moderate", "High", "Critical")
    assert "segmentation mask" in sev["disclaimer"]


def test_bulk_delete_damages_rbac_and_cascade(test_app):
    from app.models import Damage, Notification, Observation

    client = test_app.test_client()
    admin_headers = _login(client, "admin@test.local")
    insp_headers = _login(client, "inspector@test.local")

    created_ids = []
    for idx in range(3):
        r = client.post(
            "/api/damages",
            headers=insp_headers,
            json={
                "latitude": 23.2500 + idx * 0.002,
                "longitude": 77.4100 + idx * 0.002,
                "damage_type": "Pothole",
                "predicted_severity": "High",
                "road_name": f"Test Road {idx + 1}",
            },
        )
        assert r.status_code == 201
        created_ids.append(r.get_json()["damage"]["id"])

    # Non-admin cannot bulk delete
    forbid = client.post(
        "/api/damages/bulk-delete",
        headers=insp_headers,
        json={"damage_ids": created_ids[:2]},
    )
    assert forbid.status_code == 403

    # Empty list rejected
    bad = client.post(
        "/api/damages/bulk-delete",
        headers=admin_headers,
        json={"damage_ids": []},
    )
    assert bad.status_code == 400

    # Admin deletes first 2 records at once; 3rd remains intact
    ok = client.post(
        "/api/damages/bulk-delete",
        headers=admin_headers,
        json={"damage_ids": created_ids[:2]},
    )
    assert ok.status_code == 200
    payload = ok.get_json()
    assert payload["deleted_count"] == 2
    assert len(payload["deleted_codes"]) == 2

    with test_app.app_context():
        remaining = Damage.query.all()
        assert len(remaining) == 1
        assert remaining[0].id == created_ids[2]
        assert Observation.query.filter(Observation.damage_id.in_(created_ids[:2])).count() == 0
        assert Notification.query.filter(Notification.related_damage_id.in_(created_ids[:2])).count() == 0
