import io
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import cv2
import numpy as np
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from app.extensions import db
from app.models import Notification, Repair, RepairDeadlineHistory
from app.services import create_user_account
from app.services.notification_service import run_deadline_reminder_sweep
from app.utils.security import reset_rate_limits


def _road_img_bytes(rough: bool = True) -> bytes:
    rng = np.random.default_rng(11 if rough else 22)
    base = np.full((240, 320, 3), 108, dtype=np.uint8)
    noise = rng.integers(-14, 15, size=(240, 320, 3), dtype=np.int16)
    img = np.clip(base.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    if rough:
        cv2.ellipse(img, (160, 120), (45, 32), 0, 0, 360, (24, 24, 26), -1)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


@pytest.fixture
def notif_app(tmp_path):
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
            "SECRET_KEY": "test-notif-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'notif_test.db').as_posix()}",
            "OBSERVATIONS_UPLOAD_DIR": obs_dir,
            "REPAIRS_UPLOAD_DIR": rep_dir,
            "VIDEOS_UPLOAD_DIR": vid_dir,
            "VIDEO_FRAMES_UPLOAD_DIR": frm_dir,
            "MODEL_WEIGHTS_DIR": w_dir,
        }
    )
    with app.app_context():
        create_user_account("Citizen Alice", "alice@citizen.local", "Password123!", role="PUBLIC")
        create_user_account("Citizen Bob", "bob@citizen.local", "Password123!", role="PUBLIC")
        create_user_account("Inspector Nia", "nia@insp.local", "Password123!", role="INSPECTOR")
        create_user_account("Maint Crew A", "crewa@maint.local", "Password123!", role="MAINTENANCE")
        create_user_account("Maint Crew B", "crewb@maint.local", "Password123!", role="MAINTENANCE")
        create_user_account("Admin Sam", "sam@admin.local", "Password123!", role="ADMIN")
    yield app


def _auth(client, email: str):
    res = client.post("/api/auth/login", json={"email": email, "password": "Password123!"})
    assert res.status_code == 200
    data = res.get_json()
    return data["user"], {"Authorization": f"Bearer {data['token']}"}


