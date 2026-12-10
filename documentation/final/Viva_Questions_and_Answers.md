# RoadSense AI — Faculty Viva Questions and Answers

This guide provides accurate, codebase-verified answers to likely technical, architectural, and AI/ML viva questions for a 5th-semester B.Tech CSE (AI & ML) minor project evaluation.

---

### Q1. How is RoadSense AI different from a standard "pothole detector" project?
**Answer:** A standard detector takes a single photo, draws bounding boxes, and forgets about it. RoadSense AI assigns every confirmed defect a **permanent identity (`RS-XXXXXX`)** stored in SQLite (`damages` table) and tracks its complete lifecycle: follow-up observations merged via GPS + visual matching, repair initiation with crew assignment and deadlines, before/after OpenCV + AI repair verification, and automatic **`Recurring`** flagging if a previously repaired defect reappears at the same location.

### Q2. Which exact YOLO model and weights are currently running in the project, and is it object detection or instance segmentation?
**Answer:** The active model configured by default (`DEFAULT_MODEL_WEIGHTS=pothole_segmentation_best.pt`) is **YOLOv8s-seg** (`Ultralytics 8.4`, `task='segment'`, `11,779,987` parameters, `85` fused layers, `39.9 GFLOPs`). It performs **pixel-level instance segmentation** rather than detection-only bounding boxes: in addition to bounding boxes and confidence scores, it predicts polygon contours (`masks.xy`) outlining the irregular pothole boundary, allowing exact pixel/polygon area calculation inside `backend/app/ai/detector.py` and `repair_verifier.py`. Its single trained class is `Road-Pothole` (normalized to `Pothole`).

### Q3. Why does the model only detect `Road-Pothole` automatically, even though the UI lists cracks and surface rutting?
**Answer:** During development we evaluated RDD2022 4-class object detection (`Longitudinal Crack`, `Transverse Crack`, `Alligator Cracking`, `Pothole`), which achieved `0.4705` mAP@50, and then trained a higher-precision **YOLOv8s-seg** model specifically on the Roboflow COCO-Segmentation `pothole-detection-cibuh` dataset (`100` train / `22` valid / `23` test images, `804` polygon annotations) to gain pixel-level pothole masks (`0.588` Mask mAP@50 and `0.640` Mask Precision on the held-out 23-image test split). Because the codebase **never fabricates predictions**, `RoadDamageDetector` reads classes directly from `model.names` (`Road-Pothole`), while inspectors can classify additional crack categories manually in Step 1 of the Observation Wizard or drop multi-class `.pt` weights into `backend/model_weights/`.

### Q4. How do you estimate damage severity from a 2D image without a depth sensor?
**Answer:** `backend/app/ai/severity.py` computes a modular visual severity score combining normalized mask area ratio (or bounding-box fallback), defect class weight (`Pothole=1.35`, `Alligator Cracking=1.25`, `Surface Rutting=1.15`, cracks `0.95–1.0`), confidence, and multi-defect bonus. Crucially, the UI and database explicitly preserve `initial_severity` with a disclaimer that 2D image area is a **visual proxy**, not a physical depth or width measurement, and allow human inspectors to record an overridden `reviewed_severity` separately.

### Q5. How does the Persistent Damage Identity Matching algorithm work, and why doesn't GPS alone merge two reports?
**Answer:** Implemented in `backend/app/services/matching.py`, `find_matching_damages()` filters damages within `max(match_distance_meters * 2.5, 75m)` via Haversine distance and computes a composite score out of 100:
- Geographic distance (`0–45` points)
- Category compatibility (`0–25` points; identical match = `25`, related crack family = `13`)
- Visual similarity (`0–30` points; `55%` OpenCV HSV color histogram correlation + `45%` ORB keypoint descriptor match)
If visual comparison is unavailable, scores are capped at `82.0`, and matches require category or visual corroboration (`type_score > 0 or visual_score >= 18.0`). Thus, GPS inaccuracies (`10–30m`) never silently merge a pothole with an adjacent crack.

### Q6. Explain the `Repair Verification` pipeline. What happens when a freshly paved asphalt patch looks dark like a pothole?
**Answer:** In `backend/app/ai/repair_verifier.py`, we align the after-image onto the before-image coordinate frame using **ORB keypoints + Lowe's ratio test + RANSAC homography** (with scale/anisotropy distortion checks and `resize_fallback`). Instead of counting all defects in the whole frame, it isolates the **Target ROI** around the original defect mask and matches after-detections by mask IoU, centroid displacement, and recall/precision overlap. If the original pothole contour vanishes and strong cavity visual change occurs (`>= 35%`), but YOLO flags a large shifted dark patch overlapping it, the verifier distinguishes that candidate as a **`potential_repaired_patch`** warning and assesses `Likely Improved` rather than falsely failing the repair. Automated assessment never sets `Verified by Inspector` — human approval is mandatory.

