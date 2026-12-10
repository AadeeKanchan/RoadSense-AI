# RoadSense AI — REST API Documentation

All endpoints are served under `/api/*` by the Flask backend (`backend/app/routes/`). Protected routes require an `Authorization: Bearer <jwt>` HTTP header unless noted (`@require_auth_media` also accepts `?token=<jwt>` for `<video>`/`<img>` tags). JSON errors follow `{"error": "<message>"}`.

---

## 1. Health & Static Uploads

| Method | Route | Auth | Purpose | Responses |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | Public | API liveness check | `200 {"status": "ok", "service": "RoadSense AI API"}` |
| `GET` | `/api/uploads/<category>/<filename>` | None *(known gap)* | Download observation or repair image (`observations` \| `repairs`) | `200` file, `404` invalid/missing |

---

## 2. Authentication (`/api/auth`)

| Method | Route | Auth & Rate Limit | Request Body / Query | Responses |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/register` | Public, `15/min` | JSON `{name (>=2), email, password (>=8), role (INSPECTOR\|MAINTENANCE\|PUBLIC)}` | `201 {"token", "user"}`, `400`, `403` (ADMIN blocked), `409` duplicate email, `429` |
| `POST` | `/api/auth/login` | Public, `20/min` | JSON `{email, password}` | `200 {"token", "user"}`, `400`, `401`, `403` inactive user, `429` |
| `GET` | `/api/auth/me` | `@require_auth` | None | `200 {"user"}`, `401` |
| `POST` | `/api/auth/logout` | `@require_auth` | None | `200 {"message"}`, `401` |

---

## 3. User Management (`/api/users`)

| Method | Route | Auth | Request Body | Responses |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/users` | `ADMIN` | None | `200 {"users": [...]}` |
| `GET` | `/api/users/assignees` | `@require_auth` | None (active non-`PUBLIC` staff) | `200 {"users": [...]}` |
| `POST` | `/api/users` | `ADMIN` | JSON `{name, email, password (>=8), role}` | `201 {"user"}`, `400`, `409` |
| `PATCH` | `/api/users/<id>` | `ADMIN` | JSON `{name?, role?, is_active?}` | `200 {"user"}`, `400` (blocks self-demotion/deactivation), `404` |
| `DELETE` | `/api/users/<id>` | `ADMIN` | None | `200 {"message"}`, `400` (self delete blocked), `404` |

---

## 4. AI Image Detection (`/api/detections`)

| Method | Route | Auth & Rate Limit | Request Inputs | Responses |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/detections/models` | `@require_auth` | Query `model_name?` | `200` model availability (`ready`, `weights_missing`, `active_model`, `supported_classes`) |
| `POST` | `/api/detections/analyze` | `ADMIN`, `INSPECTOR`, `PUBLIC` (`30/min`) | Multipart `image` (required), `model_name?`, `confidence? (0.05..0.95)`, `road_context?` | `200` detections, polygons, masks, `annotated_image_url`, `severity_assessment`; `400`, `429`, `500` |
| `GET` | `/api/detections/history` | `@require_auth` | Query `limit?` (default `25`, max `100`) | `200 {"observations": [...]}` |

---

## 5. Damage Inventory & Persistent Identity (`/api/damages`)

| Method | Route | Auth | Request Inputs | Responses |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/damages` | `@require_auth` | Query `severity`, `damage_type`, `status`, `recurring_only`, `search`, `date_from`, `date_to`, `sort_by` (`last_observed`\|`risk`) | `200 {"damages": [...], "total": int}` |
| `POST` | `/api/damages/match-candidates` | `@require_auth` | JSON `{latitude, longitude, damage_type?, image_path?}` | `200 {"threshold_score", "max_distance_meters", "candidates": [...]}` |
| `POST` | `/api/damages` | `ADMIN`, `INSPECTOR`, `PUBLIC` | JSON `{latitude, longitude, damage_type, predicted_severity?, reviewed_severity?, image_path?, annotated_image_path?, road_name?, ward_or_zone?, notes?, confidence?, detection_model?, detections?, merge_damage_id?, identity_decision?, gps_accuracy_meters?, gps_timestamp?, address?}` | `201` new (`Reported` for PUBLIC, `Verified` for staff) or `200` merged; flags `Recurring` if previously `Repaired`/`Monitoring` |
| `GET` | `/api/damages/<id>` | `@require_auth` | None (strips internal repair assignee/deadline fields for `PUBLIC`) | `200` damage + `risk`, `observations`, `repairs`, `history`; `404` |
| `PATCH` | `/api/damages/<id>` | `ADMIN`, `INSPECTOR` | JSON `{reviewed_severity?, severity_change_reason?, status?, road_name?, ward_or_zone?, assigned_to_id?, identity_status?}` | `200 {"damage"}`, `400`, `404` |
| `PATCH` | `/api/damages/<id>/location` | `ADMIN`, `INSPECTOR` | JSON `{latitude?, longitude?, road_name?, ward_or_zone?, address?, reason?}` | `200 {"damage"}` (preserves original GPS) |
| `DELETE` | `/api/damages/<id>` | `ADMIN` | None | `200 {"message"}`, `404` |

