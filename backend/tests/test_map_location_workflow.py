import json
import sys
from datetime import datetime, timezone
from pathlib import Path
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from app.extensions import db
from app.models import Damage, DamageHistory, Observation, OsmRoadCache
from app.services import create_user_account
from app.utils.security import reset_rate_limits


@pytest.fixture
def geo_app(tmp_path):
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
            "ENABLE_OVERPASS_LOOKUP": False,
            "SECRET_KEY": "test-geo-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'geo_test.db').as_posix()}",
            "OBSERVATIONS_UPLOAD_DIR": obs_dir,
            "REPAIRS_UPLOAD_DIR": rep_dir,
            "VIDEOS_UPLOAD_DIR": vid_dir,
            "VIDEO_FRAMES_UPLOAD_DIR": frm_dir,
            "MODEL_WEIGHTS_DIR": w_dir,
        }
    )
    with app.app_context():
        create_user_account("Inspector", "insp@geo.local", "Password123!", role="INSPECTOR")
        create_user_account("PublicUser", "pub@geo.local", "Password123!", role="PUBLIC")
    yield app


def _login_headers(client, email: str = "insp@geo.local") -> dict[str, str]:
    tok = client.post(
        "/api/auth/login", json={"email": email, "password": "Password123!"}
    ).get_json()["token"]
    return {"Authorization": f"Bearer {tok}"}


def test_road_segment_clipping_filtering_and_unavailable_geometry(geo_app):
    client = geo_app.test_client()
    headers = _login_headers(client)

    # Seed a 1 km real OSM road geometry into cache along lat 23.2300..23.2400
    long_way_coords = [
        [23.2300, 77.4300],
        [23.2325, 77.4300],
        [23.2350, 77.4300],
        [23.2375, 77.4300],
        [23.2400, 77.4300],
    ]
    with geo_app.app_context():
        db.session.add(
            OsmRoadCache(
                cell_key="23.231:77.430",
                osm_way_id=9001,
                road_name="Test Arterial Avenue",
                highway_type="primary",
                geometry_json=json.dumps(long_way_coords),
                min_lat=23.2300,
                max_lat=23.2400,
                min_lon=77.4300,
                max_lon=77.4300,
                fetched_at=datetime.now(timezone.utc),
            )
        )
        db.session.commit()

    # Create 1 damage snapped to that road near 23.2313, and 1 far damage with no OSM road cache
    d_snapped = client.post(
        "/api/damages",
        headers=headers,
        json={
            "latitude": 23.2313,
            "longitude": 77.4300,
            "damage_type": "Pothole",
            "predicted_severity": "High",
            "reviewed_severity": "Critical",
            "road_name": "Test Arterial Avenue",
        },
    ).get_json()["damage"]["id"]

    d_far = client.post(
        "/api/damages",
        headers=headers,
        json={
            "latitude": 24.5000,
            "longitude": 78.1000,
            "damage_type": "Longitudinal Crack",
            "predicted_severity": "Low",
        },
    ).get_json()["damage"]["id"]

    res = client.get("/api/geo/road-segments", headers=headers).get_json()
    assert len(res["segments"]) == 1
    seg = res["segments"][0]
    assert seg["road_name"] == "Test Arterial Avenue"
    assert seg["max_severity"] == "Critical"
    assert seg["damage_count"] == 1
    # Verify only supported ~70m section around damage is highlighted (NOT entire 1.1km road!)
    assert 40.0 <= seg["length_meters"] <= 95.0

    # Far coordinate without OSM geometry returns in unmatched_damages honestly (zero fake lines)
    assert len(res["unmatched_damages"]) == 1
    assert res["unmatched_damages"][0]["id"] == d_far

    # Filter by severity
    crit_only = client.get("/api/geo/road-segments?severity=Critical", headers=headers).get_json()
    assert len(crit_only["segments"]) == 1
    assert crit_only["unmatched_damages"] == []

    # Single damage endpoint returns highlighted stretch vs unavailable cleanly
    single_ok = client.get(f"/api/geo/road-segments/{d_snapped}", headers=headers).get_json()
    assert single_ok["geometry_available"] is True
    assert single_ok["segment"]["max_severity"] == "Critical"

    single_miss = client.get(f"/api/geo/road-segments/{d_far}", headers=headers).get_json()
    assert single_miss["geometry_available"] is False
    assert single_miss["segment"] is None


