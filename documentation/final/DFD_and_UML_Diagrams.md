# RoadSense AI — Data Flow & UML Diagrams

**Project Name:** RoadSense AI  
**Purpose:** Editable Mermaid source diagrams paired with rendered diagram figures used in the final project report.

---

## 1. Data Flow Diagrams (DFDs)

### 1.1 DFD Level 0 — Context Diagram

![DFD Level 0 Context Diagram](./assets/diagrams/fig_02_dfd_level0.png)

- **External Entities**:
  - `Citizen (PUBLIC)`: Submits road damage reports with photos/videos and GPS; receives updates strictly for their own reports.
  - `Inspector (INSPECTOR)`: Inspects detections, reviews sequential video candidates, verifies repairs, manages deadlines, and updates damage status/location.
  - `Maintenance Team (MAINTENANCE)`: Views assigned repairs, starts work, uploads before/after repair evidence photos.
  - `Administrator (ADMIN)`: Manages user accounts, system thresholds, operational alerts, reports, and demonstration data.
  - `OpenStreetMap Ecosystem (Nominatim & Overpass API)`: External geocoding and road-way geometry services queried over HTTPS.
- **Central Process (`0.0 RoadSense AI`)**: Coordinates detection, persistent damage tracking, mapping, repair verification, notifications, and analytics.

```mermaid
flowchart LR
    Citizen["Citizen (PUBLIC)"]
    Inspector["Inspector (INSPECTOR)"]
    Maint["Maintenance Team (MAINTENANCE)"]
    Admin["Administrator (ADMIN)"]
    OSM["OpenStreetMap (Nominatim & Overpass)"]
    Sys(("0.0 RoadSense AI"))

    Citizen -- "Damage photos, videos, GPS, notes" --> Sys
    Sys -- "Own report status & repair completion alerts" --> Citizen

    Inspector -- "Confirmations, overrides, repair assignments, verification sign-off" --> Sys
    Sys -- "AI masks, match scores, video candidates, verification evidence" --> Inspector

    Maint -- "Repair start status, after-repair evidence photos" --> Sys
    Sys -- "Repair assignments, deadlines, overdue & rework alerts" --> Maint

    Admin -- "User roles, threshold settings, sample data actions" --> Sys
    Sys -- "KPIs, analytics charts, PDF/CSV exports, critical alerts" --> Admin

    Sys -. "Reverse geocode, address search, Overpass road queries" .-> OSM
    OSM -. "Structured address components & road geometries" .-> Sys
```

---

### 1.2 DFD Level 1 — System Decomposition

![DFD Level 1 Decomposition](./assets/diagrams/fig_03_dfd_level1.png)

- **Processes**:
  - `1.0 Auth & User Management`: Registration, login, JWT verification, role-based access enforcement (`D1: users`).
  - `2.0 AI Detection & Video Processing`: Single-image inference and asynchronous video frame extraction, tracking, and automatic inspection (`D2: video_*`).
  - `3.0 Geospatial Mapping & Geocoding`: Nominatim geocoding, Overpass road fetching, coordinate snapping, and sub-segment clipping (`D4: osm_road_cache`).
  - `4.0 Damage Identity & Observation Management`: 5-step observation wizard, Haversine/visual matching, persistent `RS-XXXXXX` creation/merging (`D3: damages, observations, damage_history`).
  - `5.0 Repair Assignment & Deadline Tracking`: Repair initiation, maintenance assignment, due dates, work start, and deadline history (`D5: repairs, repair_deadline_history`).
  - `6.0 Repair Verification`: OpenCV ORB/RANSAC alignment, ROI visual analysis, YOLOv8s-seg target mask comparison, and human inspector decision (`D5`).
  - `7.0 Role-Based Notification Engine`: Event-driven deduplicated notifications and deadline reminder sweeps (`D6: notifications`).
  - `8.0 Analytics & Report Generation`: Database KPI aggregation, chart filtering, and CSV/PDF export (`D3, D5`).

