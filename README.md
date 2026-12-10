# RoadSense AI

**AI-Powered Road Damage Detection, Geospatial Monitoring and Intelligent Repair Verification System**

> *"Every road has a story. Make its condition visible."*

RoadSense AI is a full-stack road infrastructure monitoring platform built as a B.Tech CSE (AI & ML) 5th-semester minor project. Rather than treating every pothole image as an isolated detection, RoadSense AI assigns each defect a **permanent identity (`RS-XXXXXX`)**, tracks its observations and repair attempts over time, verifies repair outcomes using OpenCV + optional YOLOv8, flags post-repair **recurrences**, and prioritizes maintenance using an **explainable risk score**.

---

## Key Features

- **Role-Based Authentication & Security**: PBKDF2 password hashing, HS256 JWT tokens, protected routes, rate limiting on auth/upload endpoints, path-traversal-safe upload serving, and 4 roles (`ADMIN`, `INSPECTOR`, `MAINTENANCE`, `PUBLIC`).
- **AI Road Damage Detection**: Local Ultralytics YOLOv8 integration (`backend/model_weights/`), image validation (JPG/JPEG/PNG/WEBP, Pillow decode check), bounding-box annotation, inference timing, and modular estimated severity classification. *Never fabricates detections when trained road-damage weights are absent.*
- **Permanent Damage Identity & Recurrence Tracking**: Matches new observations against existing `RS-XXXXXX` records using Haversine GPS distance, defect category compatibility, and OpenCV visual similarity (HSV histogram + ORB features). Automatically flags previously repaired defects as `Recurring` when re-observed.
- **OpenCV Repair Verification Workflow**: Initiates repairs, aligns before/after images (ORB + RANSAC homography with resize fallback), computes SSIM, HSV correlation, texture roughness delta, generates difference heatmaps, optionally cross-checks with YOLOv8, and enforces mandatory human inspector sign-off.
- **Geospatial Road Map**: Interactive Leaflet + OpenStreetMap map with severity markers, zoom clustering, multi-criteria filtering, and slide-over defect inspection.
- **Explainable Risk Prioritization & Analytics**: Configurable weighted risk score (0–100), database-derived Recharts visualizations, recurring defect monitoring, and filtered **PDF / CSV** report generation.
- **Monochromatic Apple/Obsidian Design System**: Dark mode (`#09090B`), Light mode (`#FAFAFA`), and System theme preference with tabular numerals and restrained semantic status colors.

---

## Technology Stack

- **Frontend**: React 19, TypeScript, Vite, Tailwind CSS, Lucide React, Recharts, React Router, Leaflet / React Leaflet
- **Backend**: Python, Flask, SQLAlchemy, SQLite, ReportLab
- **Computer Vision / AI**: Ultralytics YOLOv8, OpenCV, NumPy, Pillow

---

## Project Structure

```text
RoadSense-AI/
├── backend/
│   ├── app/
│   │   ├── ai/          # YOLOv8 detector, severity estimator, OpenCV repair verifier
│   │   ├── config/      # Environment-based configuration
│   │   ├── models/      # User, Damage, Observation, Repair, DamageHistory, AppSetting
│   │   ├── routes/      # REST API blueprints
│   │   ├── services/    # Matching engine, risk scoring, PDF/CSV reports, demo seeder
│   │   └── utils/       # JWT auth, rate limiter, file validation, Haversine geo helpers
│   ├── model_weights/   # Place trained road-damage YOLOv8 .pt weights here
│   ├── uploads/         # Validated observation and repair images
│   ├── tests/           # Pytest suite
│   ├── requirements.txt
│   └── run.py
├── frontend/
│   ├── src/
│   │   ├── components/  # ProtectedRoute, UI primitives, ConfirmModal
│   │   ├── context/     # AuthContext, ThemeContext
│   │   ├── layouts/     # Collapsible sidebar & topbar AppLayout
│   │   ├── pages/       # Overview, Detection, Map, Damages, Repairs, Analytics, Reports, Users, Settings
│   │   ├── services/    # API client & file download helpers
│   │   └── types/       # TypeScript domain interfaces
│   └── package.json
├── dataset/             # RDD2022 / YOLO training instructions & sample data.yaml
├── documentation/       # Detailed technical architecture & methodology
├── .env.example
└── README.md
```

---

## Local Setup & Running the Application

### 1. Configure Environment (Optional)

Copy `.env.example` to `.env` in the repository root and set a strong `SECRET_KEY` if running outside local development.

### 2. Backend Setup

```powershell
cd backend
pip install -r requirements.txt
```

Create your local administrator account (required since production credentials are never hardcoded):

```powershell
python run.py create-admin --name "Admin User" --email "admin@roadsense.local" --password "YourStrongPassword1!"
```

*(Optional)* Load the labeled Bhopal demonstration dataset from CLI (or via **Settings → Load Bhopal Sample Dataset** after logging in as Admin):

```powershell
python run.py seed-demo
```

Start the Flask API server on `http://127.0.0.1:5000`:

```powershell
python run.py serve
```

### 3. Frontend Setup

In a new terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** in your browser and log in with the administrator account you created.

---

## AI Model Configuration

1. Obtain or train YOLOv8 weights on road damage classes (see `dataset/README.md`).
2. Place your `.pt` file inside `backend/model_weights/` (default configured weight: `backend/model_weights/pothole_segmentation_best.pt`).
3. RoadSense AI automatically detects local `.pt` files and displays supported classes directly from the loaded model.
4. When no weights are present, the **AI Detection** module clearly displays `weights_missing` and allows inspectors to log **Manual Inspection** observations without fabricated AI bounding boxes.

---

## Running Tests

Backend tests (`pytest`):

```powershell
cd backend
pytest -v
```

Frontend production type-check & build:

```powershell
cd frontend
npm run build
```

---

## API Overview

- `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`
- `GET /api/detections/models`, `POST /api/detections/analyze`, `GET /api/detections/history`
- `GET /api/damages`, `POST /api/damages/match-candidates`, `POST /api/damages`, `GET/PATCH/DELETE /api/damages/<id>`
- `GET /api/repairs`, `POST /api/repairs/initiate`, `POST /api/repairs/<id>/submit`, `POST /api/repairs/<id>/verify`
- `GET /api/analytics/overview`, `GET /api/analytics/charts`
- `GET /api/reports/preview`, `GET /api/reports/export?format=pdf|csv`
- `GET/POST/PATCH/DELETE /api/users`, `GET/PUT /api/settings`, `POST/DELETE /api/settings/sample-data`

---

## Known Limitations & Future Scope

- **No Physical Depth Measurement**: Bounding-box area relative to image size provides only an approximate visual severity estimate, not true pothole depth or volume.
- **Visual Repair Comparison Bounds**: OpenCV SSIM, histogram, and texture roughness comparison cannot verify subsurface compaction or material quality; human inspector verification remains mandatory.
- **GPS Accuracy**: Standard consumer GPS (~5–15 m variance) means identity matching combines distance, defect type, and visual features and prompts inspector confirmation.
- **Future Scope**: Dashcam video frame sampling, depth-camera/LiDAR integration, and automated municipal work-order synchronization.
