# RoadSense AI — Presentation Summary (15 Slides)

**Title:** AI-Powered Road Damage Detection, Geospatial Monitoring and Intelligent Repair Verification System  
**Academic Context:** B.Tech CSE (AI & ML) — 5th Semester Minor Project, LNCTE Bhopal (RGPV)

---

## Slide 1: Title Slide
- **Title:** RoadSense AI — AI-Powered Road Damage Detection, Geospatial Monitoring and Intelligent Repair Verification System
- **Key Points:**
  - Tagline: *"Every road has a story. Make its condition visible."*
  - B.Tech CSE (AI & ML), 5th Semester Minor Project
  - LNCTE, Bhopal — Affiliated to RGPV, Bhopal
  - Team / Guide Placeholders: `[Student Name(s) & Enrollment No(s)]`, `[Project Guide Name & Designation]`
- **Recommended Visual:** Clean RoadSense AI dark theme Login/Overview cover graphic ([02_overview.png](./assets/screenshots/02_overview.png)).
- **Speaker Notes:** Introduce RoadSense AI as a complete lifecycle platform for urban road maintenance rather than a standalone pothole detector. Highlight the core thesis: giving every road defect a persistent identity across inspections and repairs.

## Slide 2: Problem Statement
- **Title:** Challenges in Traditional Road Infrastructure Maintenance
- **Key Points:**
  - Potholes and surface cracks are reported repeatedly with no unified tracking across inspections.
  - Paper logs and isolated photo folders lose GPS context and defect history.
  - Repeat repairs fail silently without structured before-and-after verification or accountability.
  - Authorities lack explainable prioritization metrics when allocating limited maintenance budgets.
- **Recommended Visual:** Conceptual comparison graphic or bullet breakdown.
- **Speaker Notes:** Emphasize that existing municipal reporting treats each photo as a brand-new complaint, causing duplicate tickets and zero visibility into failed patch jobs.

## Slide 3: Motivation and Objectives
- **Title:** Project Motivation & Core Objectives
- **Key Points:**
  - Automate defect localization using local YOLOv8 instance segmentation (`pothole_segmentation_best.pt`).
  - Maintain a **permanent Defect Identity (`RS-XXXXXX`)** across images, videos, and repairs.
  - Provide geospatial road-segment visualization using OpenStreetMap and Nominatim.
  - Verify repairs quantitatively with OpenCV + AI while keeping human inspector sign-off mandatory.
  - Enforce transparent role-based workflows across Citizens, Inspectors, Maintenance Crews, and Admins.
- **Recommended Visual:** Overview dashboard KPI screenshot ([02_overview.png](./assets/screenshots/02_overview.png)).
- **Speaker Notes:** Explain how connecting computer vision directly to asset history makes maintenance auditable and repeatable.

## Slide 4: Existing vs. Proposed System
- **Title:** Comparison — Existing Workflow vs. RoadSense AI
- **Key Points:**
  - *Existing:* Manual visual notes, isolated detection apps, static pins, unverified "closed" tickets, zero recurrence audit.
  - *Proposed:* Polygon instance segmentation + GPS + OpenStreetMap road clipping + identity matching + deadline alerts + before/after homography verification + recurrence tracking.
- **Recommended Visual:** Structured 2-column comparison table.
- **Speaker Notes:** Walk through one concrete failure loop (e.g., same pothole patched twice) and show how RoadSense AI flags it as `Recurring`.

## Slide 5: System Architecture
- **Title:** Two-Tier Local-First System Architecture
- **Key Points:**
  - **Presentation Tier:** React 19 + TypeScript + Vite + Tailwind CSS + Recharts + Leaflet.
  - **API & Security Tier:** Flask 3 REST API (`11` blueprints), PBKDF2 password hashing, HS256 JWT, RBAC decorators.
  - **AI & Services Tier:** `RoadDamageDetector` (YOLOv8s-seg), `video_service` tracker, `repair_verifier` (OpenCV), matching, risk engine.
  - **Persistence:** SQLite (`13` tables in WAL mode) + local validated upload directories.
- **Recommended Visual:** [fig_01_system_architecture.png](./assets/diagrams/fig_01_system_architecture.png).
- **Speaker Notes:** Mention the deliberate decision to avoid fragile microservices or paid cloud APIs so the system runs deterministically on a student laptop or single department server.