```mermaid
flowchart TB
    U["All Roles (PUBLIC / INSPECTOR / MAINTENANCE / ADMIN)"]
    GeoExt["OpenStreetMap Nominatim & Overpass"]

    P1(("1.0 Auth & RBAC"))
    P2(("2.0 AI Image & Video Pipeline"))
    P3(("3.0 Geospatial & OSM Map Matching"))
    P4(("4.0 Identity Matching & Observations"))
    P5(("5.0 Repair Assignment & Deadlines"))
    P6(("6.0 Repair Verification"))
    P7(("7.0 Role-Based Notifications"))
    P8(("8.0 Analytics & PDF/CSV Reports"))

    D1[("D1: users")]
    D2[("D2: video_inspections, frames, detections, candidates")]
    D3[("D3: damages, observations, damage_history")]
    D4[("D4: osm_road_cache, app_settings")]
    D5[("D5: repairs, repair_deadline_history")]
    D6[("D6: notifications")]

    U --> P1 <--> D1
    U -- "Images, Videos, GPX" --> P2 --> D2
    P2 -- "Confirmed Candidates" --> P4
    U -- "GPS / Address" --> P3 <--> D4
    P3 <-. "HTTP API" .-> GeoExt
    P3 -- "Resolved Address & Snapped Segment" --> P4
    P4 <--> D3
    D3 -- "Confirmed Damage ID" --> P5
    P5 <--> D5
    P5 -- "Before/After Images" --> P6 <--> D5
    P6 -- "Verified / Repaired Update" --> D3
    P4 & P5 & P6 -- "Domain Events" --> P7 --> D6
    D3 & D5 --> P8 --> U
```

---

### 1.3 DFD Level 2 — AI Video Processing & Target-Specific Repair Verification

![DFD Level 2 Video and Repair Verification](./assets/diagrams/fig_04_dfd_level2_video_repair.png)

```mermaid
flowchart LR
    subgraph VideoSub["Process 2.0 Decomposition (Video Inspection)"]
        V1(("2.1 Validate MP4/MOV/WebM & SHA-256"))
        V2(("2.2 Extract Keyframes & Skip Duplicates"))
        V3(("2.3 YOLOv8s-seg Frame Inference"))
        V4(("2.4 Cross-Frame Motion IoU Tracker"))
        V5(("2.5 Auto Inspection Rules"))
        V6(("2.6 Sequential Inspector Review"))
        DV1[("D2a: video_inspections & video_frames")]
        DV2[("D2b: video_detections & candidates")]
        D3V[("D3: damages & observations")]

        V1 --> V2 --> V3 --> V4 --> V5 --> V6
        V2 & V3 --> DV1
        V4 & V5 --> DV2
        V6 -- "Confirm Damage" --> D3V
    end

    subgraph RepairSub["Process 6.0 Decomposition (Repair Verification)"]
        R1(("6.1 Extract Target ROI & Normalize Size"))
        R2(("6.2 ORB + RANSAC Homography Alignment"))
        R3(("6.3 ROI SSIM, Texture & Cavity Change"))
        R4(("6.4 Target Mask Overlap & Patch Distinction"))
        R5(("6.5 Automated Assessment"))
        R6(("6.6 Mandatory Inspector Sign-Off"))
        DR1[("D5: repairs & metrics_json")]
        DR2[("uploads/repairs/ diff & mask maps")]

        R1 --> R2 --> R3 --> R4 --> R5 --> R6
        R3 & R4 --> DR2
        R5 & R6 --> DR1
    end
```

---

## 2. UML Diagrams

### 2.1 Use Case Diagram

![UML Use Case Diagram](./assets/diagrams/fig_06_use_case.png)