### Q7. How does video inspection avoid creating 20 duplicate damage records for the same pothole?
**Answer:** `backend/app/services/video_service.py` addresses duplication at three levels:
1. **Upload level**: Computes SHA-256 `file_hash` during chunked upload to block accidental duplicate reprocessing of the same video.
2. **Frame level**: Compares grayscale histogram correlation and MSE against the previous sampled frame (`VIDEO_FRAME_SIMILARITY_THRESHOLD = 0.985`) to skip stationary/redundant frames.
3. **Cross-frame tracking (`track_detections_across_frames`)**: Uses smoothed pixel velocity estimation, motion-compensated bounding-box IoU, mask IoU, and normalized centroid distance with strict 1-to-1 greedy frame matching so the same pothole moving across frames groups into **one `VideoDamageCandidate`**, while two distinct side-by-side potholes in the same frame remain separate candidates.

### Q8. In Automatic Video Inspection, why don't you auto-accept every detection with confidence >= 0.72?
**Answer:** Confidence alone is brittle against motion blur, lighting artifacts, or single-frame reflections. `evaluate_candidate_auto_inspection()` requires **multiple independent rules simultaneously**: multi-frame consistency (`detection_count >= 2` and `tracking_confidence == 'High'`), valid polygon mask geometry (`has_mask`, `>= 4` polygon vertices, area `>= 0.003`), acceptable Laplacian sharpness (`>= 25`) and exposure luma (`35–225`), and low duplicate overlap probability (`< 0.55`). Single-frame high-confidence detections or `Uncertain` tracks are explicitly routed to **`Needs Manual Review`** with human-readable reasons.

### Q9. How does RoadSense AI map road segments instead of just plotting dots, and what happens if OpenStreetMap is offline?
**Answer:** `backend/app/services/road_network.py` fetches drivable highway ways (`motorway` through `residential`/`service`) from the **Overpass API**, caches them for 7 days in the SQLite `osm_road_cache` table, projects each damage point orthogonally onto the nearest road centerline within `55m`, splits clusters separated by `> 130m`, and clips only the supported affected polyline (`35m` buffer) colored by worst severity. If Overpass is unreachable or coordinates exceed `55m`, the system never invents fake road geometries — it returns unmatched damages in `unmatched_damages` as dashed point markers (`geometry_available` notice).

### Q10. How are notifications kept private across roles, and how are deadlines enforced?
**Answer:** `backend/app/services/notification_service.py` persists deduplicated `Notification` rows per `(recipient_id, dedup_key)` and enforces role filtering: `PUBLIC` citizens only receive notifications for their own `created_by_id` damages (with internal maintenance assignee names stripped in `GET /api/damages/<id>`); `MAINTENANCE` crews receive alerts only for repairs assigned to them. `Repair.compute_deadline_info()` computes dynamic states (`Upcoming`, `In Progress`, `Due Soon`, `Overdue`, `Awaiting Verification`, `Rework Required`, `Verified`), requires a written `reason` whenever changing an existing `due_at` (`RepairDeadlineHistory`), and triggers overdue alerts during reminder sweeps.

### Q11. What security controls are implemented, and what security gaps remain?
**Answer:** Implemented controls include Werkzeug **PBKDF2-HMAC** password hashing, **HMAC-SHA256 JWT** verification checking `exp` and `User.is_active`, server-side `@require_roles` RBAC (blocking self-signup as `ADMIN`), file extension/size/Pillow/magic-byte verification, path traversal blocking (`resolve_safe_upload_path`), XML XXE rejection (`<!DOCTYPE` / `<!ENTITY`) in GPX parsing, and sliding-window rate limiting. Known gaps honestly documented include: unauthenticated access to `/api/uploads/<category>/<filename>` by UUID filename, in-memory single-process rate-limit buckets, and local default `SECRET_KEY` fallback if unset in `.env`.

### Q12. Why did you choose SQLite + Flask instead of PostgreSQL + Microservices?
**Answer:** For a 5th-semester minor project runnable on a student workstation, SQLite in **WAL mode** (`busy_timeout=5000`) with Flask-SQLAlchemy provides full ACID transactions, relational foreign keys across 13 tables, and zero external database server overhead, while keeping `DATABASE_URL` configurable in `Config` so migrating to PostgreSQL + Alembic in future work requires minimal structural changes.
