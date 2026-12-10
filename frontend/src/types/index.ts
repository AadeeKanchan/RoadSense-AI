export type UserRole = 'ADMIN' | 'INSPECTOR' | 'MAINTENANCE' | 'PUBLIC';

export type SeverityLevel = 'Low' | 'Moderate' | 'High' | 'Critical';

export type DamageStatus =
  | 'Reported'
  | 'Verified'
  | 'Repair Initiated'
  | 'Repaired'
  | 'Monitoring'
  | 'Recurring';

export interface User {
  id: number;
  name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string | null;
}

export interface DetectionBox {
  raw_class: string;
  class_name: string;
  confidence: number;
  bbox: [number, number, number, number];
  bbox_area_ratio?: number;
  area_ratio: number;
  has_mask?: boolean;
  mask_area_ratio?: number;
  polygon?: [number, number][];
  polygon_points?: number;
}

export interface SeverityAssessment {
  predicted_severity: SeverityLevel;
  score: number;
  is_estimated: boolean;
  disclaimer: string;
  factors: {
    max_area_ratio: number;
    total_area_ratio: number;
    primary_class: string | null;
    max_confidence: number;
    detection_count: number;
  };
}

export interface ModelStatus {
  status: 'ready' | 'weights_missing' | 'generic_coco_warning' | 'load_error';
  ready: boolean;
  active_model: string | null;
  task?: string;
  available_models: Array<{
    name: string;
    display_name: string;
    description: string;
    size_mb: number;
    is_default: boolean;
  }>;
  supported_classes: string[];
  looks_like_generic_coco?: boolean;
  message: string;
}

export interface AnalyzeResult {
  status: string;
  model_version: string | null;
  task?: string;
  supported_classes: string[];
  image_dimensions: { width: number; height: number };
  detections: DetectionBox[];
  detection_count: number;
  mask_count?: number;
  inference_time_ms: number;
  annotated_image_created: boolean;
  severity_assessment: SeverityAssessment;
  message: string;
  image_path: string;
  image_url: string;
  annotated_image_path: string | null;
  annotated_image_url: string | null;
}

export interface RiskBreakdown {
  risk_score: number;
  risk_category: 'Low Risk' | 'Moderate Risk' | 'High Risk' | 'Critical Risk';
  factors: {
    severity: { label: string; raw: number; weight_pct: number; contribution: number };
    recurrence: { count: number; raw: number; weight_pct: number; contribution: number };
    observations: { count: number; raw: number; weight_pct: number; contribution: number };
    unresolved_duration: {
      days: number;
      is_resolved: boolean;
      raw: number;
      weight_pct: number;
      contribution: number;
    };
  };
}

export interface ReverseGeocodeAddress {
  house_number: string | null;
  road: string | null;
  neighbourhood: string | null;
  suburb: string | null;
  city: string | null;
  district: string | null;
  state: string | null;
  postcode: string | null;
  country: string | null;
  display_name: string | null;
  missing_fields?: string[];
  provider?: string;
  attribution?: string;
  cached?: boolean;
}

export interface DamageRecord {
  id: number;
  damage_code: string;
  damage_type: string;
  road_name: string | null;
  ward_or_zone: string | null;
  latitude: number;
  longitude: number;
  original_latitude?: number | null;
  original_longitude?: number | null;
  location_corrected?: boolean;
  location_source?: string | null;
  location_corrected_at?: string | null;
  gps_accuracy_meters?: number | null;
  address?: ReverseGeocodeAddress | null;
  identity_status?: 'Confirmed' | 'Uncertain' | string;
  initial_severity: SeverityLevel;
  reviewed_severity: SeverityLevel | null;
  effective_severity: SeverityLevel;
  severity_reviewer_id: number | null;
  severity_reviewed_at: string | null;
  severity_change_reason: string | null;
  status: DamageStatus;
  first_observed_at: string;
  last_observed_at: string;
  recurrence_count: number;
  repair_attempts: number;
  assigned_to_id: number | null;
  is_sample_data: boolean;
  observation_count?: number;
  repair_count?: number;
  risk_score?: number;
  risk_category?: string;
  risk_factors?: RiskBreakdown['factors'];
  latest_image_url?: string | null;
}

