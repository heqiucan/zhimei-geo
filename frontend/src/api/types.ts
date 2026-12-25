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

export type ExpiryStatusType = 'valid' | 'expiring_soon' | 'expired';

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
  expiry_status?: ExpiryStatusType;
  days_until_expiry?: number | null;
  misstatement_count?: number;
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
  expiry_status?: ExpiryStatusType;
  days_until_expiry?: number | null;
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
    revoked?: number;
    expiring_soon: number;
    expired: number;
    with_misstatements?: number;
  };
  items: KnowledgeSourceItem[];
}

export interface MachineReadableExportResponse {
  project_id: string;
  approved_source_count: number;
  excluded_expired_count?: number;
  schema_json_ld: string;
  llms_txt: string;
}

export interface KnowledgeImportPreviewItem {
  index: number;
  title: string;
  category: string;
  approval_number: string;
  expires_at: string | null;
  content_text: string;
  expiry_status: ExpiryStatusType;
  privacy_blocked: boolean;
  privacy_reasons: string[];
  guardrail_warnings: string[];
  duplicate_existing: boolean;
  selected: boolean;
}

export interface KnowledgeImportFileResponse {
  dry_run: boolean;
  filename: string;
  raw_chunk_count: number;
  ready_count: number;
  created_count: number;
  privacy_blocked_count: number;
  duplicate_count: number;
  expired_count: number;
  items: KnowledgeImportPreviewItem[];
  created_items: KnowledgeSourceItem[];
}

export interface KnowledgeMisstatementItem {
  observation_id: string;
  batch_id: string;
  question_id: string;
  question_text: string;
  service_line: string;
  intent: string;
  platform: string;
  capture_mode: string;
  risk_level: string;
  inaccurate_reason: string;
  answer_excerpt: string;
  model_reviewed: boolean;
  created_at: string;
}

export interface KnowledgeMisstatementResponse {
  source_id: string;
  source_title: string;
  category: string;
  total_count: number;
  p0_count: number;
  items: KnowledgeMisstatementItem[];
}

