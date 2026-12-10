# RoadSense AI — Database Design & Data Dictionary

**Database Engine:** SQLite (`backend/instance/roadsense.db`)  
**ORM Layer:** Flask-SQLAlchemy (`SQLAlchemy >= 2.0.0`, `Flask-SQLAlchemy >= 3.1.0`)  
**Migration Strategy:** Declarative `db.create_all()` at startup plus safe additive `ALTER TABLE` column helper `_ensure_sqlite_columns()` in `backend/app/__init__.py` (with `PRAGMA journal_mode=WAL` and `PRAGMA busy_timeout=5000`). *Note: Flask-Migrate/Alembic is not configured in the repository.*

---

## 1. Entity-Relationship Diagram (ERD)

![Entity Relationship Diagram](./assets/diagrams/fig_05_er_diagram.png)

### Editable Mermaid ERD

```mermaid
erDiagram
    users ||--o{ damages : "creates / reviews / assigns"
    users ||--o{ observations : "observes"
    users ||--o{ repairs : "assigned / submits / reviews"
    users ||--o{ notifications : "receives"
    users ||--o{ video_inspections : "uploads"
    damages ||--o{ observations : "has"
    damages ||--o{ repairs : "has"
    damages ||--o{ damage_history : "logs"
    damages ||--o{ notifications : "referenced by"
    repairs ||--o{ repair_deadline_history : "logs changes"
    repairs ||--o{ notifications : "referenced by"
    video_inspections ||--o{ video_frames : "extracts"
    video_inspections ||--o{ video_detections : "detects"
    video_inspections ||--o{ video_damage_candidates : "groups"
    video_frames ||--o{ video_detections : "contains"
    video_damage_candidates ||--o{ video_detections : "aggregates"
    video_damage_candidates o|--o| damages : "promotes to"
```

---

## 2. Relational Table Specifications (All 13 Implemented Tables)

### 2.1 `users` (`backend/app/models/user.py`)
Valid roles: `ADMIN`, `INSPECTOR`, `MAINTENANCE`, `PUBLIC`.

| Column | SQLAlchemy Type | Constraints / Index | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | Surrogate user identifier |
| `name` | `String(120)` | Not Null | Full display name |
| `email` | `String(180)` | Unique, Not Null, Index | Login identifier |
| `password_hash` | `String(256)` | Not Null | PBKDF2-HMAC hash via Werkzeug |
| `role` | `String(32)` | Not Null, Default `'INSPECTOR'`, Index | Access-control role |
| `is_active` | `Boolean` | Not Null, Default `True` | Soft enable/disable flag |
| `created_at` | `DateTime(tz=True)` | Not Null, Default UTC | Account creation timestamp |
| `updated_at` | `DateTime(tz=True)` | Not Null, OnUpdate UTC | Last profile/role update |

### 2.2 `damages` (`backend/app/models/damage.py`)
Valid statuses: `Reported`, `Verified`, `Repair Initiated`, `Repaired`, `Monitoring`, `Recurring`.  
Valid severities: `Low`, `Moderate`, `High`, `Critical`.

| Column | Type | Constraints / Index | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | Surrogate primary key |
| `damage_code` | `String(24)` | Unique, Not Null, Index | Persistent public ID (`RS-000001`, etc.) |
| `damage_type` | `String(64)` | Not Null, Index | Normalized category (`Pothole`, `Longitudinal Crack`, etc.) |
| `road_name` | `String(200)` | Nullable | Street or corridor name |
| `ward_or_zone` | `String(120)` | Nullable | Administrative ward or city zone |
| `latitude`, `longitude` | `Float` | Not Null, Index | Primary WGS84 defect coordinates |
| `original_latitude`, `original_longitude` | `Float` | Nullable | Preserved original capture before manual correction |
| `location_corrected` | `Boolean` | Not Null, Default `False` | Indicates whether location was manually adjusted |
| `location_source` | `String(40)` | Nullable | Origin (`device_gps`, `manual`, `corrected`, `gpx_track`, etc.) |
| `location_corrected_at` | `DateTime(tz=True)` | Nullable | Timestamp of latest coordinate correction |
| `location_corrected_by_id` | `Integer` | FK -> `users.id`, Nullable | Inspector/Admin who updated coordinates |
| `gps_accuracy_meters` | `Float` | Nullable | Reported horizontal GPS accuracy (m) |
| `address_json` | `Text` | Nullable | Reverse-geocoded structured address dictionary JSON |
| `identity_status` | `String(32)` | Not Null, Default `'Confirmed'` | `'Confirmed'` or `'Uncertain'` (when user selected *"I'm not sure"*) |
| `initial_severity` | `String(32)` | Not Null, Default `'Moderate'` | AI visual proxy or initial submission severity |
| `reviewed_severity` | `String(32)` | Nullable | Human inspector severity override |
| `severity_reviewer_id` | `Integer` | FK -> `users.id`, Nullable | Reviewer user ID |
| `severity_reviewed_at` | `DateTime(tz=True)` | Nullable | Severity review timestamp |
| `severity_change_reason` | `Text` | Nullable | Optional inspector justification |
| `status` | `String(40)` | Not Null, Default `'Reported'`, Index | Current lifecycle state |
| `first_observed_at`, `last_observed_at` | `DateTime(tz=True)` | Not Null, Index | First and latest linked observation timestamps |
| `recurrence_count` | `Integer` | Not Null, Default `0` | Count of post-repair recurrences |
| `repair_attempts` | `Integer` | Not Null, Default `0` | Cumulative initiated repair count |
| `assigned_to_id`, `created_by_id` | `Integer` | FK -> `users.id`, Nullable | Assignee and original reporter |
| `is_sample_data` | `Boolean` | Not Null, Default `False`, Index | Distinguishes seeded demo records from field data |
| `created_at`, `updated_at` | `DateTime(tz=True)` | Not Null | Record audit timestamps |

