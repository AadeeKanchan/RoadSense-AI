# RoadSense AI — Technical Architecture

**Project Title:** AI-Powered Road Damage Detection, Geospatial Monitoring and Intelligent Repair Verification System  
**Tagline:** *Every road has a story. Make its condition visible.*  
**Academic Context:** B.Tech CSE (AI & ML), 5th Semester — LNCTE, Bhopal (RGPV, Bhopal)

---

## 1. Architectural Overview

RoadSense AI is structured as a **local-first, modular two-tier web application** with a clear separation between its Single-Page Application (SPA) presentation tier and its Flask REST API + computer-vision backend tier. Rather than distributing workloads across microservices, Redis queues, or external cloud inference APIs, the entire system runs locally with deterministic SQLite persistence and local PyTorch weights (`backend/model_weights/`).

![System Architecture](./assets/diagrams/fig_01_system_architecture.png)

### Editable Architecture Diagram (Mermaid)

```mermaid
flowchart TB
    subgraph Client["Tier 1: Client & Presentation Layer (React 19 + Vite + TypeScript + Tailwind CSS)"]
        UI_Auth["AppLayout, ThemeContext, AuthContext & ProtectedRoute"]
        UI_AI["DetectionPage (Image Upload + 5-Step Wizard) & VideoInspectionSection"]
        UI_Geo["MapPage & RoadSegmentMap (Leaflet + OpenStreetMap)"]
        UI_Rep["RepairsPage (Sequential Queue), AnalyticsPage, ReportsPage"]
        UI_Admin["NotificationsPage, UsersPage, SettingsPage"]
    end

    subgraph API["Tier 2: Backend API & Security Layer (Flask REST Blueprints)"]
        Sec["utils/security.py: PBKDF2 Hash, HS256 JWT, RBAC, In-Memory Rate Limit"]
        Files["utils/files.py: Image Decode, Magic-Byte Video Probe, SHA-256 Hash"]
        BP["11 REST Blueprints (/api/*) + ReportLab PDF / CSV Export"]
    end

    subgraph Services["Application Services & Computer Vision Pipeline"]
        YOLO["ai/detector.py + severity.py (YOLOv8s-seg, Mask Deduplication)"]
        Vid["services/video_service.py (ThreadPoolExecutor, Motion IoU Tracker, Auto-Inspect)"]
        Verifier["ai/repair_verifier.py (ORB + RANSAC Homography, ROI SSIM, Mask Matching)"]
        Core["services/matching.py, risk.py, notification_service.py, road_network.py, geocoding.py"]
    end

    subgraph Storage["Persistence & External Services"]
        DB[("SQLite DB (roadsense.db, WAL Mode, 13 Tables)")]
        FS["Local File Storage (backend/uploads/: observations, repairs, videos, video_frames)"]
        OSM["External HTTP APIs: OpenStreetMap Nominatim, Overpass API & Tile Servers"]
    end

    Client -- "REST JSON / Multipart + Bearer JWT" --> API
    API --> Services
    Services --> DB
    Services --> FS
    Core -. "HTTPS (Cached & Throttled)" .-> OSM
```

---

## 2. Layer-by-Layer Responsibilities

### 2.1 User Interface & Frontend Layer (`frontend/src/`)
- **Routing & RBAC Guard (`App.tsx`, `ProtectedRoute.tsx`)**: Manages 12 routes covering authentication (`/login`, `/register`), overview (`/`), AI image & video inspection (`/detection`), geospatial road map (`/map`), damage inventory (`/damages`, `/damages/:id`), sequential repair verification (`/repairs`), analytics (`/analytics`), exports (`/reports`), notifications (`/notifications`), user administration (`/users`), and system configuration (`/settings`).
- **Design System (`index.css`, `ThemeContext.tsx`)**: Uses a monochromatic Obsidian/Zinc design system (`#09090B` dark background, `#FAFAFA` light background), `Inter` typography, `.tabular-nums` alignment, semantic badges only for critical/warning/success/uncertain status (`Primitives.tsx`), and persistent theme selection (`roadsense_theme_mode` in `localStorage`).
- **API Client (`services/api.ts`)**: Sends Bearer JWT tokens via `apiRequest`, handles file progress tracking via `XMLHttpRequest` (`apiUploadWithProgress`), supports authenticated media playback via `?token=` query signing (`withMediaToken`), and handles automatic `401` session clearing.

