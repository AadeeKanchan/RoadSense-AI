# RoadSense AI — Technical Architecture & Methodology

## 1. System Architecture

RoadSense AI uses a clean, local-first two-tier architecture:

- **Frontend (`frontend/`)**: React 19 + TypeScript + Vite single-page application styled with Tailwind CSS using a monochromatic Obsidian/Zinc design system. Uses React Router for protected role-based routes, Recharts for database-driven analytics, and Leaflet + OpenStreetMap for geospatial visualization.
- **Backend (`backend/`)**: Python Flask REST API using SQLAlchemy + SQLite for normalized relational storage, Ultralytics YOLOv8 + OpenCV + Pillow for computer vision and repair comparison, and ReportLab for PDF export.

## 2. End-to-End Data Flow

1. **Authentication**: Users log in via `/api/auth/login` and receive an HMAC-SHA256 signed JWT bearer token. Every protected route validates the token and checks role-based permissions (`ADMIN`, `INSPECTOR`, `MAINTENANCE`, `PUBLIC`).
2. **Image Inspection (`/api/detections/analyze`)**: Uploaded images are validated (extension, size, Pillow decoding) and saved safely with UUID filenames. If trained road-damage `.pt` weights exist in `backend/model_weights/`, YOLOv8 runs inference and writes an annotated image. If weights are absent, the API explicitly reports `weights_missing` with zero fabricated detections.
3. **Permanent Identity Matching (`/api/damages/match-candidates` & `POST /api/damages`)**: Before creating a new `RS-XXXXXX` record, coordinates, defect type, and visual features are scored against nearby existing `Damage` entities. An inspector confirms whether to merge into an existing record or create a new one.
4. **Repair Verification (`/api/repairs/*`)**: Maintenance personnel submit an after-repair image for an initiated repair. OpenCV aligns the images, computes structural metrics, generates a visual difference map, and assigns a preliminary system recommendation (`Likely Improved`, `Potentially Unsuccessful`, or `Inconclusive`). Final approval (`Verified by Inspector` or `Rejected by Inspector`) always requires human inspector review.
5. **Recurrence & Risk Prioritization**: Merging a follow-up observation into a `Repaired` or `Monitoring` damage entity increments `recurrence_count`, changes status to `Recurring`, and logs a `RECURRING_DETECTED` audit entry. Risk scores update dynamically from configurable weights.

## 3. AI Detection Pipeline

- `RoadDamageDetector` (`backend/app/ai/detector.py`) scans `backend/model_weights/*.pt`.
- Class labels are read exclusively from the loaded model's `model.names` attribute.
- Generic COCO weights are flagged with `generic_coco_warning` so they are never mistaken for trained pothole detectors.
- Initial severity (`Low`, `Moderate`, `High`, `Critical`) is estimated by `backend/app/ai/severity.py` using relative bounding-box coverage, defect class weight, and confidence. It is explicitly labeled as a visual estimate rather than a physical depth/width measurement.

## 4. Damage Identity Matching Algorithm

Implemented in `backend/app/services/matching.py`:

1. **Candidate Search**: Filters existing `Damage` records within `max(match_distance_meters * 2.5, 75m)` using Haversine great-circle distance.
2. **Geographic Distance Score (0–45 pts)**: Decays smoothly within the configured `match_distance_meters` threshold (default 30m).
3. **Category Compatibility Score (0–25 pts)**: Full points for identical defect type, partial points for related crack families.
4. **Visual Similarity Score (0–30 pts)**: Uses OpenCV HSV color histogram correlation (`0.55` weight) and ORB keypoint matching (`0.45` weight) against the candidate's latest observation image when available.
5. **Inspector Confirmation**: Candidates exceeding `match_score_threshold` (default 60) are recommended with a transparent score breakdown; GPS proximity alone never auto-merges incompatible defects.

## 5. Repair Verification Methodology

Implemented in `backend/app/ai/repair_verifier.py`:

1. **Alignment**: Attempts ORB + RANSAC homography alignment (`orb_homography`) with determinant sanity bounds; falls back cleanly to aspect-matched resizing (`resize_fallback`).
2. **Structural & Texture Metrics**:
   - Mean Structural Similarity Index (**SSIM**) over grayscale luminance.
   - **HSV Histogram Correlation** for surface tone shift.
   - **Central ROI Laplacian Variance & Canny Edge Density** to detect surface smoothing vs persistent cracks/roughness.
   - **Difference Heatmap Overlay**: `cv2.applyColorMap` blended onto the aligned after-repair image.
3. **Optional AI Cross-Check**: If trained road-damage YOLO weights are present, runs inference on both before and after images.
4. **Conservative Human-in-the-Loop Gate**: Automated metrics never mark a repair as durable or verified; an inspector must approve or reject.

## 6. Risk Scoring Methodology

Implemented in `backend/app/services/risk.py` (0–100 normalized scale):

$$\text{Risk Score} = w_s \cdot S + w_r \cdot R + w_o \cdot O + w_d \cdot D$$

Default weights (configurable by Admin in Settings):
- **Severity ($w_s = 35\%$)**: Low (20), Moderate (48), High (76), Critical (100).
- **Recurrence ($w_r = 25\%$)**: Scales with post-repair `recurrence_count` (35 pts per recurrence, capped at 100).
- **Observation Frequency ($w_o = 15\%$)**: 20 pts per independent observation (capped at 100).
- **Unresolved Duration ($w_d = 25\%$)**: Scales linearly up to 60 unresolved days (0 when `Repaired` or `Monitoring`).

Categories: `Low Risk` (< 25), `Moderate Risk` (25–49.9), `High Risk` (50–74.9), `Critical Risk` (75–100).

## 7. Database Relationships

- `User` 1:N `Damage` (creator/reviewer/assignee), `Observation`, `Repair`, `DamageHistory`
- `Damage` 1:N `Observation` (temporal inspections tied to permanent `RS-XXXXXX` identity)
- `Damage` 1:N `Repair` (multiple repair attempts over a defect's lifecycle)
- `Damage` 1:N `DamageHistory` (immutable chronological audit trail)
- `AppSetting` (key-value configuration for matching thresholds and risk weights)

## 8. Implemented Features vs. Future Scope

**Implemented in this release:**
- JWT authentication with PBKDF2 password hashing and 4-role RBAC (`ADMIN`, `INSPECTOR`, `MAINTENANCE`, `PUBLIC`).
- YOLOv8 local weight discovery, honest missing-weights handling, OpenCV image annotation, and modular severity estimation.
- Interactive Leaflet + OpenStreetMap geospatial map with zoom clustering and multi-criteria filtering.
- Permanent Damage Identity (`RS-XXXXXX`) matching engine and automated post-repair recurrence tracking.
- OpenCV before/after repair verification pipeline with alignment, SSIM, roughness delta, heatmap generation, and human inspector sign-off.
- Configurable explainable risk scoring, database-driven analytics, filtered PDF/CSV reporting, and optional Bhopal sample dataset.

**Future Scope:**
- Edge/dashcam video stream ingestion with frame deduplication and EXIF/NMEA GPS extraction.
- Calibration markers or stereo/LiDAR depth estimation for physical pothole volume measurement.
- Integration with municipal work-order ERP systems and traffic AADT datasets.