### 2.3 `observations` (`backend/app/models/observation.py`)

| Column | Type | Constraints / Index | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | Observation ID |
| `damage_id` | `Integer` | FK -> `damages.id`, Not Null, Index | Parent persistent defect entity |
| `image_path`, `annotated_image_path` | `String(300)` | Nullable | Saved upload & segmentation mask overlay filenames |
| `damage_type` | `String(64)` | Not Null | Observed defect class |
| `confidence` | `Float` | Nullable | Primary AI detection confidence (`0.0–1.0`) |
| `bbox_json` | `Text` | Nullable | JSON array of bounding boxes, mask polygons & area ratios |
| `detection_model` | `String(120)` | Nullable | Model weights filename or `'manual'` |
| `inference_time_ms` | `Float` | Nullable | Measured inference latency (ms) |
| `predicted_severity` | `String(32)` | Not Null, Default `'Moderate'` | Estimated visual severity |
| `latitude`, `longitude` | `Float` | Not Null | Observation WGS84 coordinates |
| `gps_accuracy_meters` | `Float` | Nullable | Device/GPX accuracy at capture |
| `gps_timestamp` | `DateTime(tz=True)` | Nullable | GPS fix timestamp |
| `road_name`, `address_json` | `String(200)` / `Text` | Nullable | Resolved road and address snapshot |
| `video_candidate_id` | `Integer` | Nullable | Linked candidate ID when promoted from video *(note: logical link without SQL FK)* |
| `location_source`, `notes` | `String(40)` / `Text` | Nullable | Location provenance & field remarks |
| `observed_by_id` | `Integer` | FK -> `users.id`, Nullable | Reporting user |
| `is_sample_data` | `Boolean` | Not Null, Default `False` | Seed data marker |
| `observed_at` | `DateTime(tz=True)` | Not Null, Index | Observation timestamp |

### 2.4 `repairs` (`backend/app/models/repair.py`)
`REPAIR_STATUSES`: `Initiated`, `In Progress`, `Completed`, `Failed`.  
`VERIFICATION_STATUSES`: `Pending Review`, `Likely Improved`, `Potentially Unsuccessful`, `Inconclusive`, `Verified by Inspector`, `Rejected by Inspector`.

| Column | Type | Constraints / Index | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | Repair attempt ID |
| `damage_id` | `Integer` | FK -> `damages.id`, Not Null, Index | Target persistent damage entity |
| `repair_date`, `initiated_at`, `completed_at` | `DateTime(tz=True)` | Nullable (`initiated_at` Not Null) | Lifecycle timestamps |
| `repair_status` | `String(40)` | Not Null, Default `'Initiated'`, Index | Execution stage |
| `before_image`, `after_image`, `diff_image` | `String(300)` | Nullable | Original, repaired, and visual heatmap images |
| `before_annotated_image`, `after_annotated_image` | `String(300)` | Nullable | Target mask overlays generated during comparison |
| `comparison_metrics_json` | `Text` | Nullable | Alignment, SSIM, cavity change, target mask IoU & evidence array |
| `system_recommendation` | `String(40)` | Not Null, Default `'Pending Review'` | Automated assessment (kept separate from inspector verdict) |
| `verification_status` | `String(40)` | Not Null, Default `'Pending Review'`, Index | Final human/workflow verification state |
| `submitted_by_id`, `assigned_to_id`, `assigned_by_id`, `reviewer_id` | `Integer` | FK -> `users.id`, Nullable (`assigned_to_id` Indexed) | Actors involved in assignment, submission & verification |
| `assigned_at`, `started_at`, `due_at`, `reviewed_at` | `DateTime(tz=True)` | Nullable (`due_at` Indexed) | SLA & deadline checkpoints |
| `priority` | `String(24)` | Not Null, Default `'Medium'` | `Low`, `Medium`, `High`, or `Critical` |
| `deadline_notes`, `notes`, `verification_notes` | `Text` | Nullable | Instructions, crew notes, inspector remarks |
| `is_sample_data`, `created_at`, `updated_at` | `Boolean` / `DateTime` | Not Null | Audit & seed flags |