### 2.2 Backend API Layer (`backend/app/routes/`)
Exposed through 11 registered Flask blueprints under `/api/*`:
- `auth_bp` (`/api/auth`): User registration (`PUBLIC`, `INSPECTOR`, `MAINTENANCE` self-signup), login, token validation (`/me`), logout ack.
- `detections_bp` (`/api/detections`): Local weight discovery, single-image YOLOv8 inference, and observation history.
- `videos_bp` (`/api/videos`): Configurable video upload (MP4/MOV/WebM), SHA-256 deduplication, GPX track attachment, background processing status polling, retry/resume, automatic inspection trigger, sequential candidate confirm/reject/dismiss/override actions, and conditional video/frame streaming.
- `damages_bp` (`/api/damages`): Candidate similarity matching, damage creation/merging, recurrence flagging, manual location correction with original GPS preservation, severity overrides, and role-filtered details.
- `geo_bp` (`/api/geo`): OpenStreetMap Nominatim reverse-geocoding & forward search, plus Overpass road-network lookup and map-matched affected road segment clipping.
- `repairs_bp` (`/api/repairs`): Sequential inspection queue (`/queue`), repair initiation, crew assignment & deadline management, work start tracking, before/after image submission, and mandatory human inspector verification (`approve`, `reject`, `re_inspect`) with optimistic concurrency checks (`expected_updated_at`).
- `notifications_bp` (`/api/notifications`): Database-backed role-scoped alerts, read/unread state updates, and throttled deadline reminder sweeps.
- `analytics_bp` (`/api/analytics`): Live SQL-derived KPIs, monthly time-series, high-risk road tables, and recurrence statistics.
- `reports_bp` (`/api/reports`): Filtered HTML preview and ReportLab landscape PDF / CSV report export.
- `users_bp` (`/api/users`): Administrator CRUD for user provisioning and role/status management, plus active assignee directory.
- `settings_bp` (`/api/settings`): Runtime threshold tuning (`AppSetting`) and optional Bhopal demonstration dataset seeding/cleanup.
- `uploads_bp` (`/api/uploads`): Serves saved image artifacts for `observations` and `repairs`.

### 2.3 Authentication & Authorization (`backend/app/utils/security.py`)
- **Password Hashing**: `werkzeug.security.generate_password_hash` (PBKDF2-HMAC) and `check_password_hash`.
- **Stateless Bearer JWT**: Custom HMAC-SHA256 implementation using `SECRET_KEY`, signing `sub`, `email`, `role`, `iat`, `exp` (default 24h TTL).
- **Decorators**: `@require_auth`, `@require_roles(...)`, `@require_auth_media` (header or `?token=` query parameter), and in-memory `@rate_limit`.

### 2.4 AI Inference & Computer Vision (`backend/app/ai/`)
- **Object/Instance Segmentation (`detector.py`)**: Discovers `.pt` files in `backend/model_weights/`. Loads `pothole_segmentation_best.pt` (`YOLOv8s-seg`, `task='segment'`, single class `Road-Pothole` mapped to `Pothole`). Extracts polygon vertices, raster mask area ratio, confidence score, and performs same-class mask/box duplicate suppression (`_deduplicate_candidates`). Explicitly reports `weights_missing` with zero fabricated detections if `.pt` files are absent, and warns on generic COCO class lists.
- **Visual Severity Estimator (`severity.py`)**: Modular weighted score combining normalized mask/box area ratio, class weight, confidence, multi-defect bonus, and optional road context. Explicitly marked as a visual proxy (`is_estimated=True`), not physical depth measurement.
- **Repair Verification (`repair_verifier.py`)**: Normalizes before/after resolutions, aligns via ORB + Lowe ratio + RANSAC homography (`resize_fallback` if keypoints/geometry fail), builds target ROI from original damage mask/bbox, computes ROI SSIM, cavity visual change, HSV histogram correlation, local RGB Laplacian texture change, and cross-checks YOLOv8s-seg predictions to distinguish persisting damage from potential asphalt patches or unrelated nearby defects.

### 2.5 Video Processing Pipeline (`backend/app/services/video_service.py`)
- Executes asynchronously in an in-process `ThreadPoolExecutor(max_workers=1)` (with synchronous `sync=1` override for API tests/CLI).
- Validates MP4/MOV/WebM headers and OpenCV stream metadata (`utils/files.py`), computes SHA-256 `file_hash`, samples frames at `sample_interval_seconds`, skips near-duplicate stationary frames (histogram correlation + normalized grayscale MSE), binds timestamped GPX/EXIF/manual coordinates (`utils/video_geo.py`), runs YOLOv8s-seg per unique sampled frame, associates detections across consecutive frames via motion-compensated bbox/mask IoU without merging side-by-side potholes (`track_detections_across_frames`), optionally runs multi-factor rule-based Automatic Inspection (`evaluate_candidate_auto_inspection`), and renders an annotated video preview.

