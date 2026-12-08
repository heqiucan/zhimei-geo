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
  created_at: string;
  finished_at: string | null;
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
  competitors_found: string[];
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
}

export interface GroundingPreview {
  count: number;
  items: { title: string; category: string; version: number; approval_number: string; excerpt: string }[];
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