def test_full_4_role_notification_and_deadline_lifecycle(notif_app):
    client = notif_app.test_client()
    alice, h_alice = _auth(client, "alice@citizen.local")
    bob, h_bob = _auth(client, "bob@citizen.local")
    insp, h_insp = _auth(client, "nia@insp.local")
    crew_a, h_crewa = _auth(client, "crewa@maint.local")
    crew_b, h_crewb = _auth(client, "crewb@maint.local")
    admin, h_admin = _auth(client, "sam@admin.local")

    # 1. Citizen Alice submits pothole report
    dmg_res = client.post(
        "/api/damages",
        headers=h_alice,
        json={
            "latitude": 23.2313,
            "longitude": 77.4326,
            "damage_type": "Pothole",
            "predicted_severity": "High",
            "road_name": "Hoshangabad Road",
        },
    )
    assert dmg_res.status_code == 201
    dmg = dmg_res.get_json()["damage"]
    dmg_id = dmg["id"]

    # 2. Citizen Alice gets confirmation; Bob gets 0 (privacy boundary!)
    alice_notifs = client.get("/api/notifications", headers=h_alice).get_json()["notifications"]
    assert any("submitted successfully" in n["title"] for n in alice_notifs)
    bob_notifs = client.get("/api/notifications", headers=h_bob).get_json()["notifications"]
    assert bob_notifs == []

    # 3. Inspector receives new report notification; Admin receives High severity alert
    insp_notifs = client.get("/api/notifications", headers=h_insp).get_json()["notifications"]
    assert any(n["event_type"] == "NEW_CITIZEN_REPORT" and n["related_damage_id"] == dmg_id for n in insp_notifs)
    admin_notifs = client.get("/api/notifications", headers=h_admin).get_json()["notifications"]
    assert any(n["event_type"] == "HIGH_SEVERITY_REPORT" and n["related_damage_id"] == dmg_id for n in admin_notifs)

    # 4. Inspector confirms & assigns repair to Maint Crew A with 10-hour deadline (Due Soon < 24h)
    client.patch(f"/api/damages/{dmg_id}", headers=h_insp, json={"status": "Verified"})
    due_soon_iso = (datetime.now(timezone.utc) + timedelta(hours=10)).isoformat()
    init_res = client.post(
        "/api/repairs/initiate",
        headers=h_insp,
        json={
            "damage_id": dmg_id,
            "assigned_to_id": crew_a["id"],
            "priority": "High",
            "due_at": due_soon_iso,
            "deadline_notes": "Resurface before peak traffic.",
            "notes": "Cut square edge and compact hot mix.",
        },
    )
    assert init_res.status_code == 201
    rep = init_res.get_json()["repair"]
    rep_id = rep["id"]
    assert rep["deadline_status"] == "Due Soon"
    assert rep["assigned_to_id"] == crew_a["id"]

    # 5. Maint Crew A receives rich assignment notice; Crew B receives nothing; Citizen sees no internal assignee
    crewa_notifs = client.get("/api/notifications", headers=h_crewa).get_json()["notifications"]
    assign_n = next(n for n in crewa_notifs if n["event_type"] == "REPAIR_ASSIGNED")
    assert dmg["damage_code"] in assign_n["message"]
    assert "Hoshangabad Road" in assign_n["message"]
    assert "Priority: High" in assign_n["message"]
    assert assign_n["link_path"] == f"/repairs?damage_id={dmg_id}"

    assert client.get("/api/notifications", headers=h_crewb).get_json()["notifications"] == []

    # Privacy check on DamageDetail for Citizen: no assigned_to_name or deadline_notes exposed
    alice_detail = client.get(f"/api/damages/{dmg_id}", headers=h_alice).get_json()
    assert "assigned_to_name" not in alice_detail["repairs"][0]
    assert "deadline_notes" not in alice_detail["repairs"][0]

    # 6. Crew B cannot start or submit work assigned to Crew A (403)
    assert client.post(f"/api/repairs/{rep_id}/start", headers=h_crewb).status_code == 403

    # Crew A starts work -> citizen notified
    start_res = client.post(f"/api/repairs/{rep_id}/start", headers=h_crewa)
    assert start_res.status_code == 200
    assert start_res.get_json()["repair"]["repair_status"] == "In Progress"
    assert start_res.get_json()["repair"]["started_at"] is not None

    # 7. Deadline reminder sweep notifies Maint Crew A & deduplicates cleanly on repeat sweep
    with notif_app.app_context():
        s1 = run_deadline_reminder_sweep()
        assert s1["created"] >= 1
        s2 = run_deadline_reminder_sweep()
        assert s2["created"] == 0

    crewa_after_sweep = client.get("/api/notifications", headers=h_crewa).get_json()["notifications"]
    assert any(n["event_type"] == "REPAIR_DUE_SOON" for n in crewa_after_sweep)

    # 8. Crew A completes repair -> status becomes Completed, deadline_status = Awaiting Verification (NOT Verified!)
    sub_res = client.post(
        f"/api/repairs/{rep_id}/submit",
        headers=h_crewa,
        data={
            "before_image": (io.BytesIO(_road_img_bytes(rough=True)), "b.jpg"),
            "after_image": (io.BytesIO(_road_img_bytes(rough=False)), "a.jpg"),
            "notes": "Hot mix applied",
        },
        content_type="multipart/form-data",
    )
    assert sub_res.status_code == 200
    rep_sub = sub_res.get_json()["repair"]
    assert rep_sub["repair_status"] == "Completed"
    assert rep_sub["deadline_status"] == "Awaiting Verification"
    assert rep_sub["verification_status"] != "Verified by Inspector"
    assert rep_sub["completed_at"] is not None

    # 9. Inspector receives verification notification
    insp_after_sub = client.get("/api/notifications", headers=h_insp).get_json()["notifications"]
    assert any(n["event_type"] == "REPAIR_AWAITING_VERIFICATION" for n in insp_after_sub)

    # 10. Inspector verifies repair -> deadline_status becomes Verified
    ver_res = client.post(
        f"/api/repairs/{rep_id}/verify",
        headers=h_insp,
        json={"decision": "approve", "verification_notes": "Even surface."},
    )
    assert ver_res.status_code == 200
    assert ver_res.get_json()["repair"]["deadline_status"] == "Verified"
    assert ver_res.get_json()["repair"]["reviewed_at"] is not None

    # 11. Citizen Alice receives confirmation that their reported pothole has been repaired!
    alice_final = client.get("/api/notifications", headers=h_alice).get_json()["notifications"]
    repaired_n = next(n for n in alice_final if n["event_type"] == "REPORT_REPAIRED_VERIFIED")
    assert "Your reported pothole has been repaired." == repaired_n["title"]
    assert dmg["damage_code"] in repaired_n["message"]
    assert "Hoshangabad Road" in repaired_n["message"]
    assert repaired_n["link_path"] == f"/damages/{dmg_id}"

    # Read / unread state + access control check (Bob cannot mark Alice's notification read)
    assert client.post(f"/api/notifications/{repaired_n['id']}/read", headers=h_bob).status_code == 403
    mark_res = client.post(f"/api/notifications/{repaired_n['id']}/read", headers=h_alice)
    assert mark_res.status_code == 200
    assert mark_res.get_json()["notification"]["is_read"] is True