export interface ObservationRecord {
  id: number;
  damage_id: number;
  damage_code?: string | null;
  damage_status?: string | null;
  image_path: string | null;
  annotated_image_path: string | null;
  image_url: string | null;
  annotated_image_url: string | null;
  damage_type: string;
  confidence: number | null;
  detections: DetectionBox[];
  detection_model: string | null;
  inference_time_ms: number | null;
  predicted_severity: SeverityLevel;
  latitude: number;
  longitude: number;
  gps_accuracy_meters?: number | null;
  gps_timestamp?: string | null;
  road_name: string | null;
  address?: ReverseGeocodeAddress | null;
  notes: string | null;
  observed_by_name: string | null;
  is_sample_data: boolean;
  observed_at: string;
}

export interface MatchCandidate {
  damage_id: number;
  damage_code: string;
  damage_type: string;
  road_name: string | null;
  status: DamageStatus;
  effective_severity: SeverityLevel;
  latitude: number;
  longitude: number;
  distance_meters: number;
  distance_score: number;
  type_score: number;
  visual_score: number;
  visual_compared: boolean;
  total_score: number;
  recommended_match: boolean;
  will_trigger_recurrence: boolean;
  explanation: string;
  last_observed_at: string | null;
  recurrence_count: number;
  latest_image_url?: string | null;
}

export interface RoadSegment {
  segment_id: string;
  osm_way_id: number;
  road_name: string;
  highway_type: string | null;
  coordinates: [number, number][];
  length_meters: number;
  max_severity: SeverityLevel;
  damage_count: number;
  severity_counts: Record<SeverityLevel, number>;
  status_counts: Record<string, number>;
  repair_status_summary: string;
  all_repaired: boolean;
  damages: DamageRecord[];
}

export interface RoadSegmentsResponse {
  segments: RoadSegment[];
  unmatched_damages: DamageRecord[];
  geometry_available: boolean;
  unmatched_count: number;
  attribution: string;
}

export interface NearbyRoadWay {
  osm_way_id: number;
  road_name: string | null;
  highway_type: string | null;
  coordinates: [number, number][];
}

export interface AddressSearchResult {
  latitude: number;
  longitude: number;
  display_name: string;
  address: ReverseGeocodeAddress;
}

export interface RepairCandidateDetail {
  index: number;
  role: 'matched_original' | 'potential_repaired_patch' | 'newly_detected_nearby' | 'unrelated';
  class_name: string | null;
  confidence: number | null;
  area_px: number;
  area_pct?: number;
  mask_iou: number;
  recall_on_original?: number;
  precision_on_original?: number;
  centroid_shift_norm?: number;
  note: string;
}