---

## 6. Video Inspection & Automatic Candidate Triage (`/api/videos`)

| Method | Route | Auth & Rate Limit | Request Inputs | Responses |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/videos/config` | `@require_auth` | None | `200` limits (`max_upload_mb`, `max_duration_seconds`, `allowed_formats`, resolution bounds) |
| `GET` | `/api/videos` | `@require_auth` | Query `limit?` (default `30`, max `100`) | `200 {"videos": [...]}` |
| `POST` | `/api/videos/upload` | `ADMIN`, `INSPECTOR`, `PUBLIC` (`20/min`) | Multipart `video` (required MP4/MOV/WebM), `gpx?`, `sample_interval_seconds?`, `confidence?`, `model_name?`, `latitude?`, `longitude?`, `recording_start_time?`, `road_name?`, `ward_or_zone?`, `auto_inspect?`, `force_reprocess?`, `sync?` | `200 {"duplicate_prevented": true, "video"}` or `201 {"video", "gps_sync"}`; `400`, `429` |
| `GET` | `/api/videos/<id>` | `@require_auth` | None | `200 {"video"}` (includes `candidates` with `member_frames`, `frames`, `auto_inspection_summary`) |
| `POST` | `/api/videos/<id>/retry` | `ADMIN`, `INSPECTOR`, `PUBLIC` | Query `force?`, `sync?` | `200 {"video"}`, `409` if currently `Processing` or already `Completed` |
| `DELETE` | `/api/videos/<id>` | `ADMIN`, `INSPECTOR` | None | `200 {"message"}`, `409` if `Processing` |
| `POST` | `/api/videos/<id>/auto-inspect` | `ADMIN`, `INSPECTOR` | None | `200 {"video", "auto_inspection_summary"}`, `409` if not `Completed` |
| `POST` | `/api/videos/candidates/<id>/match` | `@require_auth` | JSON `{latitude?, longitude?}` | `200` nearby matches (`400` if coordinates missing) |
| `POST` | `/api/videos/candidates/<id>/confirm` | `ADMIN`, `INSPECTOR` | JSON `{latitude?, longitude?, damage_type?, reviewed_severity?, road_name?, ward_or_zone?, notes?, merge_damage_id?, allow_override?}` | `201 {"candidate", "damage", "observation", "recurrence_triggered"}`, `400`, `409` |
| `POST` | `/api/videos/candidates/<id>/dismiss` | `ADMIN`, `INSPECTOR` | JSON `{review_notes?}` | `200 {"candidate"}` (`status="Dismissed"`, `decision_source="Inspector"`) |
| `POST` | `/api/videos/candidates/<id>/reject` | `ADMIN`, `INSPECTOR` | JSON `{review_notes?}` | `200 {"candidate"}` (`status="Rejected"`, `decision_source="Inspector"`) |
| `POST` | `/api/videos/candidates/<id>/override` | `ADMIN`, `INSPECTOR` | JSON `{status ("Needs Manual Review"\|"Pending Review"\|"Rejected"), damage_type?, reviewed_severity?, review_notes?}` | `200 {"candidate"}`, `400`, `409` if already `Confirmed` |
| `GET` | `/api/videos/<id>/media/<kind>` | `@require_auth_media` | Path `kind`: `original` \| `annotated` | Conditional video stream (`200`/`206`), `404` |
| `GET` | `/api/videos/<id>/frames/<fid>/<kind>` | `@require_auth_media` | Path `kind`: `original` \| `annotated` | `200` JPEG frame, `404` |

---

## 7. Geospatial Services (`/api/geo`)

| Method | Route | Auth & Rate Limit | Query Params | Responses |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/geo/reverse-geocode` | `@require_auth` (`30/min`) | `lat`, `lon` | `200 {"latitude", "longitude", "address"}`, `502` on upstream Nominatim failure |
| `GET` | `/api/geo/search` | `@require_auth` (`30/min`) | `q`, `limit?` (max `8`) | `200 {"results": [...]}` |
| `GET` | `/api/geo/roads` | `@require_auth` | `lat`, `lon`, `radius?` (`40..400`) | `200 {"available", "roads", "attribution"}` |
| `GET` | `/api/geo/road-segments` | `@require_auth` | Filters: `severity`, `damage_type`, `status`, `search`, `date_from`, `date_to` | `200 {"segments", "unmatched_damages", "geometry_available", "unmatched_count", "attribution"}` |
| `GET` | `/api/geo/road-segments/<damage_id>` | `@require_auth` | None | `200 {"damage_id", "segment", "geometry_available", "nearby_roads", "attribution"}` |