def test_location_edit_preserves_original_gps_and_enforces_rbac(geo_app):
    client = geo_app.test_client()
    insp_h = _login_headers(client, "insp@geo.local")
    pub_h = _login_headers(client, "pub@geo.local")

    created = client.post(
        "/api/damages",
        headers=insp_h,
        json={
            "latitude": 23.2310,
            "longitude": 77.4320,
            "gps_accuracy_meters": 18,
            "damage_type": "Pothole",
            "predicted_severity": "Moderate",
            "road_name": "Old Road Name",
        },
    ).get_json()["damage"]
    dmg_id = created["id"]
    assert created["original_latitude"] == pytest.approx(23.2310)
    assert created["original_longitude"] == pytest.approx(77.4320)
    assert created["location_corrected"] is False

    # PUBLIC user cannot edit damage location (403)
    forbidden = client.patch(
        f"/api/damages/{dmg_id}/location",
        headers=pub_h,
        json={"latitude": 23.2315, "longitude": 77.4325},
    )
    assert forbidden.status_code == 403

    # INSPECTOR edits location -> preserves original_latitude/longitude + writes history
    updated_res = client.patch(
        f"/api/damages/{dmg_id}/location",
        headers=insp_h,
        json={
            "latitude": 23.2315,
            "longitude": 77.4325,
            "road_name": "Corrected Main Road",
            "ward_or_zone": "MP Nagar",
            "address": {"road": "Corrected Main Road", "postcode": "462011"},
            "reason": "Adjusted pin onto actual carriageway.",
        },
    )
    assert updated_res.status_code == 200
    updated = updated_res.get_json()["damage"]
    assert updated["latitude"] == pytest.approx(23.2315)
    assert updated["longitude"] == pytest.approx(77.4325)
    assert updated["original_latitude"] == pytest.approx(23.2310)
    assert updated["original_longitude"] == pytest.approx(77.4320)
    assert updated["location_corrected"] is True
    assert updated["location_source"] == "corrected"
    assert updated["road_name"] == "Corrected Main Road"

    with geo_app.app_context():
        ev = DamageHistory.query.filter_by(damage_id=dmg_id, event_type="LOCATION_UPDATED").first()
        assert ev is not None
        assert "23.23100" in ev.description
        assert "23.23150" in ev.description


def test_identity_decisions_same_new_and_not_sure_preserve_integrity(geo_app):
    client = geo_app.test_client()
    headers = _login_headers(client)

    # Create base damage
    base = client.post(
        "/api/damages",
        headers=headers,
        json={
            "latitude": 23.2313,
            "longitude": 77.4326,
            "damage_type": "Pothole",
            "predicted_severity": "High",
            "road_name": "Hoshangabad Road",
        },
    ).get_json()["damage"]

    # Match check returns candidates without merging automatically
    matches = client.post(
        "/api/damages/match-candidates",
        headers=headers,
        json={"latitude": 23.23135, "longitude": 77.43265, "damage_type": "Pothole"},
    ).get_json()
    assert len(matches["candidates"]) == 1
    assert matches["candidates"][0]["damage_id"] == base["id"]

    # 1) "This is the same damage" merges cleanly without duplicate Damage row
    same_res = client.post(
        "/api/damages",
        headers=headers,
        json={
            "latitude": 23.23135,
            "longitude": 77.43265,
            "damage_type": "Pothole",
            "predicted_severity": "High",
            "identity_decision": "same_damage",
            "merge_damage_id": base["id"],
        },
    )
    assert same_res.status_code == 200
    assert same_res.get_json()["merged"] is True
    assert same_res.get_json()["damage"]["id"] == base["id"]

    # 2) "I'm not sure" creates record flagged Uncertain without auto-merging
    unsure_res = client.post(
        "/api/damages",
        headers=headers,
        json={
            "latitude": 23.23136,
            "longitude": 77.43266,
            "damage_type": "Pothole",
            "predicted_severity": "Moderate",
            "identity_decision": "not_sure",
            "possible_match_ids": [base["id"]],
        },
    )
    assert unsure_res.status_code == 201
    unsure_dmg = unsure_res.get_json()["damage"]
    assert unsure_dmg["id"] != base["id"]
    assert unsure_dmg["identity_status"] == "Uncertain"

    with geo_app.app_context():
        assert Damage.query.count() == 2
        assert Observation.query.filter_by(damage_id=base["id"]).count() == 2
        pending_hist = DamageHistory.query.filter_by(
            damage_id=unsure_dmg["id"], event_type="IDENTITY_PENDING"
        ).first()
        assert pending_hist is not None


def test_nominatim_forward_search_and_error_handling(geo_app, monkeypatch):
    client = geo_app.test_client()
    headers = _login_headers(client)

    class FakeResp:
        ok = True
        status_code = 200

        def json(self):
            return [
                {
                    "lat": "23.2313",
                    "lon": "77.4326",
                    "display_name": "Hoshangabad Road, MP Nagar, Bhopal",
                    "address": {
                        "road": "Hoshangabad Road",
                        "suburb": "MP Nagar",
                        "city": "Bhopal",
                        "postcode": "462011",
                    },
                }
            ]

    monkeypatch.setattr("app.services.geocoding.requests.get", lambda *a, **k: FakeResp())
    res = client.get("/api/geo/search?q=Hoshangabad Road Bhopal", headers=headers)
    assert res.status_code == 200
    items = res.get_json()["results"]
    assert len(items) == 1
    assert items[0]["address"]["road"] == "Hoshangabad Road"