export interface RepairMetrics {
  target_damage_code?: string | null;
  target_damage_type?: string | null;
  target_identified_before?: boolean;
  target_source?: string;
  target_roi?: [number, number, number, number];
  normalization_resolution?: string;
  areas_comparable?: boolean;
  alignment_method?: string;
  alignment_quality?: string;
  alignment_reliability?: string;
  alignment_scale_factor?: number;
  alignment_anisotropy?: number;
  alignment_inliers?: number;
  alignment_inlier_ratio?: number;
  ssim_score?: number;
  roi_ssim_score?: number;
  outer_ssim_score?: number;
  outer_luma_shift?: number;
  histogram_correlation?: number;
  changed_area_percent?: number;
  roi_changed_area_percent?: number;
  cavity_changed_percent?: number;
  local_texture_change_percent?: number;
  local_texture_note?: string;
  roughness_change_percent?: number; // legacy field compatibility
  edge_density_delta_percent?: number;
  suitability_warnings?: string[];
  patch_warning?: string | null;
  candidate_detections?: RepairCandidateDetail[];
  target_mask_metrics?: {
    before_mask_area_px: number;
    before_mask_area_pct?: number;
    after_mask_area_px: number;
    after_mask_area_pct?: number;
    patch_candidate_area_px?: number;
    mask_area_change_percent: number | null;
    before_confidence: number | null;
    after_confidence: number | null;
    patch_confidence?: number | null;
    max_mask_iou: number;
    max_bbox_iou: number;
    matched_after_count: number;
    potential_patch_count?: number;
    newly_detected_count?: number;
    unrelated_before_ignored: number;
    unrelated_after_ignored: number;
  };
  ai_comparison?: {
    detector_available: boolean;
    model_version: string | null;
    task?: string;
    before_detections: number | null;
    after_detections: number | null;
    target_before_area_px?: number;
    target_after_area_px?: number;
  };
  evidence_summary?: string[];
  system_recommendation: string;
  rationale: string;
  verification_disclaimer: string;
}

export interface RepairDeadlineHistoryItem {
  id: number;
  repair_id: number;
  previous_due_at: string | null;
  new_due_at: string | null;
  previous_assigned_to_id: number | null;
  previous_assigned_to_name: string | null;
  new_assigned_to_id: number | null;
  new_assigned_to_name: string | null;
  previous_priority: string | null;
  new_priority: string | null;
  reason: string | null;
  changed_by_name: string;
  changed_at: string | null;
}

export interface RepairRecord {
  id: number;
  damage_id: number;
  damage_code: string | null;
  damage_type: string | null;
  road_name: string | null;
  repair_date: string | null;
  initiated_at: string | null;
  assigned_at?: string | null;
  started_at?: string | null;
  due_at?: string | null;
  completed_at: string | null;
  repair_status: 'Initiated' | 'In Progress' | 'Completed' | 'Failed';
  deadline_status?:
    | 'Upcoming'
    | 'In Progress'
    | 'Due Soon'
    | 'Overdue'
    | 'Completed'
    | 'Awaiting Verification'
    | 'Rework Required'
    | 'Verified'
    | string;
  remaining_seconds?: number | null;
  is_overdue?: boolean;
  priority?: 'Low' | 'Medium' | 'High' | 'Critical' | string;
  deadline_notes?: string | null;
  assigned_to_id?: number | null;
  assigned_to_name?: string | null;
  assigned_by_name?: string | null;
  before_image_url: string | null;
  after_image_url: string | null;
  diff_image_url: string | null;
  before_annotated_url: string | null;
  after_annotated_url: string | null;
  comparison_metrics: RepairMetrics | null;
  system_recommendation: string;
  verification_status: string;
  submitted_by_name: string | null;
  reviewer_name: string | null;
  reviewed_at: string | null;
  notes: string | null;
  verification_notes: string | null;
  deadline_history?: RepairDeadlineHistoryItem[];
  is_sample_data: boolean;
  created_at: string;
  updated_at?: string | null;
}

export interface NotificationItem {
  id: number;
  recipient_id: number;
  recipient_role: UserRole;
  category: string;
  event_type: string;
  title: string;
  message: string;
  related_damage_id: number | null;
  related_repair_id: number | null;
  link_path: string | null;
  metadata: Record<string, unknown> | null;
  is_read: boolean;
  read_at: string | null;
  created_at: string | null;
}

export interface NotificationsResponse {
  notifications: NotificationItem[];
  unread_count: number;
}

export interface HistoryEvent {
  id: number;
  damage_id: number;
  damage_code: string | null;
  event_type: string;
  description: string;
  actor_name: string;
  timestamp: string;
}

export interface DamageDetail extends DamageRecord {
  risk: RiskBreakdown;
  observations: ObservationRecord[];
  repairs: RepairRecord[];
  history: HistoryEvent[];
}