export interface KnowledgeExpiryCheckResponse {
  checked_sources: number;
  expiring_soon_count: number;
  expired_count: number;
  alerted_count: number;
  webhook_sent: boolean;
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

export type QuestionPoolType = 'benchmark' | 'active' | 'candidate' | 'archived';
export type QuestionActivePoolType = 'benchmark' | 'active' | 'candidate';
export type QuestionQueryType = 'generic' | 'brand' | 'competitor' | 'cross_city' | 'noise';

export interface GeoQuestionItem {
  id: string;
  project_id: string;
  text: string;
  city: string;
  service_line: string;
  intent: string;
  priority: 'high' | 'medium' | 'low';
  source_type: string;
  pool?: QuestionPoolType;
  query_type?: QuestionQueryType;
  cluster_id?: string | null;
  is_canonical?: boolean;
  normalized_stem?: string;
  source_batch?: string;
  origin_text?: string;
  is_active: boolean;
  created_at: string;
  updated_at?: string;
}

export interface PlatformStatusBadge {
  platform: string;
  status: 'ok' | 'failed' | 'pending' | string;
  mentioned: boolean;
  cited: boolean;
  official_cited: boolean;
  brand_rank: number | null;
  rank_delta: number | null;
  risk_level: string;
  error_code: string;
  observation_id: string;
  created_at: string;
}

export interface GeoQuestionRowItem extends GeoQuestionItem {
  pool: QuestionPoolType;
  query_type: QuestionQueryType;
  cluster_id: string | null;
  is_canonical: boolean;
  normalized_stem: string;
  source_batch: string;
  origin_text: string;
  variant_count: number;
  cluster_name: string;
  valid_obs_count: number;
  failed_obs_count: number;
  p0_count: number;
  visibility_score: number | null;
  platform_statuses: PlatformStatusBadge[];
}

export interface QuestionFacetsResponse {
  total_count: number;
  active_count: number;
  benchmark_count: number;
  active_pool_count: number;
  candidate_count: number;
  archived_count: number;
  recent_7d_count: number;
  canonical_active_count: number;
  variant_active_count: number;
  health: {
    cross_city_count: number;
    duplicate_stem_groups: number;
    duplicate_question_count: number;
    noise_count: number;
    competitor_count: number;
  };
  service_lines: {
    name: string;
    count: number;
    intents: { name: string; count: number }[];
  }[];
  intents: { name: string; count: number }[];
  source_batches: { name: string; count: number }[];
  query_types: Record<string, number>;
  quota: {
    monthly_probe_quota: number;
    monthly_probe_used: number;
    remaining: number;
    remaining_pct: number;
  };
}

export interface QuestionPagedResponse {
  items: GeoQuestionRowItem[];
  total: number;
  page: number;
  page_size: number;
  collapsed_variant_count: number;
}

export interface QuestionClusterDetailResponse {
  question: GeoQuestionRowItem;
  cluster_id: string | null;
  cluster_name: string;
  variants: GeoQuestionItem[];
  observation_count: number;
  can_edit_text: boolean;
}

export interface IntakeTriageItem {
  index: number;
  raw_text: string;
  text: string;
  rewritten: boolean;
  is_short_seo: boolean;
  rewrite_suggestion: string;
  city: string;
  service_line: string;
  intent: string;
  priority: 'high' | 'medium' | 'low';
  query_type: QuestionQueryType;
  cross_city_name: string;
  matched_entity: string;
  normalized_stem: string;
  action:
    | 'create'
    | 'rewrite_create'
    | 'attach_variant'
    | 'skip_cross_city'
    | 'skip_noise'
    | 'skip_duplicate';
  matched_question_id: string | null;
  matched_question_text: string;
  matched_is_archived: boolean;
  selected: boolean;
}

export interface IntakePreviewResponse {
  filename: string;
  source_type: 'manual' | 'csv' | 'fanout';
  raw_count: number;
  create_count: number;
  attach_variant_count: number;
  warning_count: number;
  blocked_count: number;
  suggested_batch: string;
  default_pool: QuestionActivePoolType;
  items: IntakeTriageItem[];
}

export interface IntakeCommitResponse {
  created_count: number;
  attached_variant_count: number;
  source_batch: string;
  target_pool: string;
  created_ids: string[];
}

export interface EstimateCostResponse {
  question_count: number;
  platform_count: number;
  estimated_probes: number;
  monthly_probe_quota: number;
  monthly_probe_used: number;
  remaining_quota: number;
  will_exceed_quota: boolean;
  matched_question_ids: string[];
}

export interface FailureGroupItem {
  batch_id: string;
  platform: string;
  error_code: string;
  count: number;
  latest_created_at: string;
}

export interface ObservationsPagedResponse {
  items: GeoObservationItem[];
  total: number;
  page: number;
  page_size: number;
  valid_total: number;
  failed_total: number;
  failure_groups: FailureGroupItem[];
}

export interface EvidenceMatrixRow {
  question_id: string;
  question_text: string;
  service_line: string;
  intent: string;
  pool: QuestionPoolType;
  query_type: QuestionQueryType;
  latest_at: string;
  valid_count: number;
  failed_count: number;
  p0_count: number;
  platforms: Record<string, PlatformStatusBadge>;
}

export interface EvidenceMatrixResponse {
  items: EvidenceMatrixRow[];
  total: number;
  page: number;
  page_size: number;
  failure_groups: FailureGroupItem[];
  summary: {
    total_observations: number;
    valid_observations: number;
    failed_observations: number;
    official_cited_rate: number | null;
    third_party_cited_rate: number | null;
    p0_count: number;
    distinct_questions: number;
  };
}

export interface QuestionHistoryPlatformPoint {
  platform: string;
  status: string;
  mentioned: boolean;
  cited: boolean;
  official_cited: boolean;
  brand_rank: number | null;
  risk_level: string;
  error_code: string;
}

export interface QuestionHistoryPoint {
  batch_id: string;
  date: string;
  label: string;
  created_at: string;
  valid_count: number;
  failed_count: number;
  mention_rate: number | null;
  citation_rate: number | null;
  official_citation_rate: number | null;
  best_rank: number | null;
  avg_rank: number | null;
  p0_count: number;
  platforms: QuestionHistoryPlatformPoint[];
}

export interface QuestionHistoryResponse {
  question_id: string;
  question_text: string;
  service_line: string;
  intent: string;
  total_rounds: number;
  total_valid: number;
  total_failed: number;
  latest_mention_rate: number | null;
  latest_citation_rate: number | null;
  latest_best_rank: number | null;
  mention_delta_pp: number | null;
  rank_delta: number | null;
  points: QuestionHistoryPoint[];
}

export interface MonitorOverviewPlatformMetric {
  platform: string;
  snapshot_pair_count: number;
  valid_count: number;
  failed_count: number;
  mention_rate: number | null;
  citation_rate: number | null;
  official_citation_rate: number | null;
}

export interface MonitorOverviewResponse {
  days: 7 | 30 | 90 | number;
  service_line: string;
  intent: string;
  platform: string;
  pool: string;
  metric_version: string;
  analysis_version: string;
  reanalyze_run_id: string;
  available_analysis_versions: string[];
  is_demo_project: boolean;
  question_count: number;
  snapshot_pair_count: number;
  expected_pair_count: number;
  sampling_coverage_rate: number | null;
  missing_platforms: string[];
  valid_sample_count: number;
  failed_sample_count: number;
  failure_rate: number | null;
  mention_rate: number | null;
  ambiguous_mention_count: number;
  citation_rate: number | null;
  official_citation_rate: number | null;
  third_party_citation_rate: number | null;
  official_only_citation_rate: number | null;
  mixed_citation_rate: number | null;
  third_party_only_citation_rate: number | null;
  provider_citation_rate: number | null;
  inline_url_citation_rate: number | null;
  avg_brand_rank: number | null;
  top1_rank_rate: number | null;
  top3_rank_rate: number | null;
  ranked_sample_count: number;
  mention_volume_rank: number | null;
  mention_volume_total_entities: number;
  p0_count: number;
  p0_confirmed_count: number;
  p0_pending_count: number;
  p0_rate: number | null;
  approved_fact_count: number;
  available_service_lines: {
    name: string;
    count: number;
    intents: { name: string; count: number }[];
  }[];
  available_intents: { name: string; count: number }[];
  available_platforms: string[];
  platform_metrics: MonitorOverviewPlatformMetric[];
  batch_trends: BatchTrendItem[];
  observations: GeoObservationItem[];
}

export interface CityScopedAliasRule {
  alias: string;
  cities: string[];
}

export interface DisambiguationRulesResponse {
  project_id: string;
  brand_name: string;
  clinic_name: string;
  city: string;
  brand_aliases: string[];
  excluded_entities: string[];
  city_scoped_aliases: CityScopedAliasRule[];
  require_city_match_for_ambiguous: boolean;
}

export interface DisambiguationRulesPayload {
  excluded_entities: string[];
  city_scoped_aliases: CityScopedAliasRule[];
  require_city_match_for_ambiguous: boolean;
}

export interface ReanalyzeRequest {
  batch_id?: string;
  days?: number;
  mode?: 'local_rules' | 'rules_plus_llm';
  fact_snapshot_mode?: 'as_of_observation' | 'current_facts';
  limit?: number;
}

export interface AnalysisDiffItem {
  observation_id: string;
  question_id: string;
  question_text: string;
  platform: string;
  v1_mentioned: boolean;
  v2_mentioned: boolean;
  v2_mention_status: string;
  v1_risk_level: string;
  v2_risk_level: string;
  v1_brand_rank: number | null;
  v2_brand_rank: number | null;
  mention_evidence: Record<string, unknown>[];
}

export interface ReanalyzeResponse {
  is_reanalysis: boolean;
  notice: string;
  reanalyze_run_id: string;
  analysis_version: string;
  baseline_version: string;
  mode: string;
  fact_snapshot_mode: string;
  total_reanalyzed: number;
  newly_mentioned: number;
  removed_mentions: number;
  marked_ambiguous: number;
  marked_excluded: number;
  p0_added: number;
  p0_removed: number;
  rank_changed: number;
  sample_diffs: AnalysisDiffItem[];
}

export interface AnalysisRunSummary {
  reanalyze_run_id: string;
  analysis_version: string;
  mode: string;
  fact_snapshot_mode: string;
  observation_count: number;
  matched_count: number;
  ambiguous_count: number;
  p0_count: number;
  reviewed_count: number;
  created_at: string;
}

export interface ObservationAnalysisItem {
  id: string;
  observation_id: string;
  question_text: string;
  platform: string;
  analysis_version: string;
  reanalyze_run_id: string;
  mode: string;
  fact_snapshot_mode: string;
  mention_status: string;
  mentioned: boolean;
  mention_evidence: Record<string, unknown>[];
  brand_rank: number | null;
  competitors_found: string[];
  competitor_ranks: Record<string, number>;
  cited: boolean;
  official_cited: boolean;
  third_party_cited: boolean;
  provider_cited: boolean;
  inline_url_cited: boolean;
  risk_level: string;
  inaccurate_flag: boolean;
  inaccurate_reason: string;
  matched_fact_ids: string[];
  human_review_status: string;
  human_review_note: string;
  reviewed_by: string | null;
  reviewed_at: string | null;
  created_at: string;
}

export interface PublicationRefItem {
  publication_id: string;
  draft_id: string;
  revision_id: string;
  question_id: string;
  title: string;
  channel: string;
  published_url: string;
  published_at: string;
}

export interface SiteAuditCheckItem {
  key: string;
  label: string;
  passed: boolean;
  status: string;
  detail: string;
}

export interface SiteAuditItem {
  id: string;
  campaign_id: string | null;
  target_url: string;
  http_status: number | null;
  final_url: string;
  content_type: string;
  page_accessible: boolean;
  page_access_status: string;
  page_access_detail: string;
  content_published: boolean;
  jsonld_found: boolean;
  jsonld_valid: boolean;
  jsonld_types: string[];
  jsonld_matches_facts: boolean;
  llms_txt_url: string;
  llms_txt_status: string;
  llms_txt_detail: string;
  robots_txt_status: string;
  robots_rules: Record<string, string>;
  editorial_suggestions: string[];
  checks: SiteAuditCheckItem[];
  created_at: string;
}

export interface FourStageStatusItem {
  key: 'page_accessible' | 'content_published' | 'crawl_observed' | 'citation_observed' | string;
  label: string;
  status: string;
  detail: string;
}

export interface PublishCampaignCreatePayload {
  publication_id?: string | null;
  title?: string;
  channel?: string;
  published_url?: string;
  target_question_ids: string[];
  target_platforms: string[];
  baseline_analysis_version?: 'rules_v2' | 'legacy_v1';
  baseline_window_days?: number;
  notes?: string;
}

export interface PublishCampaignItem {
  id: string;
  project_id: string;
  publication_id: string | null;
  draft_id: string | null;
  revision_id: string | null;
  title: string;
  channel: string;
  published_url: string;
  published_at: string;
  target_question_ids: string[];
  target_platforms: string[];
  baseline_analysis_version: string;
  baseline_window_days: number;
  baseline_cutoff_at: string;
  baseline_snapshot: Record<string, unknown>;
  latest_audit: SiteAuditItem | null;
  reprobe_batch_id: string | null;
  reprobe_batch_status: string | null;
  reprobe_batch_ids: string[];
  four_stage_status: FourStageStatusItem[];
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface PublishCampaignReprobeResponse {
  campaign: PublishCampaignItem;
  batch: GeoBatchItem;
}

export interface PublishMetricPeriod {
  expected_pairs: number;
  snapshot_pair_count: number;
  valid_sample_count: number;
  failed_sample_count: number;
  failure_rate: number | null;
  sampling_coverage_rate: number | null;
  mention_rate: number | null;
  citation_rate: number | null;
  official_citation_rate: number | null;
  provider_citation_rate: number | null;
  inline_url_citation_rate: number | null;
  target_url_cited_count: number;
  official_domain_cited_count: number;
  avg_brand_rank: number | null;
  top1_rank_rate: number | null;
  top3_rank_rate: number | null;
  ranked_sample_count: number;
  p0_count: number;
  p0_rate: number | null;
  sample_ids: string[];
}

export interface PublishQuestionDiffItem {
  question_id: string;
  question_text: string;
  baseline_pair_count: number;
  reprobe_pair_count: number;
  baseline_mention_rate: number | null;
  reprobe_mention_rate: number | null;
  mention_delta_pp: number | null;
  baseline_avg_rank: number | null;
  reprobe_avg_rank: number | null;
  baseline_official_citation_rate: number | null;
  reprobe_official_citation_rate: number | null;
  baseline_target_url_cited_count: number;
  reprobe_target_url_cited_count: number;
  baseline_p0_count: number;
  reprobe_p0_count: number;
}

export interface PublishCampaignComparisonResponse {
  campaign: PublishCampaignItem;
  baseline: PublishMetricPeriod;
  reprobe: PublishMetricPeriod | null;
  deltas: Record<string, number | null>;
  per_question_diffs: PublishQuestionDiffItem[];
  four_stage_status: FourStageStatusItem[];
  audit_metadata: Record<string, unknown>;
  markdown_filename: string;
  markdown_content: string;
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
export type ScheduleQuestionScope =
  | 'all_active'
  | 'high_priority'
  | 'benchmark'
  | 'service_line'
  | 'intent'
  | 'source_batch';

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
  source_batches?: string[];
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
  source_batches?: string[];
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
  source_batches?: string[];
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

export interface ScheduleDashboardKpi {
  running_plans: number;
  total_plans: number;
  paused_plans: number;
  recent_7d_batches: number;
  recent_7d_valid_probes: number;
  recent_7d_failed_probes: number;
  success_rate: number | null;
  pending_anomalies: number;
  recent_7d_p0_count: number;
  monthly_probe_quota: number;
  monthly_probe_used: number;
  remaining_quota: number;
}

export interface ScheduleTimelineEvent {
  event_id: string;
  schedule_id: string | null;
  schedule_name: string;
  batch_id: string | null;
  scheduled_at: string;
  date_key: string;
  run_time: string;
  status: string;
  platforms: string[];
  question_count: number;
  completed_count: number;
  total_count: number;
  p0_count: number;
  is_past: boolean;
}

export interface ScheduleCoverageInfo {
  project_name: string;
  brand_name: string;
  active_canonical_questions: number;
  benchmark_questions: number;
  competitor_count: number;
  monitored_entities: number;
  configured_platforms: number;
  total_platforms: number;
  platforms: MonitorPlatformInfo[];
  dimensions: string[];
  expiring_kb_count: number;
  expired_kb_count: number;
}

export interface ScheduleHealthDimension {
  key: string;
  label: string;
  weight_pct: number;
  score: number | null;
  detail: string;
}

export interface ScheduleHealthInfo {
  overall_score: number | null;
  status_label: string;
  dimensions: ScheduleHealthDimension[];
}

export interface ScheduleExecutionLogItem {
  batch_id: string;
  schedule_id: string | null;
  schedule_name: string;
  trigger_source: string;
  status: string;
  created_at: string;
  finished_at: string | null;
  duration_seconds: number | null;
  total_count: number;
  valid_count: number;
  failed_count: number;
  p0_count: number;
  p0_question_ids: string[];
  mention_rate: number | null;
  mention_delta_pp: number | null;
}

export interface ScheduleDashboardResponse {
  scheduler_enabled: boolean;
  poll_seconds: number;
  today_date_key: string;
  kpi: ScheduleDashboardKpi;
  timeline_events: ScheduleTimelineEvent[];
  coverage: ScheduleCoverageInfo;
  health: ScheduleHealthInfo;
  recent_logs: ScheduleExecutionLogItem[];
}

export interface GeoCitationItem {
  domain: string;
  channel_label: string;
  url: string;
  is_official: boolean;
  source_type?: 'provider_native' | 'inline_text' | string;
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
  comments: DraftCommentItem[];
  publish_plans: PublishPlanItem[];
  rejection_reason: string | null;
  updated_at: string;
}

export interface DraftCommentItem {
  id: string;
  revision: number;
  kind: 'comment' | 'submit' | 'approve' | 'reject';
  body: string;
  author_name: string | null;
  created_at: string;
}

export interface PublishPlanItem {
  id: string;
  channel: string;
  scheduled_at: string;
  note: string;
  status: 'planned' | 'done' | 'cancelled';
  created_at: string;
}

export interface DiagnosisIssue {
  code: string;
  severity: 'high' | 'medium' | 'low';
  title: string;
  evidence: string;
  suggestion: string;
  action: string;
  question_ids: string[];
}

export interface DiagnosisResult {
  basis: string;
  batch_id: string | null;
  valid_count: number;
  failed_count: number;
  mention_count: number;
  mention_rate: number | null;
  citation_rate: number | null;
  p0_count: number;
  approved_fact_count: number;
  question_count: number;
  platforms: { platform: string; valid_count: number; mention_count: number; mention_rate: number | null }[];
  issues: DiagnosisIssue[];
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

export type AgentHealth = 'ready' | 'attention' | 'blocked' | 'offline';

export interface AgentStats {
  runs: number;
  tasks_reached: number;
  done: number;
  warn: number;
  blocked: number;
  failed: number;
  pending: number;
  success_rate: number | null;
  avg_latency_ms: number | null;
  total_tokens: number;
  last_run_at: string | null;
  /** Runs per day for the last 14 days, oldest first. */
  trend: number[];
}

export interface AgentProfile {
  id: string;
  step: number;
  name: string;
  codename: string;
  role: string;
  tagline: string;
  kind: 'retrieval' | 'rules' | 'llm' | 'human';
  kind_label: string;
  tier: string | null;
  engine: string;
  capabilities: string[];
  inputs: string[];
  outputs: string[];
  guardrails: string[];
  try_it: 'facts_preview' | 'compliance_scan' | 'model_route' | 'review_queue' | null;
  accent: string;
  mascot: 'anchor' | 'radar' | 'scribe' | 'shield' | 'gatekeeper';
  walkthrough: { title: string; body: string }[];
  example: { input: string; output: string };
  health: AgentHealth;
  health_note: string;
  stats: AgentStats;
}

export interface AgentActivityItem {
  id: string;
  task_id: string;
  agent_id: string;
  agent_name: string;
  step_index: number;
  status: string;
  summary: string;
  question_text: string;
  created_at: string | null;
}

export interface AgentsOverview {
  project_id: string;
  total_tasks: number;
  completed_tasks: number;
  agents: AgentProfile[];
  activity: AgentActivityItem[];
  recent_runs: AgentRecentRun[];
}

export interface AgentRecentRun {
  task_id: string;
  status: string;
  question_text: string;
  created_at: string | null;
  steps: { step: number; agent_id: string; status: string }[];
}

export interface AgentTraceStep {
  step: number;
  agent_id: string;
  agent_name: string;
  codename: string;
  kind: string;
  status: string;
  summary: string;
  duration_ms: number | null;
  tokens: number;
  at: string | null;
}

export interface AgentTrace {
  task_id: string;
  status: string;
  question_text: string;
  total_ms: number;
  total_tokens: number;
  steps: AgentTraceStep[];
}

export interface DiagnosisPreview {
  question_id: string;
  question_text: string;
  sample_count: number;
  mention_rate: number | null;
  official_cited_rate: number | null;
  p0_count: number;
  p1_count: number;
  gaps: string[];
  focus: string[];
  misstatements: { platform: string; severity: string; reason: string }[];
  top_competitors: { name: string; count: number }[];
  platforms: { platform: string; mentioned: boolean; brand_rank: number | null; risk_level: string; official_cited: boolean; sentiment: string }[];
  summary: string;
}

export interface GroundingFactReport {
  title: string;
  category: string;
  version: number;
  approval_number?: string;
  score: number;
  reasons: string[];
}

export interface GroundingPreview {
  count: number;
  items: { title: string; category: string; version: number; approval_number: string; excerpt: string }[];
  question_id?: string | null;
  selected?: GroundingFactReport[];
  excluded?: { source_id: string; title: string; category: string; reason_code: string; reason: string }[];
  coverage?: { code: string; label: string; status: 'covered' | 'missing'; critical: boolean; count: number }[];
  gaps?: string[];
  warnings?: { code: string; severity: string; message: string }[];
  blocked?: boolean;
  block_reason?: string;
  snapshot_hash?: string;
}

export interface ComplianceScanResult {
  domain_id: string;
  passed: boolean;
  block_count: number;
  char_count: number;
  findings: { severity: string; rule: string; matched_text: string; message: string }[];
}

export type QuotaLevel = 'ok' | 'warn' | 'critical' | 'blown';

export interface GatewayQuota {
  token_quota: number;
  token_used: number;
  token_remaining: number;
  token_pct: number;
  token_level: QuotaLevel;
  log_tokens_this_month: number;
  project_tokens_this_month: number;
  daily_avg_tokens: number;
  projected_month_tokens: number;
  days_left_at_pace: number | null;
  days_left_in_month: number;
  probe_quota: number;
  probe_used: number;
  probe_remaining: number;
  probe_pct: number;
  probe_level: QuotaLevel;
}

export interface GatewayUsage {
  calls: number;
  ok: number;
  failed: number;
  success_rate: number | null;
  tokens: number;
  avg_latency_ms: number | null;
  last_used_at: string | null;
}

export interface GatewayRouteNode extends GatewayUsage {
  provider: string;
  model: string | null;
  key_ready: boolean;
}

export interface GatewayRoute {
  tier: 'fast' | 'strong' | string;
  purpose: string;
  primary: GatewayRouteNode | null;
  fallback: GatewayRouteNode | null;
  stats: GatewayUsage;
}

export interface GatewayAlert {
  level: 'danger' | 'warn' | 'info';
  title: string;
  detail: string;
}

export interface GatewayRecentCall {
  id: string;
  created_at: string;
  tier: string;
  provider: string;
  model: string;
  operation: string;
  outcome: string;
  tokens: number | null;
  latency_ms: number | null;
  error_message: string;
}

export interface GatewayOverview {
  project_id: string;
  generated_at: string;
  quota: GatewayQuota;
  routes: GatewayRoute[];
  totals: GatewayUsage;
  by_model: (GatewayUsage & { provider: string; model: string })[];
  by_operation: (GatewayUsage & { operation: string })[];
  series: { date: string; tokens: number; calls: number; failed: number }[];
  recent_calls: GatewayRecentCall[];
  alerts: GatewayAlert[];
}
