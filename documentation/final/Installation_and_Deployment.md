# RoadSense AI — Installation, Setup & Deployment Guide

This guide documents the reproducible installation, environment configuration, model weight placement, local startup, and production considerations derived directly from `README.md`, `backend/run.py`, `backend/app/config/settings.py`, `backend/requirements.txt`, `frontend/package.json`, and `.env.example`.

---

## 1. Prerequisites

| Requirement | Verified Version / Requirement | Notes |
| :--- | :--- | :--- |
| Python | Python 3.10+ (tested on Python 3.14.5) | Required for Flask, SQLAlchemy, OpenCV, Ultralytics |
| Node.js & npm | Node.js 20+ (verified with Node v22.19.0, npm 11.6.0) | Required for React 19 + Vite TypeScript frontend |
| Hardware (Dev / CPU) | 64-bit CPU, >= 8 GB RAM, >= 2 GB free disk | Optional NVIDIA CUDA GPU accelerates video inference; CPU runs ~310 ms/image |
| Supported OS | Windows 10/11, Linux, macOS | Codebase uses `pathlib.Path` for cross-platform safety |
| Browser | Modern Chrome / Edge / Firefox / Safari | Browser Geolocation API required for `"Use my location"` |

---

## 2. Project Directory Structure

```text
RoadSense-AI/
├── backend/
│   ├── app/
│   │   ├── ai/                  # detector.py, severity.py, repair_verifier.py
│   │   ├── config/              # settings.py
│   │   ├── models/              # 13 SQLite tables across 9 model files
│   │   ├── routes/              # 11 API blueprints under /api/*
│   │   ├── services/            # matching, risk, video_service, road_network, geocoding, reports, notifications, seed
│   │   └── utils/               # security.py, files.py, geo.py, video_geo.py
│   ├── instance/                # SQLite database file (roadsense.db)
│   ├── model_weights/           # YOLOv8 weights (pothole_segmentation_best.pt, best.pt)
│   ├── uploads/                 # observations/, repairs/, videos/, video_frames/
│   ├── tests/                   # 5 pytest test suites (40 test cases)
│   ├── requirements.txt
│   └── run.py
├── frontend/
│   ├── src/
│   │   ├── components/          # ObservationWizard, VideoInspectionSection, RoadSegmentMap, UI Primitives
│   │   ├── context/             # AuthContext, ThemeContext
│   │   ├── layouts/             # AppLayout
│   │   ├── pages/               # 13 pages (Login, Register, Overview, Detection, Map, Damages, Repairs, Analytics, Reports, Notifications, Users, Settings)
│   │   ├── services/            # api.ts (JWT client, progress uploads, media tokens)
│   │   └── types/               # TypeScript domain contracts
│   ├── package.json
│   └── vite.config.ts
├── dataset/                     # RDD2022 training guide & data.yaml.example
├── documentation/               # ARCHITECTURE.md and final/ report deliverables
├── .env.example
└── README.md
```

---

## 3. Environment Configuration (Sanitized `.env.example`)

Copy `.env.example` to `.env` in the repository root and replace placeholder values before non-local use:

```dotenv
# Backend Configuration
FLASK_ENV=development
SECRET_KEY=change-this-to-a-long-random-secret-key-in-production
DATABASE_URL=sqlite:///roadsense.db
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173

# Upload & AI Settings
MAX_UPLOAD_MB=10
MAX_VIDEO_UPLOAD_MB=150
MAX_VIDEO_DURATION_SECONDS=300
MODEL_WEIGHTS_DIR=model_weights
DEFAULT_MODEL_WEIGHTS=pothole_segmentation_best.pt
CONFIDENCE_THRESHOLD=0.25

# Optional Seed Admin (for local CLI setup only)
ADMIN_NAME=System Administrator
ADMIN_EMAIL=admin@roadsense.local
ADMIN_PASSWORD=<enter-strong-local-password-min-8-chars>

# Frontend (Vite)
VITE_API_BASE_URL=/api
```

*Note: Never commit real `.env` secrets, JWT signing keys, or administrator passwords to version control.*

---

## 4. Backend Installation & Database Initialization

```powershell
cd backend
python -m pip install -r requirements.txt
```

Database tables (`13` relational tables) are automatically created at application startup via `db.create_all()` and safely extended on SQLite via `_ensure_sqlite_columns()` (`backend/app/__init__.py`).

### Provisioning the Initial Administrator Account

Because production credentials are never hardcoded in source files, create an initial local administrator via CLI (`backend/run.py`):

```powershell
cd backend
python run.py create-admin --name "Admin User" --email "admin@roadsense.local" --password "<StrongPasswordMin8>"
```

### Optional Demonstration Dataset

To load labeled Bhopal demonstration records (`is_sample_data = True`):

```powershell
cd backend
python run.py seed-demo
```

Administrators can also load or remove sample data later from **Settings -> Demonstration Dataset Controls**.

### Model Weights Setup

Verify that trained `.pt` weights exist inside `backend/model_weights/`:
- `pothole_segmentation_best.pt` (default active model configured via `DEFAULT_MODEL_WEIGHTS`)
- `best.pt` (secondary weight file auto-discovered by `RoadDamageDetector`)

If no `.pt` weights are present, the API safely returns `status: "weights_missing"` without crashing or synthesizing detections.

### Starting the Backend Server

```powershell
cd backend
python run.py serve
```

The API listens on `http://127.0.0.1:5000`. Verify via `GET http://127.0.0.1:5000/api/health`.

---

## 5. Frontend Installation & Startup

In a separate terminal:

```powershell
cd frontend
npm install
npm run dev
```

Vite serves the frontend on `http://localhost:5173` and automatically proxies `/api/*` requests to `http://127.0.0.1:5000` (`frontend/vite.config.ts`).

For production bundling and linting checks:

```powershell
cd frontend
npm run build
npm run lint
```

---

## 6. Storage & Production Deployment Considerations

- **Storage Sizing**: Allow disk capacity under `backend/uploads/` (`observations/`, `repairs/`, `videos/`, `video_frames/`). Each video upload allows up to `150 MB` (`MAX_VIDEO_UPLOAD_MB`) by default; zero-detection frames are pruned automatically after candidate tracking to limit disk growth.
- **SQLite Concurrency**: Configured with `PRAGMA journal_mode=WAL` and `PRAGMA busy_timeout=5000`. Suitable for single-node college demonstrations and departmental deployments.
- **Production Upgrade Path (Not Currently Implemented)**: Before deploying behind multi-worker WSGI (e.g., Gunicorn/uWSGI), replace in-memory rate-limit buckets (`security.py`), in-memory geocode caches (`geocoding.py`), and single-worker `ThreadPoolExecutor` (`video_service.py`) with a persistent broker (e.g., Redis/Celery), migrate `DATABASE_URL` to PostgreSQL with Alembic/Flask-Migrate, enforce TLS (HTTPS) termination (required by browser Geolocation API on non-localhost origins), and add authentication to `/api/uploads/<category>/<filename>`.