export interface OverviewResponse {
  kpis: {
    total_observations: number;
    total_defects: number;
    open_damages: number;
    critical_defects: number;
    pending_repairs: number;
    verified_repairs: number;
    recurring_defects: number;
    pending_verifications: number;
    repairs_likely_improved: number;
  };
  recent_observations: Array<{
    id: number;
    damage_id: number;
    damage_code: string | null;
    damage_type: string;
    road_name: string | null;
    predicted_severity: SeverityLevel;
    observed_at: string | null;
  }>;
  road_health: {
    condition_label: string;
    average_risk_score: number;
    repair_completion_rate: number;
    recurring_damage_percentage: number;
    severity_distribution: Array<{ name: string; count: number }>;
    status_distribution: Array<{ name: string; count: number }>;
  };
  critical_sections: Array<{
    id: number;
    damage_code: string;
    damage_type: string;
    road_name: string;
    ward_or_zone: string | null;
    effective_severity: SeverityLevel;
    status: DamageStatus;
    recurrence_count: number;
    risk_score: number;
    risk_category: string;
    is_sample_data: boolean;
  }>;
  recent_activity: HistoryEvent[];
}

export interface AnalyticsChartsResponse {
  total_records: number;
  total_observations: number;
  by_type: Array<{ name: string; count: number }>;
  by_severity: Array<{ name: string; count: number }>;
  by_status: Array<{ name: string; count: number }>;
  monthly_trends: Array<{
    month: string;
    new_defects: number;
    recurring: number;
    repairs_submitted: number;
    repairs_verified: number;
  }>;
  high_risk_roads: Array<{
    road: string;
    count: number;
    recurring: number;
    max_risk: number;
  }>;
  recurrence_stats: {
    recurring_defects_count: number;
    repeated_repair_failures: number;
    avg_days_to_recurrence: number | null;
    avg_verification_hours: number | null;
    recurring_defects: Array<DamageRecord & { last_repair_date: string | null }>;
  };
}

export interface AppSettingItem {
  key: string;
  value: string;
  description: string;
  updated_at: string | null;
}

export interface VideoConfig {
  max_upload_mb: number;
  max_duration_seconds: number;
  allowed_formats: string[];
  default_sample_interval_seconds: number;
  min_width: number;
  min_height: number;
  max_width: number;
  max_height: number;
}

export interface VideoFrameItem {
  id: number;
  video_inspection_id: number;
  frame_index: number;
  timestamp_seconds: number;
  frame_url: string | null;
  annotated_frame_url: string | null;
  detection_count: number;
  is_duplicate_skipped: boolean;
  latitude: number | null;
  longitude: number | null;
  gps_accuracy_meters: number | null;
  location_source: string | null;
  gps_timestamp: string | null;
}

export interface VideoCandidateMemberFrame {
  detection_id: number;
  frame_id: number;
  frame_index: number;
  timestamp_seconds: number;
  confidence: number;
  damage_type: string;
  bbox: number[];
  polygon: number[][];
  mask_area_ratio: number | null;
  frame_url: string | null;
  annotated_frame_url: string | null;
}

export interface AutoInspectionSummary {
  total_candidates: number;
  automatically_accepted: number;
  needs_manual_review: number;
  automatically_rejected: number;
  pending_attention: number;
  duration_seconds: number;
  processing_status: string;
  evaluated_at: string;
}

