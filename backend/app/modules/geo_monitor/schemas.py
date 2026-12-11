"""Pydantic v2 schemas for GEO question bank, governance & dual-track monitoring (A-line)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PoolType = Literal["benchmark", "active", "candidate", "archived"]
ActivePoolType = Literal["benchmark", "active", "candidate"]
QueryType = Literal["generic", "brand", "competitor", "cross_city", "noise"]
ScheduleScopeType = Literal["all_active", "high_priority", "benchmark", "service_line", "intent", "source_batch"]


class QuestionCreateRequest(BaseModel):
    text: str = Field(min_length=2, max_length=300)
    city: str = Field(default="", max_length=64)
    service_line: str = Field(default="抗衰光电", max_length=64)
    intent: str = Field(default="品类与城市找院", max_length=64)
    priority: Literal["high", "medium", "low"] = "high"
    source_type: Literal["manual", "csv", "fanout"] = "manual"
    pool: ActivePoolType | None = None
    source_batch: str = Field(default="", max_length=80)


class QuestionBatchCreateRequest(BaseModel):
    items: list[QuestionCreateRequest] = Field(min_length=1, max_length=2000)


class QuestionImportPreviewItem(BaseModel):
    text: str
    original_text: str
    city: str
    service_line: str
    intent: str
    priority: Literal["high", "medium", "low"]
    rewritten: bool = False


class QuestionImportFileResponse(BaseModel):
    dry_run: bool
    filename: str
    raw_cell_count: int
    ready_count: int
    created_count: int
    skipped_noise: int
    skipped_duplicate_in_file: int
    skipped_existing: int
    service_breakdown: dict[str, int]
    intent_breakdown: dict[str, int]
    preview_items: list[QuestionImportPreviewItem]
    created_items: list[QuestionItem] = Field(default_factory=list)


class QuestionItem(BaseModel):
    id: str
    project_id: str
    text: str
    city: str
    service_line: str
    intent: str
    priority: str
    source_type: str
    pool: str = "candidate"
    query_type: str = "generic"
    cluster_id: str | None = None
    is_canonical: bool = True
    normalized_stem: str = ""
    source_batch: str = ""
    origin_text: str = ""
    is_active: bool
    created_at: str
    updated_at: str = ""


class PlatformStatusBadge(BaseModel):
    platform: str
    status: str  # ok | failed | pending
    mentioned: bool = False
    cited: bool = False
    official_cited: bool = False
    brand_rank: int | None = None
    rank_delta: int | None = None  # positive = improved rank (e.g. #3 -> #1 => +2)
    risk_level: str = "none"
    error_code: str = ""
    observation_id: str = ""
    created_at: str = ""


class QuestionRowItem(QuestionItem):
    variant_count: int = 0
    cluster_name: str = ""
    valid_obs_count: int = 0
    failed_obs_count: int = 0
    p0_count: int = 0
    visibility_score: int | None = None
    platform_statuses: list[PlatformStatusBadge] = Field(default_factory=list)


class IntentFacetItem(BaseModel):
    name: str
    count: int


class ServiceLineFacetItem(BaseModel):
    name: str
    count: int
    intents: list[IntentFacetItem] = Field(default_factory=list)


class NamedCountItem(BaseModel):
    name: str
    count: int


class QuestionHealthSummary(BaseModel):
    cross_city_count: int = 0
    duplicate_stem_groups: int = 0
    duplicate_question_count: int = 0
    noise_count: int = 0
    competitor_count: int = 0


class QuotaSnapshot(BaseModel):
    monthly_probe_quota: int
    monthly_probe_used: int
    remaining: int
    remaining_pct: float


class QuestionFacetsResponse(BaseModel):
    total_count: int
    active_count: int
    benchmark_count: int
    active_pool_count: int
    candidate_count: int
    archived_count: int
    recent_7d_count: int
    canonical_active_count: int
    variant_active_count: int
    health: QuestionHealthSummary
    service_lines: list[ServiceLineFacetItem] = Field(default_factory=list)
    intents: list[NamedCountItem] = Field(default_factory=list)
    source_batches: list[NamedCountItem] = Field(default_factory=list)
    query_types: dict[str, int] = Field(default_factory=dict)
    quota: QuotaSnapshot


class QuestionPagedResponse(BaseModel):
    items: list[QuestionRowItem]
    total: int
    page: int
    page_size: int
    collapsed_variant_count: int = 0


class QuestionClusterDetailResponse(BaseModel):
    question: QuestionRowItem
    cluster_id: str | None = None
    cluster_name: str = ""
    variants: list[QuestionItem] = Field(default_factory=list)
    observation_count: int = 0
    can_edit_text: bool = True


class QuestionUpdateRequest(BaseModel):
    text: str | None = Field(default=None, min_length=2, max_length=300)
    city: str | None = Field(default=None, max_length=64)
    service_line: str | None = Field(default=None, max_length=64)
    intent: str | None = Field(default=None, max_length=64)
    priority: Literal["high", "medium", "low"] | None = None
    pool: PoolType | None = None
    query_type: QueryType | None = None
    source_batch: str | None = Field(default=None, max_length=80)


class QuestionForkRequest(BaseModel):
    text: str = Field(min_length=2, max_length=300)
    service_line: str | None = Field(default=None, max_length=64)
    intent: str | None = Field(default=None, max_length=64)
    priority: Literal["high", "medium", "low"] | None = None
    pool: ActivePoolType | None = None
    source_batch: str | None = Field(default=None, max_length=80)
    archive_original: bool = True


class QuestionBatchActionRequest(BaseModel):
    question_ids: list[str] = Field(default_factory=list, max_length=2000)
    action: Literal[
        "move_pool",
        "update_category",
        "merge_cluster",
        "archive",
        "restore",
        "auto_cluster_duplicates",
    ]
    pool: ActivePoolType | None = None
    service_line: str | None = Field(default=None, max_length=64)
    intent: str | None = Field(default=None, max_length=64)
    query_type: QueryType | None = None
    source_batch: str | None = Field(default=None, max_length=80)
    priority: Literal["high", "medium", "low"] | None = None
    canonical_question_id: str | None = Field(default=None, max_length=36)
    cluster_name: str | None = Field(default=None, max_length=120)


class QuestionBatchActionResponse(BaseModel):
    affected_count: int
    action: str
    cluster_id: str | None = None
    message: str


class IntakeTriageItem(BaseModel):
    index: int
    raw_text: str
    text: str
    rewritten: bool = False
    is_short_seo: bool = False
    rewrite_suggestion: str = ""
    city: str = ""
    service_line: str = "综合医美"
    intent: str = "品类与城市找院"
    priority: Literal["high", "medium", "low"] = "medium"
    query_type: QueryType = "generic"
    cross_city_name: str = ""
    matched_entity: str = ""
    normalized_stem: str = ""
    action: Literal[
        "create",
        "rewrite_create",
        "attach_variant",
        "skip_cross_city",
        "skip_noise",
        "skip_duplicate",
    ]
    matched_question_id: str | None = None
    matched_question_text: str = ""
    matched_is_archived: bool = False
    selected: bool = True


class IntakePreviewResponse(BaseModel):
    filename: str
    source_type: Literal["manual", "csv", "fanout"]
    raw_count: int
    create_count: int
    attach_variant_count: int
    warning_count: int
    blocked_count: int
    suggested_batch: str
    default_pool: ActivePoolType
    items: list[IntakeTriageItem]


class IntakeCommitItem(BaseModel):
    text: str = Field(min_length=2, max_length=300)
    origin_text: str = Field(default="", max_length=300)
    city: str = Field(default="", max_length=64)
    service_line: str = Field(default="", max_length=64)
    intent: str = Field(default="", max_length=64)
    priority: Literal["high", "medium", "low"] | None = None
    query_type: QueryType | None = None
    action: Literal["create", "attach_variant"] = "create"
    attach_to_question_id: str | None = Field(default=None, max_length=36)


class IntakeCommitRequest(BaseModel):
    source_type: Literal["manual", "csv", "fanout"] = "manual"
    target_pool: ActivePoolType = "candidate"
    source_batch: str = Field(default="", max_length=80)
    items: list[IntakeCommitItem] = Field(min_length=1, max_length=2000)


class IntakeCommitResponse(BaseModel):
    created_count: int
    attached_variant_count: int
    source_batch: str
    target_pool: str
    created_ids: list[str] = Field(default_factory=list)


class EstimateCostRequest(BaseModel):
    platforms: list[str] = Field(min_length=1, max_length=6)
    question_ids: list[str] = Field(default_factory=list, max_length=2000)
    pool: str | None = None
    service_line: str | None = None
    intent: str | None = None
    source_batch: str | None = None
    query_type: str | None = None
    only_canonical: bool = True
    q: str | None = None
    recent_days: int | None = None


class EstimateCostResponse(BaseModel):
    question_count: int
    platform_count: int
    estimated_probes: int
    monthly_probe_quota: int
    monthly_probe_used: int
    remaining_quota: int
    will_exceed_quota: bool
    matched_question_ids: list[str] = Field(default_factory=list)


class FanoutPreviewRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=64)
    city: str = Field(default="", max_length=64)


class OnlineBatchCreateRequest(BaseModel):
    platforms: list[str] = Field(min_length=1, max_length=6)
    question_ids: list[str] = Field(default_factory=list)


class ManualObservationCreateRequest(BaseModel):
    question_id: str = Field(min_length=1, max_length=36)
    platform: str = Field(min_length=1, max_length=32)
    answer_text: str = Field(min_length=2, max_length=20000)
    citation_urls: list[str] = Field(default_factory=list)
    web_search_enabled: bool = True


class ObservationItem(BaseModel):
    id: str
    batch_id: str
    question_id: str
    question_text: str
    question_city: str
    question_intent: str
    platform: str
    capture_mode: str
    model_version: str
    web_search_enabled: bool
    status: str
    error_code: str
    answer_text: str
    citations: list[dict]
    mentioned: bool
    cited: bool
    official_cited: bool = False
    third_party_cited: bool = False
    brand_rank: int | None = None
    competitors_found: list[str]
    competitor_ranks: dict[str, int] = Field(default_factory=dict)
    matched_fact_ids: list[str] = Field(default_factory=list)
    fact_check: dict = Field(default_factory=dict)
    sentiment: str
    risk_level: str
    inaccurate_flag: bool
    inaccurate_reason: str
    created_at: str


class FailureGroupItem(BaseModel):
    batch_id: str
    platform: str
    error_code: str
    count: int
    latest_created_at: str


class ObservationsPagedResponse(BaseModel):
    items: list[ObservationItem]
    total: int
    page: int
    page_size: int
    valid_total: int
    failed_total: int
    failure_groups: list[FailureGroupItem] = Field(default_factory=list)


class EvidenceSummaryMetrics(BaseModel):
    total_observations: int = 0
    valid_observations: int = 0
    failed_observations: int = 0
    official_cited_rate: float | None = None
    third_party_cited_rate: float | None = None
    p0_count: int = 0
    distinct_questions: int = 0


class EvidenceMatrixRow(BaseModel):
    question_id: str
    question_text: str
    service_line: str
    intent: str
    pool: str
    query_type: str
    latest_at: str
    valid_count: int
    failed_count: int
    p0_count: int
    platforms: dict[str, PlatformStatusBadge] = Field(default_factory=dict)


class EvidenceMatrixResponse(BaseModel):
    items: list[EvidenceMatrixRow]
    total: int
    page: int
    page_size: int
    failure_groups: list[FailureGroupItem] = Field(default_factory=list)
    summary: EvidenceSummaryMetrics


class QuestionHistoryPlatformPoint(BaseModel):
    platform: str
    status: str
    mentioned: bool = False
    cited: bool = False
    official_cited: bool = False
    brand_rank: int | None = None
    risk_level: str = "none"
    error_code: str = ""


class QuestionHistoryPoint(BaseModel):
    batch_id: str
    date: str
    label: str
    created_at: str
    valid_count: int
    failed_count: int
    mention_rate: float | None = None
    citation_rate: float | None = None
    official_citation_rate: float | None = None
    best_rank: int | None = None
    avg_rank: float | None = None
    p0_count: int = 0
    platforms: list[QuestionHistoryPlatformPoint] = Field(default_factory=list)


class QuestionHistoryResponse(BaseModel):
    question_id: str
    question_text: str
    service_line: str
    intent: str
    total_rounds: int
    total_valid: int
    total_failed: int
    latest_mention_rate: float | None = None
    latest_citation_rate: float | None = None
    latest_best_rank: int | None = None
    mention_delta_pp: float | None = None
    rank_delta: int | None = None
    points: list[QuestionHistoryPoint] = Field(default_factory=list)


class MonitorOverviewBatchTrend(BaseModel):
    id: str
    capture_mode: str
    created_at: str
    valid_count: int
    failed_count: int
    mention_rate: float | None = None
    citation_rate: float | None = None
    p0_count: int = 0


class MonitorOverviewPlatformMetric(BaseModel):
    platform: str
    snapshot_pair_count: int = 0
    valid_count: int = 0
    failed_count: int = 0
    mention_rate: float | None = None
    citation_rate: float | None = None
    official_citation_rate: float | None = None


class MonitorOverviewResponse(BaseModel):
    days: int
    service_line: str = ""
    intent: str = ""
    platform: str = ""
    pool: str = ""
    # Metric & analysis version transparency (Batch 1)
    metric_version: str = "overview_snapshot_v2"
    analysis_version: str = "legacy_v1"
    reanalyze_run_id: str = ""
    available_analysis_versions: list[str] = Field(default_factory=list)
    is_demo_project: bool = False
    question_count: int = 0
    # Snapshot cross-section denominator: unique (question_id, platform) pairs with latest valid obs
    snapshot_pair_count: int = 0
    expected_pair_count: int = 0
    sampling_coverage_rate: float | None = None
    missing_platforms: list[str] = Field(default_factory=list)
    valid_sample_count: int = 0
    failed_sample_count: int = 0
    failure_rate: float | None = None
    # Five transparent core metrics (computed strictly on snapshot cross-section)
    mention_rate: float | None = None
    ambiguous_mention_count: int = 0
    citation_rate: float | None = None
    official_citation_rate: float | None = None
    third_party_citation_rate: float | None = None
    # Mutually exclusive citation breakdown (adds up to <= citation_rate, never > 100%)
    official_only_citation_rate: float | None = None
    mixed_citation_rate: float | None = None
    third_party_only_citation_rate: float | None = None
    # Native provider search citation vs inline model-written URL split (P0-10)
    provider_citation_rate: float | None = None
    inline_url_citation_rate: float | None = None
    # Separate brand rank metrics (P1-09): explicit recommendation rank vs mention-count leaderboard
    avg_brand_rank: float | None = None
    top1_rank_rate: float | None = None
    top3_rank_rate: float | None = None
    ranked_sample_count: int = 0
    mention_volume_rank: int | None = None
    mention_volume_total_entities: int = 0
    # Fact conflict breakdown (confirmed vs pending review)
    p0_count: int = 0
    p0_confirmed_count: int = 0
    p0_pending_count: int = 0
    p0_rate: float | None = None
    approved_fact_count: int = 0
    available_service_lines: list[ServiceLineFacetItem] = Field(default_factory=list)
    available_intents: list[NamedCountItem] = Field(default_factory=list)
    available_platforms: list[str] = Field(default_factory=list)
    platform_metrics: list[MonitorOverviewPlatformMetric] = Field(default_factory=list)
    batch_trends: list[MonitorOverviewBatchTrend] = Field(default_factory=list)
    observations: list[ObservationItem] = Field(default_factory=list)


class BatchItem(BaseModel):
    id: str
    project_id: str
    capture_mode: str
    platforms: list[str]
    status: str
    total_count: int
    valid_count: int
    failed_count: int
    completed_count: int = 0
    p0_count: int = 0
    schedule_id: str | None = None
    trigger_source: str = "manual"
    created_at: str
    finished_at: str | None


class ScheduleCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    frequency_type: Literal["daily", "weekly", "post_publish"] = "weekly"
    weekdays: list[int] = Field(default_factory=lambda: [1, 3, 5])
    run_time: str = Field(default="09:00", max_length=5)
    timezone: str = Field(default="Asia/Shanghai", max_length=40)
    platforms: list[str] = Field(min_length=1, max_length=6)
    question_scope: ScheduleScopeType = "all_active"
    service_lines: list[str] = Field(default_factory=list)
    intents: list[str] = Field(default_factory=list)
    source_batches: list[str] = Field(default_factory=list)
    p0_alert_enabled: bool = True
    p0_alert_webhook: str = Field(default="", max_length=500)
    reprobe_after_publish: bool = False
    is_enabled: bool = True


class ScheduleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    frequency_type: Literal["daily", "weekly", "post_publish"] | None = None
    weekdays: list[int] | None = None
    run_time: str | None = Field(default=None, max_length=5)
    timezone: str | None = Field(default=None, max_length=40)
    platforms: list[str] | None = Field(default=None, min_length=1, max_length=6)
    question_scope: ScheduleScopeType | None = None
    service_lines: list[str] | None = None
    intents: list[str] | None = None
    source_batches: list[str] | None = None
    p0_alert_enabled: bool | None = None
    p0_alert_webhook: str | None = Field(default=None, max_length=500)
    reprobe_after_publish: bool | None = None
    is_enabled: bool | None = None


class ScheduleItem(BaseModel):
    id: str
    project_id: str
    name: str
    frequency_type: str
    weekdays: list[int]
    run_time: str
    timezone: str
    platforms: list[str]
    question_scope: str
    service_lines: list[str]
    intents: list[str]
    source_batches: list[str] = Field(default_factory=list)
    p0_alert_enabled: bool
    p0_alert_webhook_configured: bool
    p0_alert_webhook_masked: str
    uses_global_webhook: bool = False
    reprobe_after_publish: bool
    is_enabled: bool
    next_run_at: str | None
    last_run_at: str | None
    last_batch_id: str | None
    last_status: str
    last_error: str
    matched_question_count: int
    estimated_quota: int
    last_batch: BatchItem | None = None
    created_at: str
    updated_at: str


class ScheduleRunResponse(BaseModel):
    schedule: ScheduleItem
    batch: BatchItem


class BatchRetryResponse(BaseModel):
    batch: BatchItem
    retry_count: int


class ScheduleDashboardKpi(BaseModel):
    running_plans: int
    total_plans: int
    paused_plans: int
    recent_7d_batches: int
    recent_7d_valid_probes: int
    recent_7d_failed_probes: int
    success_rate: float | None
    pending_anomalies: int
    recent_7d_p0_count: int
    monthly_probe_quota: int
    monthly_probe_used: int
    remaining_quota: int


class ScheduleTimelineEvent(BaseModel):
    event_id: str
    schedule_id: str | None
    schedule_name: str
    batch_id: str | None = None
    scheduled_at: str
    date_key: str
    run_time: str
    status: str  # running | queued | completed | partial_failed | failed | cancelled | upcoming
    platforms: list[str] = Field(default_factory=list)
    question_count: int = 0
    completed_count: int = 0
    total_count: int = 0
    p0_count: int = 0
    is_past: bool = False


class ScheduleCoverageInfo(BaseModel):
    project_name: str
    brand_name: str
    active_canonical_questions: int
    benchmark_questions: int
    competitor_count: int
    monitored_entities: int
    configured_platforms: int
    total_platforms: int
    platforms: list[dict] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    expiring_kb_count: int = 0
    expired_kb_count: int = 0


class ScheduleHealthDimension(BaseModel):
    key: str
    label: str
    weight_pct: int
    score: float | None
    detail: str


class ScheduleHealthInfo(BaseModel):
    overall_score: float | None
    status_label: str
    dimensions: list[ScheduleHealthDimension] = Field(default_factory=list)


class ScheduleExecutionLogItem(BaseModel):
    batch_id: str
    schedule_id: str | None
    schedule_name: str
    trigger_source: str
    status: str
    created_at: str
    finished_at: str | None
    duration_seconds: int | None
    total_count: int
    valid_count: int
    failed_count: int
    p0_count: int
    p0_question_ids: list[str] = Field(default_factory=list)
    mention_rate: float | None
    mention_delta_pp: float | None


class ScheduleDashboardResponse(BaseModel):
    scheduler_enabled: bool
    poll_seconds: int
    today_date_key: str
    kpi: ScheduleDashboardKpi
    timeline_events: list[ScheduleTimelineEvent] = Field(default_factory=list)
    coverage: ScheduleCoverageInfo
    health: ScheduleHealthInfo
    recent_logs: list[ScheduleExecutionLogItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Brand Disambiguation, Analysis Versions & Immutable Offline Reanalysis
# ---------------------------------------------------------------------------


class CityScopedAliasRule(BaseModel):
    alias: str = Field(min_length=1, max_length=80)
    cities: list[str] = Field(min_length=1)


class DisambiguationRulesPayload(BaseModel):
    excluded_entities: list[str] = Field(default_factory=list)
    city_scoped_aliases: list[CityScopedAliasRule] = Field(default_factory=list)
    require_city_match_for_ambiguous: bool = False


class DisambiguationRulesResponse(BaseModel):
    project_id: str
    brand_name: str
    clinic_name: str
    city: str
    brand_aliases: list[str] = Field(default_factory=list)
    excluded_entities: list[str] = Field(default_factory=list)
    city_scoped_aliases: list[CityScopedAliasRule] = Field(default_factory=list)
    require_city_match_for_ambiguous: bool = False


class ReanalyzeRequest(BaseModel):
    batch_id: str | None = None
    days: int | None = Field(default=None, ge=1, le=365)
    mode: Literal["local_rules", "rules_plus_llm"] = "local_rules"
    fact_snapshot_mode: Literal["as_of_observation", "current_facts"] = "as_of_observation"
    limit: int | None = Field(default=2000, ge=1, le=5000)


class AnalysisDiffItem(BaseModel):
    observation_id: str
    question_id: str
    question_text: str
    platform: str
    v1_mentioned: bool
    v2_mentioned: bool
    v2_mention_status: str
    v1_risk_level: str
    v2_risk_level: str
    v1_brand_rank: int | None = None
    v2_brand_rank: int | None = None
    mention_evidence: list[dict] = Field(default_factory=list)


class ReanalyzeResponse(BaseModel):
    is_reanalysis: bool = True
    notice: str = "离线重算仅使用新规则重新解释既有原文，不代表平台复测效果变化。"
    reanalyze_run_id: str
    analysis_version: str
    baseline_version: str
    mode: str
    fact_snapshot_mode: str
    total_reanalyzed: int
    newly_mentioned: int = 0
    removed_mentions: int = 0
    marked_ambiguous: int = 0
    marked_excluded: int = 0
    p0_added: int = 0
    p0_removed: int = 0
    rank_changed: int = 0
    sample_diffs: list[AnalysisDiffItem] = Field(default_factory=list)


class AnalysisRunSummary(BaseModel):
    reanalyze_run_id: str
    analysis_version: str
    mode: str
    fact_snapshot_mode: str
    observation_count: int
    matched_count: int
    ambiguous_count: int
    p0_count: int
    reviewed_count: int
    created_at: str


class ObservationAnalysisItem(BaseModel):
    id: str
    observation_id: str
    question_text: str = ""
    platform: str = ""
    analysis_version: str
    reanalyze_run_id: str
    mode: str
    fact_snapshot_mode: str
    mention_status: str
    mentioned: bool
    mention_evidence: list[dict] = Field(default_factory=list)
    brand_rank: int | None = None
    competitors_found: list[str] = Field(default_factory=list)
    competitor_ranks: dict[str, int] = Field(default_factory=dict)
    cited: bool
    official_cited: bool
    third_party_cited: bool
    provider_cited: bool
    inline_url_cited: bool
    risk_level: str
    inaccurate_flag: bool
    inaccurate_reason: str
    matched_fact_ids: list[str] = Field(default_factory=list)
    human_review_status: str
    human_review_note: str
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    created_at: str


class ObservationAnalysisReviewRequest(BaseModel):
    decision: Literal["confirmed_match", "confirmed_false_positive", "confirmed_p0", "dismissed_p0"]
    note: str = Field(default="", max_length=500)


# ---------------------------------------------------------------------------
# Publish Verification, Lightweight Site Audit & Post-Publish Reprobe (Batch 2)
# ---------------------------------------------------------------------------


class PublicationRefItem(BaseModel):
    publication_id: str
    draft_id: str
    revision_id: str
    question_id: str
    title: str
    channel: str
    published_url: str
    published_at: str


class SiteAuditItem(BaseModel):
    id: str
    campaign_id: str | None = None
    target_url: str
    http_status: int | None = None
    final_url: str = ""
    content_type: str = ""
    page_accessible: bool = False
    page_access_status: str = "network_error"
    page_access_detail: str = ""
    content_published: bool = False
    jsonld_found: bool = False
    jsonld_valid: bool = False
    jsonld_types: list[str] = Field(default_factory=list)
    jsonld_matches_facts: bool = False
    llms_txt_url: str = ""
    llms_txt_status: str = "missing"
    llms_txt_detail: str = ""
    robots_txt_status: str = "missing"
    robots_rules: dict[str, str] = Field(default_factory=dict)
    editorial_suggestions: list[str] = Field(default_factory=list)
    checks: list[dict] = Field(default_factory=list)
    created_at: str


class PublishCampaignCreateRequest(BaseModel):
    publication_id: str | None = Field(default=None, max_length=36)
    title: str = Field(default="", max_length=200)
    channel: str = Field(default="official_web", max_length=32)
    published_url: str = Field(default="", max_length=500)
    target_question_ids: list[str] = Field(default_factory=list, max_length=200)
    target_platforms: list[str] = Field(default_factory=lambda: ["deepseek", "zhipu"], min_length=1, max_length=6)
    baseline_analysis_version: Literal["rules_v2", "legacy_v1"] = "rules_v2"
    baseline_window_days: int = Field(default=30, ge=1, le=90)
    notes: str = Field(default="", max_length=1000)


class PublishCampaignItem(BaseModel):
    id: str
    project_id: str
    publication_id: str | None = None
    draft_id: str | None = None
    revision_id: str | None = None
    title: str
    channel: str
    published_url: str
    published_at: str
    target_question_ids: list[str] = Field(default_factory=list)
    target_platforms: list[str] = Field(default_factory=list)
    baseline_analysis_version: str = "rules_v2"
    baseline_window_days: int = 30
    baseline_cutoff_at: str
    baseline_snapshot: dict = Field(default_factory=dict)
    latest_audit: SiteAuditItem | None = None
    reprobe_batch_id: str | None = None
    reprobe_batch_status: str | None = None
    reprobe_batch_ids: list[str] = Field(default_factory=list)
    four_stage_status: list[dict] = Field(default_factory=list)
    notes: str = ""
    created_at: str
    updated_at: str


class PublishCampaignReprobeResponse(BaseModel):
    campaign: PublishCampaignItem
    batch: BatchItem


class PublishMetricPeriod(BaseModel):
    expected_pairs: int = 0
    snapshot_pair_count: int = 0
    valid_sample_count: int = 0
    failed_sample_count: int = 0
    failure_rate: float | None = None
    sampling_coverage_rate: float | None = None
    mention_rate: float | None = None
    citation_rate: float | None = None
    official_citation_rate: float | None = None
    provider_citation_rate: float | None = None
    inline_url_citation_rate: float | None = None
    target_url_cited_count: int = 0
    official_domain_cited_count: int = 0
    avg_brand_rank: float | None = None
    top1_rank_rate: float | None = None
    top3_rank_rate: float | None = None
    ranked_sample_count: int = 0
    p0_count: int = 0
    p0_rate: float | None = None
    sample_ids: list[str] = Field(default_factory=list)


class PublishQuestionDiffItem(BaseModel):
    question_id: str
    question_text: str
    baseline_pair_count: int = 0
    reprobe_pair_count: int = 0
    baseline_mention_rate: float | None = None
    reprobe_mention_rate: float | None = None
    mention_delta_pp: float | None = None
    baseline_avg_rank: float | None = None
    reprobe_avg_rank: float | None = None
    baseline_official_citation_rate: float | None = None
    reprobe_official_citation_rate: float | None = None
    baseline_target_url_cited_count: int = 0
    reprobe_target_url_cited_count: int = 0
    baseline_p0_count: int = 0
    reprobe_p0_count: int = 0


class PublishCampaignComparisonResponse(BaseModel):
    campaign: PublishCampaignItem
    baseline: PublishMetricPeriod
    reprobe: PublishMetricPeriod | None = None
    deltas: dict[str, float | int | None] = Field(default_factory=dict)
    per_question_diffs: list[PublishQuestionDiffItem] = Field(default_factory=list)
    four_stage_status: list[dict] = Field(default_factory=list)
    audit_metadata: dict = Field(default_factory=dict)
    markdown_filename: str
    markdown_content: str


# ---------------------------------------------------------------------------
# PostgreSQL Persistent Probe Queue Status (Batch 3 - Module 1)
# ---------------------------------------------------------------------------


class ProbeJobItem(BaseModel):
    id: str
    batch_id: str
    question_id: str
    platform_id: str
    status: str
    attempt_count: int = 0
    max_attempts: int = 3
    leased_by: str | None = None
    lease_expires_at: str | None = None
    heartbeat_at: str | None = None
    observation_id: str | None = None
    duplicate_call_risk: bool = False
    reclaimed_count: int = 0
    last_error: str = ""
    created_at: str
    finished_at: str | None = None


class QueueStatusResponse(BaseModel):
    project_id: str
    db_dialect: str
    skip_locked_enabled: bool
    per_platform_inflight_limit: int
    queued_count: int = 0
    leased_count: int = 0
    completed_count: int = 0
    failed_count: int = 0
    cancelled_count: int = 0
    expired_lease_count: int = 0
    reclaimed_total: int = 0
    duplicate_call_risk_count: int = 0
    inflight_by_platform: dict[str, int] = Field(default_factory=dict)
    recent_jobs: list[ProbeJobItem] = Field(default_factory=list)
    honest_boundary_note: str = ""


# ---------------------------------------------------------------------------
# Cited External Content & Approved-Fact Gap Analysis (Batch 3 - Module 2)
# ---------------------------------------------------------------------------


class CitationGapCandidateItem(BaseModel):
    target_url: str
    domain: str
    channel_label: str
    cited_count: int = 0
    provider_native_count: int = 0
    inline_text_count: int = 0
    cited_platforms: list[str] = Field(default_factory=list)
    question_ids: list[str] = Field(default_factory=list)
    sample_questions: list[str] = Field(default_factory=list)
    latest_analysis_id: str | None = None
    latest_recommended_action: str | None = None


class CitationGapAnalyzeRequest(BaseModel):
    target_url: str = Field(min_length=8, max_length=500)
    question_id: str | None = Field(default=None, max_length=36)


class CitationGapItem(BaseModel):
    id: str
    project_id: str
    question_id: str | None = None
    target_url: str
    domain: str = ""
    channel_label: str = "其他外部网站"
    cited_count: int = 0
    cited_platforms: list[str] = Field(default_factory=list)
    fetch_status: str
    http_status: int | None = None
    fetch_detail: str = ""
    page_title: str = ""
    headings: list[str] = Field(default_factory=list)
    text_excerpt: str = ""
    structure_signals: list[str] = Field(default_factory=list)
    detected_evidence_types: list[dict] = Field(default_factory=list)
    supported_by_approved_facts: list[dict] = Field(default_factory=list)
    missing_in_approved_facts: list[dict] = Field(default_factory=list)
    recommended_action: str
    action_items: list[str] = Field(default_factory=list)
    research_disclaimer: str = ""
    created_at: str


# ---------------------------------------------------------------------------
# Website Crawler Log Ingestion & Sitemap Coverage (Batch 3 - Module 3)
# ---------------------------------------------------------------------------


class CrawlerRuleItem(BaseModel):
    bot_id: str
    bot_name: str
    vendor: str
    category: str
    ua_token: str
    doc_source: str
    verified_at: str


class CrawlerLogImportRequest(BaseModel):
    raw_text: str = Field(min_length=1)
    source_format: Literal["auto", "nginx_combined", "jsonl", "csv"] = "auto"
    filename: str = Field(default="", max_length=200)


class CrawlerLogImportResponse(BaseModel):
    batch_id: str
    source_format: str
    rule_catalog_version: str
    window_start: str | None = None
    window_end: str | None = None
    total_lines: int = 0
    matched_bot_events: int = 0
    ignored_lines: int = 0
    bots_detected: dict[str, int] = Field(default_factory=dict)
    evidence_boundary_note: str = ""


class CrawlerBotStatItem(BaseModel):
    bot_id: str
    bot_name: str
    bot_vendor: str
    bot_category: str
    total_requests: int = 0
    ok_2xx_requests: int = 0
    error_requests: int = 0
    distinct_path_count: int = 0
    latest_event_time: str


class CrawlerPathStatItem(BaseModel):
    path: str
    total_requests: int = 0
    ok_2xx_requests: int = 0
    error_requests: int = 0
    bots: list[str] = Field(default_factory=list)
    latest_event_time: str


class CrawlerLogSummaryResponse(BaseModel):
    project_id: str
    rule_catalog_version: str
    batch_count: int = 0
    window_start: str | None = None
    window_end: str | None = None
    total_bot_events: int = 0
    distinct_paths_crawled: int = 0
    status_breakdown: dict[str, int] = Field(default_factory=dict)
    bot_breakdown: list[CrawlerBotStatItem] = Field(default_factory=list)
    top_paths: list[CrawlerPathStatItem] = Field(default_factory=list)
    evidence_boundary_note: str = ""


class SitemapCoverageRequest(BaseModel):
    sitemap_url: str | None = Field(default=None, max_length=500)
    urls: list[str] = Field(default_factory=list, max_length=2000)


class SitemapCoveragePageItem(BaseModel):
    url: str
    path: str
    status: str  # observed_ok | observed_error | observed_other | not_observed
    total_requests: int = 0
    ok_2xx_requests: int = 0
    error_requests: int = 0
    bots: list[str] = Field(default_factory=list)
    latest_crawl_at: str | None = None


class SitemapCoverageResponse(BaseModel):
    project_id: str
    has_crawler_logs: bool = False
    window_start: str | None = None
    window_end: str | None = None
    total_pages: int = 0
    observed_crawl_pages: int = 0
    ok_2xx_pages: int = 0
    error_only_pages: int = 0
    unobserved_pages: int = 0
    observed_coverage_rate: float | None = None
    pages: list[SitemapCoveragePageItem] = Field(default_factory=list)
    evidence_boundary_note: str = ""