### 2.6 Geospatial & Matching Services (`backend/app/services/`)
- **Persistent Identity Matching (`matching.py`)**: Combines Haversine distance (`0–45` pts), defect category compatibility (`0–25` pts), and OpenCV HSV + ORB visual similarity (`0–30` pts). Never auto-merges without human selection; flags `Repaired`/`Monitoring` matches as `Recurring`.
- **Risk Scoring (`risk.py`)**: Weighted formula across Severity (`35%`), Recurrence (`25%`), Observation Count (`15%`), and Unresolved Age (`25%`), capped cleanly once repaired.
- **OSM Map-Matching & Geocoding (`road_network.py`, `geocoding.py`)**: Queries Nominatim (`1.1s` lock, 24h in-memory TTL cache) and Overpass API (`1.1s` lock, 7-day SQLite cache in `osm_road_cache`), snapping damage points onto `DRIVABLE_HIGHWAYS` centerlines within `55m` and clipping only affected sub-segments (`35m` buffer, `130m` split gap).

### 2.7 Storage & Persistence Architecture
- **Database**: Single SQLite file (`backend/instance/roadsense.db`) configured in WAL mode (`PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=5000`) with 13 tables created by `db.create_all()` and additive startup migrations in `_ensure_sqlite_columns()`.
- **Filesystem (`backend/uploads/`)**: UUID-prefixed files organized into `observations/`, `repairs/`, `videos/`, and `video_frames/<video_code>/`, protected against directory traversal via `resolve_safe_upload_path()` and `resolve_safe_nested_path()`. Zero-detection extracted video frames are pruned automatically after video candidate grouping.

---

## 3. Request-Response Lifecycle Summary

1. **Client Action**: Browser sends JSON or multipart `FormData` with `Authorization: Bearer <token>` to `/api/*` (proxied by Vite on `:5173` in development or handled directly in production WSGI).
2. **Security Gate**: `@require_auth` / `@require_roles` verifies HMAC-SHA256 JWT signature, expiry, and `User.is_active`; `@rate_limit` enforces per-IP sliding window; file helpers validate extensions, sizes, magic bytes, and Pillow decoding.
3. **Domain Execution**: Services run CV inference (`detector_service` / `repair_verifier` / `video_service`), geospatial calculations, SQLAlchemy transactions, and trigger `notification_service` deduplicated event creation.
4. **Structured JSON / Media Response**: Returns JSON (`200`/`201`) or sanitized error payload (`400`/`401`/`403`/`404`/`409`/`429`/`500`) without leaking stack traces or server paths.

---

## 4. Implementation Status & Architectural Boundaries

| Capability | Status | Architectural Notes |
| :--- | :--- | :--- |
| Image Upload & YOLOv8s-seg Inference | **Implemented** | Uses `pothole_segmentation_best.pt` (`Road-Pothole`); honest `weights_missing` fallback |
| Video Pipeline & Auto Inspection | **Implemented** | Async 1-worker thread pool; SHA-256 deduplication; sequential review UI |
| Damage Identity & Recurrence Tracking | **Implemented** | Permanent `RS-XXXXXX` IDs; Haversine + Category + HSV/ORB visual matching |
| OSM Map-Matching & Nominatim Geocoding | **Implemented** | Graceful degradation when offline/disabled (`unmatched_damages` preserved) |
| Damage-Specific Repair Verification | **Implemented** | ORB + RANSAC alignment, target mask IoU, patch warning, mandatory inspector sign-off |
| Role-Based Notifications & Deadlines | **Implemented** | 4-role privacy boundaries; reminder sweep triggered on notification polling / manual endpoint |
| PDF & CSV Export | **Implemented** | Landscape ReportLab PDF with chart & tables; 17-column UTF-8 CSV |
| Production Multi-Worker Task Queue | **Not Implemented** | Current `ThreadPoolExecutor`, rate-limit buckets, and geocode caches are single-process in-memory |
| Flask-Migrate / Alembic Versioning | **Not Implemented** | Uses `db.create_all()` + additive SQLite `ALTER TABLE` startup helper only |
| Authenticated `/api/uploads/` Routes | **Partial Gap** | Video/frame endpoints enforce `@require_auth_media`, whereas `/api/uploads/<cat>/<file>` lacks auth decorator |