---

## 8. Repair Lifecycle & Verification (`/api/repairs`)

| Method | Route | Auth | Request Inputs | Responses |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/repairs` | `@require_auth` (`MAINTENANCE` scoped to own/unassigned) | Query `damage_id?`, `verification_status?` | `200 {"repairs": [...]}` |
| `GET` | `/api/repairs/queue` | `@require_auth` | Query `scope` (`pending`\|`all`\|`completed`), `include_damage_id?` | `200 {"items", "total", "pending_count", "scope"}` |
| `POST` | `/api/repairs/initiate` | `ADMIN`, `INSPECTOR`, `MAINTENANCE` | Form/JSON: `damage_id`, `notes?`, `assigned_to_id?`, `due_at?`, `priority?`, `deadline_notes?`, file `before_image?` | `201 {"repair", "damage"}`, `409` if already repaired or active repair exists |
| `POST` | `/api/repairs/<id>/start` | `ADMIN`, `INSPECTOR`, `MAINTENANCE` | None (marks `In Progress`, `started_at`) | `200 {"repair", "damage"}`, `403`, `409` |
| `PATCH` | `/api/repairs/<id>/assignment` | `ADMIN`, `INSPECTOR` | JSON `{assigned_to_id?, due_at?, priority?, reason?, deadline_notes?}` (`reason` required when changing existing `due_at`) | `200 {"repair"}` |
| `POST` | `/api/repairs/<id>/submit` | `ADMIN`, `INSPECTOR`, `MAINTENANCE` | Multipart `after_image` (required), `before_image?`, `notes?` | `200 {"repair"}` (runs OpenCV + YOLOv8 comparison), `400`, `403` |
| `POST` | `/api/repairs/<id>/verify` | `ADMIN`, `INSPECTOR` | JSON `{decision ("approve"\|"reject"\|"re_inspect"), verification_notes?, damage_status?, expected_updated_at?, allow_reopen?}` | `200 {"repair", "damage"}`, `409` concurrency/finalized conflict |

---

## 9. Notifications, Analytics, Reports & Settings

| Module | Method & Route | Auth | Purpose / Key Inputs |
| :--- | :--- | :--- | :--- |
| Notifications | `GET /api/notifications` | `@require_auth` | Query `unread_only`, `category`, `limit`; triggers throttled deadline sweep |
| Notifications | `POST /api/notifications/<id>/read` | `@require_auth` | Marks recipient notification read (`403` if another user) |
| Notifications | `POST /api/notifications/read-all` | `@require_auth` | Marks all user notifications read |
| Notifications | `POST /api/notifications/check-deadlines` | `ADMIN`, `INSPECTOR` | Manually triggers deadline reminder sweep |
| Analytics | `GET /api/analytics/overview` | `@require_auth` | Dashboard KPIs, road health, critical sections, recent observations & activity |
| Analytics | `GET /api/analytics/charts` | `@require_auth` | Filtered trends, defect distribution, severity breakdown, high-risk roads |
| Reports | `GET /api/reports/preview` | `ADMIN`, `INSPECTOR`, `MAINTENANCE` | Preview up to 50 filtered damage records |
| Reports | `GET /api/reports/export` | `ADMIN`, `INSPECTOR`, `MAINTENANCE` | Query `format=pdf\|csv`, `title?`, plus filters |
| Settings | `GET /api/settings` | `@require_auth` | Returns configurable thresholds & live AI `model_status` |
| Settings | `PUT /api/settings` | `ADMIN` | JSON `{settings: {key: numeric_value}}` |
| Settings | `POST` / `DELETE /api/settings/sample-data` | `ADMIN` | Load or remove labeled Bhopal demonstration records |
