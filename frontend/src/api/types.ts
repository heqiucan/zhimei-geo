export interface OrgSummary {
  id: string;
  name: string;
  industry: string;
  plan_tier: string;
  max_seats: number;
  active_seats: number;
  monthly_probe_quota: number;
  monthly_probe_used: number;
  monthly_token_quota: number;
  monthly_token_used: number;
}

export interface UserProfile {
  user_id: string;
  email: string;
  full_name: string;
  role: 'org_admin' | 'operator' | 'compliance_reviewer' | 'viewer';
  allowed_project_ids?: string[];
}

export interface AuthSession {
  user: UserProfile;
  organization: OrgSummary;
}

export interface GeoProject {
  id: string;
  org_id: string;
  name: string;
  city: string;
  clinic_name: string;
  brand_name: string;
  brand_aliases: string[];
  doctor_names: string[];
  official_domains: string[];
  competitors: string[];
  domain_pack_id: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface MemberItem {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  allowed_project_ids: string[];
}

export interface KnowledgeSourceItem {
  id: string;
  org_id: string;
  project_id: string;
  title: string;
  category: string;
  current_version: number;
  latest_approved_version: number | null;
  status: 'draft' | 'approved' | 'expired' | 'revoked';
  expiry_state: 'none' | 'valid' | 'expiring_soon' | 'expired';
  approval_number: string;
  expires_at: string | null;
  content_text: string;
  structured_meta: Record<string, unknown>;
  approved_by_name: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeVersionItem {
  id: string;
  source_id: string;
  version: number;
  content_text: string;
  structured_meta: Record<string, unknown>;
  approval_number: string;
  expires_at: string | null;
  status: 'draft' | 'approved' | 'expired' | 'revoked';
  expiry_state: 'none' | 'valid' | 'expiring_soon' | 'expired';
  approved_by: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  created_at: string;
}

export interface KnowledgeListResponse {
  implementation_status: string;
  project_id: string;
  allowed_categories: string[];
  counts: {
    total: number;
    approved: number;
    draft: number;
    expiring_soon: number;
    expired: number;
  };
  items: KnowledgeSourceItem[];
}

export interface MachineReadableExportResponse {
  project_id: string;
  approved_source_count: number;
  schema_json_ld: string;
  llms_txt: string;
}

export interface MonitorPlatformInfo {
  id: string;
  label: string;
  configured: boolean;
  web_search: boolean;
  model?: string;
}

export interface MonitorSummaryResponse {
  implementation_status: string;
  project_id: string;
  question_count: number;
  batch_count: number;
  supported_capture_modes: string[];
  platforms: MonitorPlatformInfo[];
}

export interface GeoQuestionItem {
  id: string;
  project_id: string;
  text: string;
  city: string;
  service_line: string;
  intent: string;
  priority: 'high' | 'medium' | 'low';
  source_type: string;
  is_active: boolean;
  created_at: string;
}

export interface QuestionImportPreviewItem {
  text: string;
  original_text: string;
  city: string;
  service_line: string;
  intent: string;
  priority: 'high' | 'medium' | 'low';
  rewritten: boolean;
}

export interface QuestionImportFileResponse {
  dry_run: boolean;
  filename: string;
  raw_cell_count: number;
  ready_count: number;
  created_count: number;
  skipped_noise: number;
  skipped_duplicate_in_file: number;
  skipped_existing: number;
  service_breakdown: Record<string, number>;
  intent_breakdown: Record<string, number>;
  preview_items: QuestionImportPreviewItem[];
  created_items: GeoQuestionItem[];
}

export interface GeoBatchItem {
  id: string;
  project_id: string;
  capture_mode: string;
  platforms: string[];
  status: string;
  total_count: number;
  valid_count: number;
  failed_count: number;
  completed_count?: number;
  p0_count?: number;
  schedule_id?: string | null;
  trigger_source?: string;
  created_at: string;
  finished_at: string | null;
}

export type ScheduleFrequencyType = 'daily' | 'weekly' | 'post_publish';
export type ScheduleQuestionScope = 'all_active' | 'high_priority' | 'service_line' | 'intent';

export interface GeoScheduleItem {
  id: string;
  project_id: string;
  name: string;
  frequency_type: ScheduleFrequencyType;
  weekdays: number[];
  run_time: string;
  timezone: string;
  platforms: string[];
  question_scope: ScheduleQuestionScope;
  service_lines: string[];
  intents: string[];
  p0_alert_enabled: boolean;
  p0_alert_webhook_configured: boolean;
  p0_alert_webhook_masked: string;
  uses_global_webhook: boolean;
  reprobe_after_publish: boolean;
  is_enabled: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  last_batch_id: string | null;
  last_status: string;
  last_error: string;
  matched_question_count: number;
  estimated_quota: number;
  last_batch: GeoBatchItem | null;
  created_at: string;
  updated_at: string;
}

export interface GeoScheduleCreatePayload {
  name: string;
  frequency_type: ScheduleFrequencyType;
  weekdays: number[];
  run_time: string;
  timezone?: string;
  platforms: string[];
  question_scope: ScheduleQuestionScope;
  service_lines?: string[];
  intents?: string[];
  p0_alert_enabled: boolean;
  p0_alert_webhook?: string;
  reprobe_after_publish?: boolean;
  is_enabled?: boolean;
}

export interface GeoScheduleUpdatePayload {
  name?: string;
  frequency_type?: ScheduleFrequencyType;
  weekdays?: number[];
  run_time?: string;
  timezone?: string;
  platforms?: string[];
  question_scope?: ScheduleQuestionScope;
  service_lines?: string[];
  intents?: string[];
  p0_alert_enabled?: boolean;
  p0_alert_webhook?: string;
  reprobe_after_publish?: boolean;
  is_enabled?: boolean;
}

export interface GeoScheduleRunResponse {
  schedule: GeoScheduleItem;
  batch: GeoBatchItem;
}

export interface GeoBatchRetryResponse {
  batch: GeoBatchItem;
  retry_count: number;
}

export interface GeoCitationItem {
  domain: string;
  channel_label: string;
  url: string;
  is_official: boolean;
}

export interface GeoObservationItem {
  id: string;
  batch_id: string;
  question_id: string;
  question_text: string;
  question_city: string;
  question_intent: string;
  platform: string;
  capture_mode: string;
  model_version: string;
  web_search_enabled: boolean;
  status: string;
  error_code: string;
  answer_text: string;
  citations: GeoCitationItem[];
  mentioned: boolean;
  cited: boolean;
  official_cited?: boolean;
  third_party_cited?: boolean;
  brand_rank?: number | null;
  competitors_found: string[];
  competitor_ranks?: Record<string, number>;
  matched_fact_ids?: string[];
  fact_check?: {
    approved_fact_count?: number;
    matched_fact_ids?: string[];
    conflict_fact_ids?: string[];
    aligned_fact_ids?: string[];
    model_reviewed?: boolean;
    fallback_reason?: string;
  };
  sentiment: string;
  risk_level: string;
  inaccurate_flag: boolean;
  inaccurate_reason: string;
  created_at: string;
}

export interface PlatformMetric {
  platform: string;
  valid_count: number;
  failed_count: number;
  mention_count: number;
  citation_count: number;
  mention_rate: number | null;
  citation_rate: number | null;
}

export interface CitationMapItem {
  channel: string;
  domain: string;
  count: number;
  share: number;
  platforms: string[];
  is_official: boolean;
}

export interface SovItem {
  name: string;
  count: number;
  rate: number | null;
  is_self: boolean;
}

export interface BatchTrendItem {
  id: string;
  capture_mode: string;
  created_at: string;
  total_count: number;
  valid_count: number;
  failed_count: number;
  mention_rate: number | null;
  citation_rate: number | null;
  p0_count: number;
}

export interface ReportSummaryResponse {
  implementation_status: string;
  project_id: string;
  total_observations: number;
  valid_observations: number;
  failed_observations: number;
  mention_rate: number | null;
  citation_rate: number | null;
  p0_misstatement_count: number;
  platform_breakdown: PlatformMetric[];
  citation_map: CitationMapItem[];
  sov_list: SovItem[];
  batch_trends: BatchTrendItem[];
  note: string;
}

export interface WorkflowTaskEventItem {
  id: string;
  agent_name: string;
  step_index: number;
  status: string;
  summary: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface WorkflowTaskItem {
  id: string;
  project_id: string;
  question_id: string;
  question_text: string;
  current_step: number;
  status: string;
  draft_id: string | null;
  missing_facts: string[];
  events: WorkflowTaskEventItem[];
  created_at: string;
  updated_at: string;
}

export interface DraftPublicationItem {
  id: string;
  draft_id: string;
  revision_id: string;
  channel: string;
  published_url: string;
  published_at: string;
}

export interface WorkflowDraftItem {
  id: string;
  project_id: string;
  question_id: string;
  template_type: string;
  channel: string;
  title: string;
  current_revision: number;
  status: string;
  body_md: string;
  previous_body_md: string | null;
  source_snapshots: { title: string; version: number; category: string; excerpt: string }[];
  guardrail_report: {
    passed?: boolean;
    block_count?: number;
    findings?: { severity: string; rule: string; matched_text: string; message: string }[];
  };
  approved_by_name: string | null;
  approved_at: string | null;
  publications: DraftPublicationItem[];
  updated_at: string;
}

export interface ModelRouteStatus {
  tier: string;
  primary: string;
  fallback: string | null;
  live_keys_configured: Record<string, boolean>;
}

export interface WorkflowStatusResponse {
  implementation_status: string;
  project_id: string;
  task_count: number;
  blocked_task_count: number;
  draft_count: number;
  pending_review_drafts: number;
  model_routes?: ModelRouteStatus[];
}