```mermaid
flowchart LR
    Citizen(["Citizen (PUBLIC)"])
    Inspector(["Inspector (INSPECTOR)"])
    Maint(["Maintenance Team (MAINTENANCE)"])
    Admin(["Administrator (ADMIN)"])

    subgraph RoadSense["RoadSense AI System"]
        UC1(["Register / Login / View Notifications"])
        UC2(["Upload Image or Video & Run YOLOv8s-seg"])
        UC3(["Log Observation via 5-Step Wizard"])
        UC4(["View Geospatial Road Map & Own Reports"])
        UC5(["Run Automatic Video Inspection & Sequential Review"])
        UC6(["Confirm Damages, Merge Identities & Edit Locations"])
        UC7(["Assign Repairs, Manage Deadlines & Verify Outcomes"])
        UC8(["Start Repair Work & Submit Before/After Evidence"])
        UC9(["View Analytics, Export PDF/CSV Reports"])
        UC10(["Manage Users, Parameters & Sample Data"])
    end

    Citizen --- UC1 & UC2 & UC3 & UC4
    Inspector --- UC1 & UC2 & UC3 & UC4 & UC5 & UC6 & UC7 & UC9
    Maint --- UC1 & UC4 & UC8 & UC9
    Admin --- UC1 & UC5 & UC6 & UC7 & UC9 & UC10
```

---

### 2.2 Class Diagram (Core Domain Models)

```mermaid
classDiagram
    class User {
        +int id
        +string name
        +string email
        +string password_hash
        +string role
        +bool is_active
        +set_password(raw)
        +check_password(raw) bool
    }
    class Damage {
        +int id
        +string damage_code
        +string damage_type
        +float latitude
        +float longitude
        +bool location_corrected
        +string initial_severity
        +string reviewed_severity
        +string status
        +int recurrence_count
        +int repair_attempts
        +effective_severity string
    }
    class Observation {
        +int id
        +int damage_id
        +string image_path
        +string annotated_image_path
        +string damage_type
        +float confidence
        +string bbox_json
        +float latitude
        +float longitude
        +int video_candidate_id
    }
    class Repair {
        +int id
        +int damage_id
        +string repair_status
        +string verification_status
        +string system_recommendation
        +string comparison_metrics_json
        +datetime due_at
        +string priority
        +compute_deadline_info() dict
    }
    class RepairDeadlineHistory {
        +int id
        +int repair_id
        +datetime previous_due_at
        +datetime new_due_at
        +string reason
    }
    class VideoInspection {
        +int id
        +string video_code
        +string file_hash
        +string status
        +bool auto_inspection_enabled
        +string auto_inspection_summary_json
    }
    class VideoDamageCandidate {
        +int id
        +int video_inspection_id
        +string candidate_code
        +string status
        +string decision_source
        +string auto_decision
        +int linked_damage_id
    }
    class Notification {
        +int id
        +int recipient_id
        +string category
        +string event_type
        +string dedup_key
        +bool is_read
    }

    User "1" --> "*" Damage : creates / reviews
    Damage "1" --> "*" Observation : aggregates
    Damage "1" --> "*" Repair : tracks
    Damage "1" --> "*" DamageHistory : audits
    Repair "1" --> "*" RepairDeadlineHistory : logs
    VideoInspection "1" --> "*" VideoDamageCandidate : groups
    VideoDamageCandidate "0..*" --> "0..1" Damage : links
    User "1" --> "*" Notification : receives
```

---

### 2.3 Activity Diagrams (Citizen Reporting & Video Inspection)

![UML Activity Diagrams](./assets/diagrams/fig_10_activity_workflows.png)

```mermaid
flowchart TD
    AStart([Start Citizen Reporting]) --> A1["Capture Photo & Run YOLOv8s-seg"]
    A1 --> A2["Step 1: Select Damage Category"]
    A2 --> A3["Step 2: Select Severity (AI Suggestion)"]
    A3 --> A4["Step 3: Capture GPS / Nominatim / Adjust Map Pin"]
    A4 --> A5{"Nearby Existing Match Found?"}
    A5 -- Yes --> A6["Select: Same Damage / New Damage / Not Sure"]
    A5 -- No --> A7["Step 4: Add Optional Notes"]
    A6 --> A7
    A7 --> A8["Step 5: Submit Observation (POST /api/damages)"]
    A8 --> A9["Create Damage (status='Reported') + Notify Citizen & Inspectors"]
    A9 --> AEnd([End])
```