def test_overdue_reassignment_deadline_history_and_rejected_rework(notif_app):
    client = notif_app.test_client()
    _, h_insp = _auth(client, "nia@insp.local")
    crew_a, h_crewa = _auth(client, "crewa@maint.local")
    crew_b, h_crewb = _auth(client, "crewb@maint.local")
    _, h_admin = _auth(client, "sam@admin.local")

    dmg_id = client.post(
        "/api/damages",
        headers=h_insp,
        json={"latitude": 23.24, "longitude": 77.44, "damage_type": "Pothole", "predicted_severity": "High"},
    ).get_json()["damage"]["id"]

    # Create repair with past due_at -> Overdue
    past_due = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    rep = client.post(
        "/api/repairs/initiate",
        headers=h_insp,
        json={
            "damage_id": dmg_id,
            "assigned_to_id": crew_a["id"],
            "due_at": past_due,
            "priority": "Critical",
        },
    ).get_json()["repair"]
    rep_id = rep["id"]
    assert rep["deadline_status"] == "Overdue"
    assert rep["is_overdue"] is True

    # Sweep sends overdue reminders to Crew A & escalates to Inspector/Admin
    with notif_app.app_context():
        run_deadline_reminder_sweep()

    assert any(
        n["event_type"] == "REPAIR_OVERDUE"
        for n in client.get("/api/notifications", headers=h_crewa).get_json()["notifications"]
    )
    assert any(
        n["event_type"] == "REPAIR_OVERDUE_ESCALATION"
        for n in client.get("/api/notifications", headers=h_admin).get_json()["notifications"]
    )

    # Revising an existing deadline without reason is rejected (400)
    new_due = (datetime.now(timezone.utc) + timedelta(hours=48)).isoformat()
    no_reason = client.patch(
        f"/api/repairs/{rep_id}/assignment",
        headers=h_insp,
        json={"assigned_to_id": crew_b["id"], "due_at": new_due},
    )
    assert no_reason.status_code == 400

    # Reassignment + deadline revision with reason saves history and notifies both Crew A (away) & Crew B (assigned)
    upd = client.patch(
        f"/api/repairs/{rep_id}/assignment",
        headers=h_insp,
        json={
            "assigned_to_id": crew_b["id"],
            "due_at": new_due,
            "priority": "High",
            "reason": "Crew A occupied on arterial bridge work.",
        },
    )
    assert upd.status_code == 200
    upd_rep = upd.get_json()["repair"]
    assert len(upd_rep["deadline_history"]) == 2
    assert upd_rep["deadline_history"][0]["previous_assigned_to_id"] == crew_a["id"]
    assert upd_rep["deadline_history"][0]["new_assigned_to_id"] == crew_b["id"]

    assert any(
        n["event_type"] == "REPAIR_REASSIGNED_AWAY"
        for n in client.get("/api/notifications", headers=h_crewa).get_json()["notifications"]
    )
    assert any(
        n["event_type"] == "REPAIR_ASSIGNED"
        for n in client.get("/api/notifications", headers=h_crewb).get_json()["notifications"]
    )

    # Crew B submits -> Inspector rejects -> deadline_status becomes Rework Required + Crew B notified
    client.post(
        f"/api/repairs/{rep_id}/submit",
        headers=h_crewb,
        data={
            "before_image": (io.BytesIO(_road_img_bytes(True)), "b.jpg"),
            "after_image": (io.BytesIO(_road_img_bytes(True)), "a_bad.jpg"),
        },
        content_type="multipart/form-data",
    )
    rej = client.post(
        f"/api/repairs/{rep_id}/verify",
        headers=h_insp,
        json={"decision": "reject", "verification_notes": "Depression still visible."},
    )
    assert rej.status_code == 200
    assert rej.get_json()["repair"]["deadline_status"] == "Rework Required"
    assert any(
        n["event_type"] == "REPAIR_REJECTED_REWORK"
        for n in client.get("/api/notifications", headers=h_crewb).get_json()["notifications"]
    )