## Slide 6: Data Flow Diagrams (DFD Level 0 & Level 1)
- **Title:** Context (Level 0) & Functional Decomposition (Level 1)
- **Key Points:**
  - Four actors (`PUBLIC`, `INSPECTOR`, `MAINTENANCE`, `ADMIN`) + external OpenStreetMap Nominatim/Overpass APIs.
  - Eight decomposed core processes (`1.0` Auth through `8.0` Analytics/Reports) backed by six logical data stores (`D1–D6`).
- **Recommended Visual:** [fig_02_dfd_level0.png](./assets/diagrams/fig_02_dfd_level0.png) and [fig_03_dfd_level1.png](./assets/diagrams/fig_03_dfd_level1.png).
- **Speaker Notes:** Highlight the privacy boundaries: citizens only receive updates on their own `created_by_id` defects; maintenance teams only act on assigned work.

## Slide 7: Database Schema & ER Diagram
- **Title:** Relational Database Design (13 SQLite Tables)
- **Key Points:**
  - Core asset graph: `users`, `damages`, `observations`, `repairs`, `damage_history`, `repair_deadline_history`.
  - Video inspection graph: `video_inspections`, `video_frames`, `video_detections`, `video_damage_candidates`.
  - Operational & geo support: `notifications`, `osm_road_cache`, `app_settings`.
- **Recommended Visual:** [fig_05_er_diagram.png](./assets/diagrams/fig_05_er_diagram.png).
- **Speaker Notes:** Highlight why `original_latitude`/`original_longitude` and `auto_decision` vs `decision_source` are stored separately to preserve audit integrity.

## Slide 8: Technology Stack
- **Title:** Verified Technology Stack
- **Key Points:**
  - **Frontend:** React 19.3, TypeScript, Vite 8.4, Tailwind CSS 4.3, Leaflet 1.9.4, Recharts 3.11, Lucide React.
  - **Backend:** Python 3.14, Flask >=3.0, Flask-SQLAlchemy >=3.1, ReportLab >=4.1, Pytest >=8.0.
  - **AI / CV:** Ultralytics 8.4 (`YOLOv8s-seg`), PyTorch, OpenCV, NumPy, Pillow.
  - **Geo & Maps:** OpenStreetMap Tiles, Nominatim Reverse Geocoding & Search, Overpass Road Network API.
- **Recommended Visual:** Clean 4-quadrant stack summary table.
- **Speaker Notes:** Stress that all components use open-source libraries requiring zero paid API keys.

## Slide 9: AI Model & Instance Segmentation Dataset
- **Title:** YOLOv8s-seg Instance Segmentation Pipeline
- **Key Points:**
  - **Task:** Pixel-level instance segmentation (`task='segment'`), predicting class, confidence, bbox, and polygon contours.
  - **Active Weights:** `pothole_segmentation_best.pt` (`22.76 MB`, `YOLOv8s-seg`, `11.78M` params, `39.9 GFLOPs`).
  - **Dataset:** Roboflow `pothole-detection-cibuh` v1 COCO-Segmentation (`100` train / `22` valid / `23` test images; `804` polygon annotations, class `Road-Pothole` -> `Pothole`).
  - **Measured Test Metrics (`23` images / `143` instances):** Mask Precision `0.640`, Recall `0.566`, mAP@50 `0.588`, mAP@50-95 `0.273`; Box mAP@50 `0.614`.
- **Recommended Visual:** [03_ai_detection_image.png](./assets/screenshots/03_ai_detection_image.png).
- **Speaker Notes:** Be completely honest during evaluation: earlier multi-class RDD2022 detection yielded lower accuracy (`0.4705` mAP@50), so we trained and deployed `pothole_segmentation_best.pt` specifically for high-precision polygon masking of potholes.

## Slide 10: Image & Sequential Video Inspection Workflow
- **Title:** 5-Step Observation Wizard & Sequential Video Triage
- **Key Points:**
  - Image uploads feed into a progressive **5-Step Wizard** ("What did you find?" -> Severity -> GPS/Map & *"Have we recorded this before?"* -> Notes -> Confirm).
  - Video uploads (MP4/MOV/WebM) deduplicate via SHA-256, skip static frames, track potholes across frames via motion-compensated IoU, and support **Automatic Inspection** (`Auto Accepted`, `Needs Manual Review`, `Rejected`) plus **One-by-One Sequential Inspector Review**.
- **Recommended Visual:** [04_video_inspection.png](./assets/screenshots/04_video_inspection.png) and [fig_10_activity_workflows.png](./assets/diagrams/fig_10_activity_workflows.png).
- **Speaker Notes:** Emphasize that confidence alone never auto-accepts a video candidate — tracking consistency, polygon geometry, blur/luma quality, and duplicate probability are all checked.