```mermaid
flowchart TD
    VStart([Start Video Inspection]) --> V1["Upload MP4/MOV/WebM (+ Optional GPX & Auto-Inspect Toggle)"]
    V1 --> V2{"Duplicate SHA-256 Hash?"}
    V2 -- Yes --> VReuse["Return Existing VideoInspection (Skip Reprocessing)"]
    V2 -- No --> V3["Sample Frames, Skip Stationary Duplicates, Run YOLOv8s-seg"]
    V3 --> V4["Track Across Frames into Unique VideoDamageCandidates"]
    V4 --> V5{"Auto Inspection Enabled?"}
    V5 -- Yes --> V6["Classify: Auto Accepted / Needs Review / Rejected + Summary"]
    V5 -- No --> V7["Sequential One-by-One Inspector UI"]
    V6 --> V7
    V7 --> V8{"Inspector Action"}
    V8 -- Confirm --> V9["Save Permanent Damage + Observation, Advance Queue"]
    V8 -- Reject --> V10["Mark Rejected (Inspector), Advance Queue"]
    V8 -- Skip --> V11["Leave Status Unchanged, Advance Queue"]
    V9 & V10 & V11 --> VEnd([End])
```

---

### 2.4 Sequence Diagram — Image-Based Damage Detection

```mermaid
sequenceDiagram
    actor User as Citizen / Inspector
    participant UI as DetectionPage + ObservationWizard
    participant API as Flask (/api/detections & /damages)
    participant YOLO as RoadDamageDetector (YOLOv8s-seg)
    participant Match as Identity Matcher
    participant DB as SQLite + Uploads

    User->>UI: Upload road image (JPG/PNG/WEBP)
    UI->>API: POST /api/detections/analyze (multipart + JWT)
    API->>API: Validate extension, <=10MB, Pillow verify()
    API->>YOLO: detect(image_path, conf_threshold)
    YOLO->>YOLO: Run YOLOv8s-seg predict() + mask deduplication
    YOLO-->>API: Detections, polygons, mask overlay, severity proxy
    API-->>UI: Return annotated_image_url + AI estimates
    User->>UI: Complete Steps 1-3 (Category, Severity, GPS)
    UI->>API: POST /api/damages/match-candidates (lat, lon, type, img)
    API->>Match: Haversine + Category + HSV/ORB scoring
    Match-->>UI: Scored candidate list
    User->>UI: Confirm Step 5 (New / Merge / Not Sure)
    UI->>API: POST /api/damages
    API->>DB: Save Damage (RS-XXXXXX), Observation, DamageHistory, Notifications
    API-->>UI: 201 Created / 200 Merged
```

---

### 2.5 Sequence Diagram — Video Upload & Sequential Inspection

![Sequence Diagram Video Inspection](./assets/diagrams/fig_07_sequence_video.png)

---

### 2.6 Sequence Diagram — Repair Assignment & Verification

![Sequence Diagram Repair Verification](./assets/diagrams/fig_08_sequence_repair.png)

---

### 2.7 State Diagrams — Damage & Repair Lifecycles

![State Diagrams Damage and Repair Lifecycle](./assets/diagrams/fig_09_state_damage_repair.png)

```mermaid
stateDiagram-v2
    [*] --> Reported : Citizen submits observation
    [*] --> Verified : Inspector confirms video / wizard observation
    Reported --> Verified : Inspector confirms damage
    Verified --> Repair_Initiated : Repair initiated
    Repair_Initiated --> Repaired : Inspector approves repair
    Repair_Initiated --> Monitoring : Inspector selects monitoring
    Repaired --> Recurring : Follow-up observation merged
    Monitoring --> Recurring : Follow-up observation merged
    Recurring --> Repair_Initiated : Re-initiate repair
```

```mermaid
stateDiagram-v2
    [*] --> Initiated : POST /api/repairs/initiate (Upcoming / Due Soon)
    Initiated --> In_Progress : Maintenance clicks Start Work
    Initiated --> Completed : Direct evidence upload
    In_Progress --> Completed : Maintenance uploads after_image
    Completed --> Verified_by_Inspector : Decision = approve
    Completed --> Rejected_by_Inspector : Decision = reject (Rework Required)
    Completed --> Pending_Review : Decision = re_inspect
    Rejected_by_Inspector --> Completed : Crew resubmits new evidence
```
