"""Controlled seeding utilities.

Never resets an existing database automatically on startup.
All demonstration records are explicitly flagged with `is_sample_data=True`.
"""

from datetime import datetime, timedelta, timezone
from app.extensions import db
from app.models import Damage, DamageHistory, Observation, Repair, User


def create_user_account(name: str, email: str, password: str, role: str = "ADMIN") -> tuple[User, bool]:
    existing = User.query.filter_by(email=email.strip().lower()).first()
    if existing:
        return existing, False
    user = User(name=name.strip(), email=email.strip().lower(), role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user, True


def seed_bhopal_sample_dataset(actor_id: int | None = None) -> dict:
    """Insert a realistic Bhopal demonstration dataset marked `is_sample_data=True`."""
    existing_sample = Damage.query.filter_by(is_sample_data=True).count()
    if existing_sample > 0:
        return {
            "inserted": 0,
            "message": f"Sample dataset already present ({existing_sample} sample damage records).",
        }

    now = datetime.now(timezone.utc)
    samples = [
        {
            "code": "RS-000001",
            "type": "Pothole",
            "road": "Hoshangabad Road (MP Nagar Zone II)",
            "zone": "Zone 11 - MP Nagar",
            "lat": 23.2313,
            "lon": 77.4326,
            "init_sev": "High",
            "rev_sev": "Critical",
            "status": "Recurring",
            "rec_count": 1,
            "rep_attempts": 1,
            "days_ago": 38,
            "repair_days_ago": 21,
            "notes": "Sample Bhopal arterial defect near DB City junction; recurred after monsoon patch.",
        },
        {
            "code": "RS-000002",
            "type": "Alligator Cracking",
            "road": "Link Road No. 1 (Shivaji Nagar)",
            "zone": "Zone 08 - Shivaji Nagar",
            "lat": 23.2268,
            "lon": 77.4195,
            "init_sev": "High",
            "rev_sev": None,
            "status": "Verified",
            "rec_count": 0,
            "rep_attempts": 0,
            "days_ago": 19,
            "repair_days_ago": None,
            "notes": "Sample fatigue cracking across left lane approach.",
        },
        {
            "code": "RS-000003",
            "type": "Pothole",
            "road": "Kolar Road (Bairagarh Chichli Stretch)",
            "zone": "Zone 18 - Kolar",
            "lat": 23.1825,
            "lon": 77.4169,
            "init_sev": "Critical",
            "rev_sev": "Critical",
            "status": "Repair Initiated",
            "rec_count": 2,
            "rep_attempts": 2,
            "days_ago": 62,
            "repair_days_ago": 30,
            "notes": "Sample recurring pothole cluster near Kolar main market turn.",
        },
        {
            "code": "RS-000004",
            "type": "Longitudinal Crack",
            "road": "VIP Road (Upper Lake Promenade)",
            "zone": "Zone 03 - Old Bhopal",
            "lat": 23.2554,
            "lon": 77.3867,
            "init_sev": "Moderate",
            "rev_sev": None,
            "status": "Monitoring",
            "rec_count": 0,
            "rep_attempts": 1,
            "days_ago": 44,
            "repair_days_ago": 14,
            "notes": "Sample crack sealing completed and placed under monitoring.",
        },
        {
            "code": "RS-000005",
            "type": "Transverse Crack",
            "road": "Raisen Road (Piplani Crossing)",
            "zone": "Zone 14 - BHEL",
            "lat": 23.2494,
            "lon": 77.4682,
            "init_sev": "Low",
            "rev_sev": "Moderate",
            "status": "Reported",
            "rec_count": 0,
            "rep_attempts": 0,
            "days_ago": 6,
            "repair_days_ago": None,
            "notes": "Sample transverse joint separation near Piplani intersection.",
        },
        {
            "code": "RS-000006",
            "type": "Pothole",
            "road": "Arera Colony E-4 Main Avenue",
            "zone": "Zone 10 - Arera Colony",
            "lat": 23.2145,
            "lon": 77.4352,
            "init_sev": "Moderate",
            "rev_sev": "Moderate",
            "status": "Repaired",
            "rec_count": 0,
            "rep_attempts": 1,
            "days_ago": 27,
            "repair_days_ago": 8,
            "notes": "Sample cold-mix patch verified by field inspector.",
        },
    ]

    created_count = 0
    for item in samples:
        if Damage.query.filter_by(damage_code=item["code"]).first():
            continue
        first_dt = now - timedelta(days=item["days_ago"])
        last_dt = now - timedelta(days=max(1, item["days_ago"] // 4))
        dmg = Damage(
            damage_code=item["code"],
            damage_type=item["type"],
            road_name=item["road"],
            ward_or_zone=item["zone"],
            latitude=item["lat"],
            longitude=item["lon"],
            initial_severity=item["init_sev"],
            reviewed_severity=item["rev_sev"],
            severity_reviewer_id=actor_id if item["rev_sev"] else None,
            severity_reviewed_at=first_dt + timedelta(hours=6) if item["rev_sev"] else None,
            severity_change_reason=(
                "Sample demonstration severity review." if item["rev_sev"] else None
            ),
            status=item["status"],
            first_observed_at=first_dt,
            last_observed_at=last_dt,
            recurrence_count=item["rec_count"],
            repair_attempts=item["rep_attempts"],
            created_by_id=actor_id,
            is_sample_data=True,
        )
        db.session.add(dmg)
        db.session.flush()

        # Primary observation
        db.session.add(
            Observation(
                damage_id=dmg.id,
                damage_type=item["type"],
                confidence=None,
                detection_model="sample_dataset",
                predicted_severity=item["init_sev"],
                latitude=item["lat"],
                longitude=item["lon"],
                road_name=item["road"],
                notes=item["notes"],
                observed_by_id=actor_id,
                is_sample_data=True,
                observed_at=first_dt,
            )
        )
        db.session.add(
            DamageHistory(
                damage_id=dmg.id,
                event_type="CREATED",
                description=f"[Sample Data] Permanent record {item['code']} initialized at {item['road']}.",
                actor_id=actor_id,
                timestamp=first_dt,
            )
        )

        if item["repair_days_ago"] is not None:
            rep_dt = now - timedelta(days=item["repair_days_ago"])
            is_verified = item["status"] in ("Repaired", "Monitoring")
            is_recurring = item["status"] == "Recurring"
            rep = Repair(
                damage_id=dmg.id,
                repair_date=rep_dt,
                initiated_at=rep_dt - timedelta(days=2),
                completed_at=rep_dt,
                repair_status="Failed" if is_recurring else "Completed",
                system_recommendation="Likely Improved" if is_verified else "Inconclusive",
                verification_status=(
                    "Verified by Inspector"
                    if is_verified
                    else ("Rejected by Inspector" if is_recurring else "Pending Review")
                ),
                submitted_by_id=actor_id,
                reviewer_id=actor_id if (is_verified or is_recurring) else None,
                reviewed_at=rep_dt + timedelta(days=1) if (is_verified or is_recurring) else None,
                notes="[Sample Data] Demonstration repair record.",
                is_sample_data=True,
            )
            db.session.add(rep)
            db.session.add(
                DamageHistory(
                    damage_id=dmg.id,
                    event_type="REPAIR_SUBMITTED",
                    description="[Sample Data] Repair completion submitted for verification.",
                    actor_id=actor_id,
                    timestamp=rep_dt,
                )
            )
            if is_recurring:
                rec_dt = rep_dt + timedelta(days=12)
                db.session.add(
                    Observation(
                        damage_id=dmg.id,
                        damage_type=item["type"],
                        confidence=None,
                        detection_model="sample_dataset",
                        predicted_severity=item["rev_sev"] or item["init_sev"],
                        latitude=item["lat"] + 0.00003,
                        longitude=item["lon"] - 0.00002,
                        road_name=item["road"],
                        notes="[Sample Data] Defect re-observed after earlier repair.",
                        observed_by_id=actor_id,
                        is_sample_data=True,
                        observed_at=rec_dt,
                    )
                )
                db.session.add(
                    DamageHistory(
                        damage_id=dmg.id,
                        event_type="RECURRING_DETECTED",
                        description="[Sample Data] Defect re-observed after repair; marked as Recurring.",
                        actor_id=actor_id,
                        timestamp=rec_dt,
                    )
                )

        created_count += 1

    db.session.commit()
    return {
        "inserted": created_count,
        "message": f"Loaded {created_count} Bhopal demonstration damage records (marked as Sample Data).",
    }


def clear_sample_dataset() -> int:
    sample_damages = Damage.query.filter_by(is_sample_data=True).all()
    count = len(sample_damages)
    for dmg in sample_damages:
        db.session.delete(dmg)
    db.session.commit()
    return count