## Slide 11: Geospatial Monitoring & Map-Matching
- **Title:** OpenStreetMap Road-Segment Monitoring & Identity Matching
- **Key Points:**
  - Browser Geolocation (`enableHighAccuracy`) + Nominatim reverse geocoding + manual correction preserving original GPS.
  - Overpass API queries drivable OSM road ways (`7-day` SQLite cache in `osm_road_cache`), snaps coordinates within `55m`, and highlights only affected sub-segments colored by worst severity.
  - Identity matcher combines Haversine distance (`45%`), defect category (`25%`), and OpenCV HSV+ORB similarity (`30%`).
- **Recommended Visual:** [05_road_map.png](./assets/screenshots/05_road_map.png).
- **Speaker Notes:** Note clearly why highlighting a clipped sub-segment rather than an entire 5 km highway prevents misleading authorities, and why GPS points fallback gracefully if Overpass is unreachable.

## Slide 12: Repair Assignment, Deadlines & Verification
- **Title:** Managed Repair Lifecycle & OpenCV + AI Verification
- **Key Points:**
  - Crew assignment, priority, and due dates (`Upcoming`, `In Progress`, `Due Soon`, `Overdue`, `Awaiting Verification`, `Rework Required`, `Verified`) with full `RepairDeadlineHistory` audit.
  - Before/after comparison aligns images via ORB + RANSAC homography, isolates the original defect ROI, compares target masks vs potential asphalt patches, and outputs `Likely Improved`, `Potentially Unsuccessful`, or `Inconclusive`.
  - **Human-in-the-loop rule:** Automated metrics never auto-approve repairs (`Verified by Inspector` requires human action).
- **Recommended Visual:** [08_repair_verification.png](./assets/screenshots/08_repair_verification.png) and [fig_09_state_damage_repair.png](./assets/diagrams/fig_09_state_damage_repair.png).
- **Speaker Notes:** Explain the `RS-000014`/`RS-000015` insight: fresh dark asphalt patches often trigger YOLO pothole predictions, so our verifier checks cavity visual change and mask alignment to warn inspectors rather than failing repaired roads blindly.

## Slide 13: Testing & Verification Results
- **Title:** Automated Testing, Model Benchmarks & System Verification
- **Key Points:**
  - **40/40 Pytest Cases Passing** (`54.12s`): Auth/RBAC, file/magic-byte security, identity matching, repair verification (10+ regression scenarios), role-based notifications & deadlines, map geometry, and 14 video/auto-inspection tests.
  - **Frontend Verification:** TypeScript compilation + Vite build (`0` errors) and `oxlint` (`0` errors).
  - Real screenshot validation across all 12 screens backed by live Bhopal dataset & YOLOv8s-seg inference.
- **Recommended Visual:** [09_analytics.png](./assets/screenshots/09_analytics.png) and test pass summary table.
- **Speaker Notes:** Emphasize genuine, reproducible evidence — zero fabricated test metrics.

## Slide 14: Limitations and Future Scope
- **Title:** Honest System Limitations & Future Roadmap
- **Key Points:**
  - *Limitations:* Deployed segmentation weights cover single class `Road-Pothole` (cracks/rutting logged via manual classification or multi-class weights); RGB cameras cannot measure physical pothole depth or subsurface compaction; SQLite & in-memory task queue limit horizontal scaling; `/api/uploads/*` routes need auth parity.
  - *Future Scope:* Multi-class segmentation weights on larger Indian road datasets, Alembic + PostgreSQL migration, Redis/Celery worker queue, offline-first mobile PWA inspection client, and stereo/LiDAR volume estimation.
- **Recommended Visual:** Two-column Limitations vs. Future Scope summary.
- **Speaker Notes:** Faculty appreciate candid engineering honesty over exaggerated claims — state clearly what the current minor project achieves vs what requires multi-semester or municipal hardware investment.

## Slide 15: Conclusion
- **Title:** Conclusion & Key Contributions
- **Key Points:**
  - Delivered a full-stack, end-to-end road monitoring and repair verification platform built around persistent defect identities (`RS-XXXXXX`).
  - Integrated genuine YOLOv8s-seg polygon masking, OpenCV homography verification, cross-frame video candidate triage, OpenStreetMap segment mapping, and role-scoped accountability notifications.
  - Modular architecture ready for academic demonstration and progressive municipal scaling.
- **Recommended Visual:** Architecture summary / Q&A prompt.
- **Speaker Notes:** Thank the panel and invite questions covering AI weights, matching math, repair verification safeguards, and database design.