export interface VideoDamageCandidate {
  id: number;
  video_inspection_id: number;
  candidate_code: string;
  damage_type: string;
  reviewed_damage_type?: string | null;
  predicted_severity: SeverityLevel;
  reviewed_severity?: SeverityLevel | null;
  max_confidence: number;
  avg_confidence: number;
  detection_count: number;
  first_frame_index: number;
  last_frame_index: number;
  first_timestamp_seconds: number;
  last_timestamp_seconds: number;
  representative_frame_id: number | null;
  representative_frame_url: string | null;
  representative_annotated_frame_url: string | null;
  representative_bbox: number[];
  representative_polygon: number[][];
  representative_detection: DetectionBox | null;
  tracking_confidence: 'High' | 'Uncertain' | string;
  tracking_notes: string | null;
  latitude: number | null;
  longitude: number | null;
  gps_accuracy_meters: number | null;
  location_source: string;
  gps_timestamp: string | null;
  status:
    | 'Pending Review'
    | 'Needs Manual Review'
    | 'Automatically Accepted'
    | 'Confirmed'
    | 'Dismissed'
    | 'Rejected'
    | string;
  decision_source?: 'AI' | 'Inspector' | null;
  auto_decision?: 'Automatically Accepted' | 'Needs Manual Review' | 'Rejected' | null;
  auto_decision_reason?: string | null;
  auto_quality?: {
    max_confidence: number;
    avg_confidence: number;
    detection_count: number;
    tracking_confidence: string;
    has_mask: boolean;
    polygon_points: number;
    mask_area_ratio: number;
    aspect_ratio: number;
    image_quality?: {
      available: boolean;
      sharpness: number | null;
      mean_luma: number | null;
    };
    duplicate_probability: number;
    duplicate_with_code: string | null;
    category_valid: boolean;
    location_available: boolean;
    location_source: string;
  } | null;
  linked_damage_id: number | null;
  linked_damage_code: string | null;
  reviewed_by_name: string | null;
  reviewed_at: string | null;
  review_notes: string | null;
  member_frames?: VideoCandidateMemberFrame[];
}

export interface VideoGpsSync {
  has_gpx: boolean;
  status: 'none' | 'synced' | 'timestamp_mismatch' | string;
  message: string | null;
}

export interface VideoInspection {
  id: number;
  video_code: string;
  original_filename: string;
  video_url: string;
  annotated_video_url: string | null;
  has_annotated_video: boolean;
  file_size_bytes: number;
  file_hash?: string | null;
  codec: string | null;
  duration_seconds: number;
  fps: number;
  width: number;
  height: number;
  total_frames: number;
  sample_interval_seconds: number;
  model_version: string | null;
  confidence_threshold: number;
  status: 'Uploaded' | 'Queued' | 'Processing' | 'Completed' | 'Failed' | string;
  progress_percent: number;
  frames_extracted: number;
  frames_processed: number;
  frames_skipped_duplicate: number;
  last_processed_frame_idx: number;
  retry_count: number;
  error_message: string | null;
  auto_inspection_enabled?: boolean;
  auto_inspection_summary?: AutoInspectionSummary | null;
  processing_stats: {
    gps_sync?: VideoGpsSync;
    total_detections?: number;
    unique_candidates?: number;
    model_status?: string;
    model_task?: string;
    cleaned_empty_frame_files?: number;
  };
  location_source: string;
  embedded_gps: {
    has_embedded_gps: boolean;
    latitude: number | null;
    longitude: number | null;
    recording_start_time: string | null;
    source_tag: string | null;
  } | null;
  recording_start_time: string | null;
  manual_latitude: number | null;
  manual_longitude: number | null;
  manual_gps_accuracy_meters: number | null;
  manual_road_name: string | null;
  manual_ward_or_zone: string | null;
  notes: string | null;
  candidate_count: number;
  total_detections: number;
  uploaded_by_name: string | null;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  candidates?: VideoDamageCandidate[];
  frames?: VideoFrameItem[];
}

export type ReviewStage =
  | 'verify_repair'
  | 'awaiting_repair_evidence'
  | 'confirm_damage'
  | 'initiate_repair'
  | 'completed';

export interface ReviewQueueItem {
  queue_id: number;
  stage: ReviewStage;
  is_pending: boolean;
  damage: DamageRecord & { latest_annotated_url?: string | null };
  repair: RepairRecord | null;
}

export interface ReviewQueueResponse {
  items: ReviewQueueItem[];
  total: number;
  pending_count: number;
  scope: 'pending' | 'completed' | 'all' | string;
}