### 2.5 `repair_deadline_history` (`backend/app/models/repair.py`)
Stores immutable audit records whenever a repair's assignee, priority, or deadline is initialized or modified:
`id` (PK), `repair_id` (FK -> `repairs.id`, Indexed), `previous_due_at`, `new_due_at`, `previous_assigned_to_id` (FK -> `users.id`), `new_assigned_to_id` (FK -> `users.id`), `previous_priority`, `new_priority`, `reason`, `changed_by_id` (FK -> `users.id`), `changed_at` (Indexed).

### 2.6 `damage_history` (`backend/app/models/history.py`)
Chronological audit log for every `Damage` entity:
`id` (PK), `damage_id` (FK -> `damages.id`, Indexed), `event_type` (`String(64)`, Indexed — e.g., `CREATED`, `REPAIR_VERIFIED`, `RECURRING_DETECTED`, `LOCATION_CORRECTED`), `description` (`Text`), `actor_id` (FK -> `users.id`), `metadata_json` (`Text`), `timestamp` (Indexed).

### 2.7 `notifications` (`backend/app/models/notification.py`)
`id` (PK), `recipient_id` (FK -> `users.id`, Indexed), `recipient_role` (`String(32)`), `category` (`String(48)`, Indexed), `event_type` (`String(64)`, Indexed), `dedup_key` (`String(160)`, Indexed — prevents duplicate inserts per recipient), `title` (`String(180)`), `message` (`Text`), `related_damage_id` (FK -> `damages.id`, Indexed), `related_repair_id` (FK -> `repairs.id`, Indexed), `link_path` (`String(220)`), `metadata_json` (`Text`), `is_read` (`Boolean`, Indexed), `read_at` (`DateTime`), `created_at` (Indexed).

### 2.8 `osm_road_cache` (`backend/app/models/road_segment.py`)
7-day local Overpass road geometry cache: `id` (PK), `cell_key` (`String(48)`, Indexed `lat:lon` rounded 3 decimals), `osm_way_id` (`BigInteger`, Indexed), `road_name` (`String(220)`), `highway_type` (`String(64)`), `geometry_json` (`Text` array of `[lat, lon]`), `min_lat`, `max_lat`, `min_lon`, `max_lon` (`Float`), `fetched_at` (`DateTime`).

### 2.9 `app_settings` (`backend/app/models/setting.py`)
Key-value numeric configuration store (`18` default settings across matching, risk weights, verification thresholds, deadline reminder hours, and auto-inspection rules): `key` (`String(80)`, PK), `value` (`Text`), `description` (`String(255)`), `updated_at` (`DateTime`).

### 2.10 Video Inspection Tables (`backend/app/models/video.py`)
1. **`video_inspections`**: Stores uploaded video metadata (`video_code` unique `VID-XXXXXX`, `file_hash` SHA-256 indexed, `codec`, `duration_seconds`, `fps`, `width`, `height`, `sample_interval_seconds`, `model_version`, `status`, `progress_percent`, `frames_extracted`, `frames_processed`, `frames_skipped_duplicate`, `last_processed_frame_idx`, `auto_inspection_enabled`, `auto_inspection_summary_json`, GPS/GPX metadata, `uploaded_by_id` FK -> `users.id`).
2. **`video_frames`**: Sampled frame rows (`id` PK, `video_inspection_id` FK Indexed, `frame_index` Indexed, `timestamp_seconds`, `frame_path`, `annotated_frame_path`, `detection_count`, `is_duplicate_skipped`, timestamp-resolved `latitude`, `longitude`, `gps_accuracy_meters`, `location_source`, `gps_timestamp`).
3. **`video_detections`**: Individual frame-level YOLOv8 predictions (`id` PK, `video_inspection_id` FK Indexed, `video_frame_id` FK Indexed, `candidate_id` FK -> `video_damage_candidates.id` Indexed, `frame_index` Indexed, `timestamp_seconds`, `damage_type`, `confidence`, `bbox_json`, `polygon_json`, `mask_area_ratio`, `predicted_severity`).
4. **`video_damage_candidates`**: Unique temporally tracked damage entities (`id` PK, `video_inspection_id` FK Indexed, `candidate_code` e.g. `CAND-01`, `damage_type`, `predicted_severity`, `max_confidence`, `avg_confidence`, `detection_count`, `first/last_frame_index`, `first/last_timestamp_seconds`, representative frame references & geometry JSON, `tracking_confidence` `High`/`Uncertain`, GPS fields, `status`, `decision_source` `AI`/`Inspector`, `auto_decision`, `auto_decision_reason`, `auto_quality_json`, `reviewed_damage_type`, `reviewed_severity`, `linked_damage_id` FK -> `damages.id`, `reviewed_by_id` FK -> `users.id`).

---

## 3. Proposed Future Schema Enhancements *(Not Currently Implemented)*

1. **Alembic / Flask-Migrate Revision History**: Required before migrating from SQLite to PostgreSQL or running destructive column/type changes.
2. **Foreign Key on `observations.video_candidate_id`**: Adding an explicit `ForeignKey("video_damage_candidates.id", ondelete="SET NULL")` for referential enforcement.
3. **Separate `damage_road_links` Table**: Many-to-many persistent road-segment linkage table if offline municipal GIS shapefiles are imported.
