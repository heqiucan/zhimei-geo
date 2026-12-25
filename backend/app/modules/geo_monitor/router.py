"""Dual-track monitoring HTTP routes (A-line owned)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.ttl_cache import TTLCache
from backend.app.core.security import CurrentUser, get_current_user, require_roles
from backend.app.modules.geo_monitor import (
    citation_gap_service,
    crawler_log_service,
    evidence_service,
    job_queue,
    overview_service,
    publish_loop_service,
    question_service,
    reanalyze_service,
    schedule_dashboard,
    service,
)
from backend.app.modules.geo_monitor.schemas import (
    AnalysisRunSummary,
    BatchItem,
    BatchRetryResponse,
    CitationGapAnalyzeRequest,
    CitationGapCandidateItem,
    CitationGapItem,
    CrawlerLogImportRequest,
    CrawlerLogImportResponse,
    CrawlerLogSummaryResponse,
    CrawlerRuleItem,
    DisambiguationRulesPayload,
    DisambiguationRulesResponse,
    EstimateCostRequest,
    EstimateCostResponse,
    EvidenceMatrixResponse,
    FanoutPreviewRequest,
    IntakeCommitRequest,
    IntakeCommitResponse,
    IntakePreviewResponse,
    ManualObservationCreateRequest,
    MonitorOverviewResponse,
    ObservationAnalysisItem,
    ObservationAnalysisReviewRequest,
    ObservationItem,
    ObservationsPagedResponse,
    OnlineBatchCreateRequest,
    PublishCampaignComparisonResponse,
    PublishCampaignCreateRequest,
    PublishCampaignItem,
    PublishCampaignReprobeResponse,
    PublicationRefItem,
    QuestionBatchActionRequest,
    QuestionBatchActionResponse,
    QuestionBatchCreateRequest,
    QuestionClusterDetailResponse,
    QuestionFacetsResponse,
    QuestionForkRequest,
    QuestionHistoryResponse,
    QuestionImportFileResponse,
    QuestionItem,
    QuestionPagedResponse,
    QuestionRowItem,
    QuestionUpdateRequest,
    QueueStatusResponse,
    ReanalyzeRequest,
    ReanalyzeResponse,
    ScheduleCreateRequest,
    ScheduleDashboardResponse,
    ScheduleItem,
    ScheduleRunResponse,
    ScheduleUpdateRequest,
    SiteAuditItem,
    SitemapCoverageRequest,
    SitemapCoverageResponse,
)

router = APIRouter(prefix="/api/v1/geo/projects/{project_id}/monitor", tags=["geo-monitor"])


@router.get("/summary")
def monitor_summary(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return service.get_monitor_summary(db, current, project_id)


# The dashboard recomputes everything from raw observations (O(rows)); identical requests share one result.
_OVERVIEW_CACHE = TTLCache(ttl_seconds=15.0, max_entries=128)


@router.get("/overview", response_model=MonitorOverviewResponse)
def monitor_overview(
    project_id: str,
    days: int = Query(default=30),
    service_line: str | None = Query(default=None),
    intent: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    pool: str | None = Query(default=None),
    analysis_version: str | None = Query(default=None),
    reanalyze_run_id: str | None = Query(default=None),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MonitorOverviewResponse:
    if days not in (7, 30, 90):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="时间窗口 days 仅支持 7、30 或 90。",
        )
    # Access check first: a cached answer must never be served to someone without access.
    project = overview_service._get_project(db, current, project_id)
    key = (
        current.org_id, project.id, days, service_line, intent, platform, pool, analysis_version, reanalyze_run_id,
        overview_service.data_fingerprint(db, current.org_id, project.id),
    )
    return _OVERVIEW_CACHE.get_or_compute(
        key,
        lambda: overview_service.build_monitor_overview(
            db,
            current,
            project_id,
            days=days,
            service_line=service_line,
            intent=intent,
            platform=platform,
            pool=pool,
            analysis_version=analysis_version,
            reanalyze_run_id=reanalyze_run_id,
        ),
    )


# ---------------------------------------------------------------------------
# Question Bank Governance, Facets, Pagination, Unified Intake & Clustering
# ---------------------------------------------------------------------------


@router.get("/questions", response_model=list[QuestionItem])
def list_questions(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[QuestionItem]:
    return service.list_questions(db, current, project_id)


@router.get("/questions/facets", response_model=QuestionFacetsResponse)
def get_question_facets(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionFacetsResponse:
    return question_service.get_question_facets(db, current, project_id)


@router.get("/questions/paged", response_model=QuestionPagedResponse)
def list_questions_paged(
    project_id: str,
    pool: str | None = Query(default=None),
    service_line: str | None = Query(default=None),
    intent: str | None = Query(default=None),
    query_type: str | None = Query(default=None),
    source_batch: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    health_filter: str | None = Query(default=None),
    obs_status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    only_canonical: bool = Query(default=True),
    recent_days: int | None = Query(default=None, ge=1, le=365),
    sort: str = Query(default="smart"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionPagedResponse:
    return question_service.list_questions_paged(
        db,
        current,
        project_id,
        pool=pool,
        service_line=service_line,
        intent=intent,
        query_type=query_type,
        source_batch=source_batch,
        priority=priority,
        health_filter=health_filter,
        obs_status=obs_status,
        q=q,
        only_canonical=only_canonical,
        recent_days=recent_days,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.post("/questions", response_model=list[QuestionItem], status_code=status.HTTP_201_CREATED)
def create_questions(
    project_id: str,
    payload: QuestionBatchCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> list[QuestionItem]:
    return service.create_questions(db, current, project_id, payload)


@router.post(
    "/questions/import-file",
    response_model=QuestionImportFileResponse,
    status_code=status.HTTP_200_OK,
)
async def import_questions_file(
    project_id: str,
    file: UploadFile | None = File(default=None),
    raw_text: str | None = Form(default=None),
    rewrite_to_geo: bool = Form(default=False),
    dry_run: bool = Form(default=False),
    service_lines: str = Form(default=""),
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> QuestionImportFileResponse:
    raw_bytes = await file.read() if file is not None else None
    filename = file.filename if file is not None else None
    picked_lines = [s.strip() for s in service_lines.split(",") if s.strip()] if service_lines else None
    return service.import_questions_file(
        db,
        current,
        project_id,
        filename=filename,
        raw_bytes=raw_bytes,
        raw_text=raw_text,
        rewrite_to_geo=rewrite_to_geo,
        dry_run=dry_run,
        service_lines=picked_lines,
    )


@router.post("/questions/intake-preview", response_model=IntakePreviewResponse)
async def preview_questions_intake(
    project_id: str,
    file: UploadFile | None = File(default=None),
    raw_text: str | None = Form(default=None),
    source_type: str = Form(default="manual"),
    rewrite_to_geo: bool = Form(default=False),
    service_line: str | None = Form(default=None),
    intent: str | None = Form(default=None),
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> IntakePreviewResponse:
    raw_bytes = await file.read() if file is not None else None
    filename = file.filename if file is not None else None
    return question_service.preview_intake(
        db,
        current,
        project_id,
        source_type=source_type,
        filename=filename,
        raw_bytes=raw_bytes,
        raw_text=raw_text,
        rewrite_to_geo=rewrite_to_geo,
        explicit_service_line=service_line,
        explicit_intent=intent,
    )


@router.post(
    "/questions/intake-commit",
    response_model=IntakeCommitResponse,
    status_code=status.HTTP_201_CREATED,
)
def commit_questions_intake(
    project_id: str,
    payload: IntakeCommitRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> IntakeCommitResponse:
    return question_service.commit_intake(db, current, project_id, payload)


@router.post("/questions/batch-action", response_model=QuestionBatchActionResponse)
def batch_action_questions(
    project_id: str,
    payload: QuestionBatchActionRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> QuestionBatchActionResponse:
    return question_service.batch_action_questions(db, current, project_id, payload)


@router.get("/questions/{question_id}", response_model=QuestionClusterDetailResponse)
def get_question_detail(
    project_id: str,
    question_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionClusterDetailResponse:
    return question_service.get_question_detail(db, current, project_id, question_id)


@router.patch("/questions/{question_id}", response_model=QuestionRowItem)
def update_question(
    project_id: str,
    question_id: str,
    payload: QuestionUpdateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> QuestionRowItem:
    return question_service.update_question(db, current, project_id, question_id, payload)


@router.post("/questions/{question_id}/fork", response_model=QuestionRowItem, status_code=status.HTTP_201_CREATED)
def fork_question(
    project_id: str,
    question_id: str,
    payload: QuestionForkRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> QuestionRowItem:
    return question_service.fork_question(db, current, project_id, question_id, payload)


@router.post("/questions/{question_id}/detach-variant", response_model=QuestionRowItem)
def detach_variant(
    project_id: str,
    question_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> QuestionRowItem:
    return question_service.detach_cluster_variant(db, current, project_id, question_id)


@router.get("/questions/{question_id}/observations", response_model=list[ObservationItem])
def list_question_observations(
    project_id: str,
    question_id: str,
    limit: int = Query(default=80, ge=1, le=200),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ObservationItem]:
    return evidence_service.list_question_observations(db, current, project_id, question_id, limit=limit)


@router.get("/questions/{question_id}/history", response_model=QuestionHistoryResponse)
def get_question_history(
    project_id: str,
    question_id: str,
    limit_batches: int = Query(default=30, ge=1, le=100),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionHistoryResponse:
    return evidence_service.get_question_history(
        db, current, project_id, question_id, limit_batches=limit_batches
    )


@router.delete("/questions/{question_id}")
def delete_question(
    project_id: str,
    question_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    return service.deactivate_question(db, current, project_id, question_id)


@router.post("/fanout-preview")
def fanout_preview(
    project_id: str,
    payload: FanoutPreviewRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> list[dict]:
    return service.preview_fanout(db, current, project_id, payload)


@router.post("/estimate-cost", response_model=EstimateCostResponse)
def estimate_probe_cost(
    project_id: str,
    payload: EstimateCostRequest,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EstimateCostResponse:
    return question_service.estimate_probe_cost(db, current, project_id, payload)


# ---------------------------------------------------------------------------
# Batches & Async Probing
# ---------------------------------------------------------------------------


@router.get("/batches", response_model=list[BatchItem])
def list_batches(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BatchItem]:
    return service.list_batches(db, current, project_id)


@router.post("/batches/online", status_code=status.HTTP_201_CREATED)
def run_online_batch(
    project_id: str,
    payload: OnlineBatchCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    return service.run_online_batch(db, current, project_id, payload)


@router.post("/batches/online/async", response_model=BatchItem, status_code=status.HTTP_202_ACCEPTED)
async def run_online_batch_async(
    project_id: str,
    payload: OnlineBatchCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> BatchItem:
    return service.enqueue_online_batch_async(db, current, project_id, payload)


@router.get("/batches/{batch_id}", response_model=BatchItem)
def get_batch_detail(
    project_id: str,
    batch_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BatchItem:
    return service.get_batch(db, current, project_id, batch_id)


@router.post("/batches/{batch_id}/cancel", response_model=BatchItem)
def cancel_batch(
    project_id: str,
    batch_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> BatchItem:
    return service.cancel_batch(db, current, project_id, batch_id)


@router.post(
    "/batches/{batch_id}/retry-failed",
    response_model=BatchRetryResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_failed_batch(
    project_id: str,
    batch_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> BatchRetryResponse:
    return service.enqueue_batch_retry_failed(db, current, project_id, batch_id)


# ---------------------------------------------------------------------------
# Scheduled Monitoring Plans
# ---------------------------------------------------------------------------


@router.get("/schedules", response_model=list[ScheduleItem])
def list_schedules(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ScheduleItem]:
    return service.list_schedules(db, current, project_id)


@router.get("/schedules/dashboard", response_model=ScheduleDashboardResponse)
def get_schedule_dashboard(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScheduleDashboardResponse:
    return schedule_dashboard.get_schedule_dashboard(db, current, project_id)


@router.post("/schedules", response_model=ScheduleItem, status_code=status.HTTP_201_CREATED)
def create_schedule(
    project_id: str,
    payload: ScheduleCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> ScheduleItem:
    return service.create_schedule(db, current, project_id, payload)


@router.patch("/schedules/{schedule_id}", response_model=ScheduleItem)
def update_schedule(
    project_id: str,
    schedule_id: str,
    payload: ScheduleUpdateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> ScheduleItem:
    return service.update_schedule(db, current, project_id, schedule_id, payload)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(
    project_id: str,
    schedule_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    return service.archive_schedule(db, current, project_id, schedule_id)


@router.post(
    "/schedules/{schedule_id}/run-now",
    response_model=ScheduleRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def run_schedule_now(
    project_id: str,
    schedule_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> ScheduleRunResponse:
    return service.run_schedule_now(db, current, project_id, schedule_id)


@router.get("/schedules/{schedule_id}/batches", response_model=list[BatchItem])
def list_schedule_batches(
    project_id: str,
    schedule_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BatchItem]:
    return service.list_schedule_batches(db, current, project_id, schedule_id, limit=limit)


# ---------------------------------------------------------------------------
# Observations, Paged Evidence & Multi-Platform Comparison Matrix
# ---------------------------------------------------------------------------


@router.get("/observations", response_model=list[ObservationItem])
def list_observations(
    project_id: str,
    batch_id: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    capture_mode: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    mentioned: bool | None = Query(default=None),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ObservationItem]:
    return service.list_observations(
        db,
        current,
        project_id,
        batch_id=batch_id,
        platform=platform,
        capture_mode=capture_mode,
        risk_level=risk_level,
        status_filter=status_filter,
        mentioned=mentioned,
    )


@router.get("/observations/paged", response_model=ObservationsPagedResponse)
def list_observations_paged(
    project_id: str,
    batch_id: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    capture_mode: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    mentioned: bool | None = Query(default=None),
    question_id: str | None = Query(default=None),
    service_line: str | None = Query(default=None),
    intent: str | None = Query(default=None),
    q: str | None = Query(default=None),
    exclude_failed: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObservationsPagedResponse:
    return evidence_service.list_observations_paged(
        db,
        current,
        project_id,
        batch_id=batch_id,
        platform=platform,
        capture_mode=capture_mode,
        risk_level=risk_level,
        status_filter=status_filter,
        mentioned=mentioned,
        question_id=question_id,
        service_line=service_line,
        intent=intent,
        q=q,
        exclude_failed=exclude_failed,
        page=page,
        page_size=page_size,
    )


@router.get("/observations/matrix", response_model=EvidenceMatrixResponse)
def list_evidence_matrix(
    project_id: str,
    batch_id: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    capture_mode: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    question_id: str | None = Query(default=None),
    service_line: str | None = Query(default=None),
    intent: str | None = Query(default=None),
    q: str | None = Query(default=None),
    include_only_failed_questions: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EvidenceMatrixResponse:
    return evidence_service.list_evidence_matrix(
        db,
        current,
        project_id,
        batch_id=batch_id,
        platform=platform,
        capture_mode=capture_mode,
        risk_level=risk_level,
        status_filter=status_filter,
        question_id=question_id,
        service_line=service_line,
        intent=intent,
        q=q,
        include_only_failed_questions=include_only_failed_questions,
        page=page,
        page_size=page_size,
    )


@router.post("/observations/manual", response_model=ObservationItem, status_code=status.HTTP_201_CREATED)
def import_manual(
    project_id: str,
    payload: ManualObservationCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> ObservationItem:
    return service.import_manual_observation(db, current, project_id, payload)


@router.post("/observations/{observation_id}/retry", response_model=ObservationItem)
def retry_observation(
    project_id: str,
    observation_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> ObservationItem:
    return service.retry_failed_observation(db, current, project_id, observation_id)


# ---------------------------------------------------------------------------
# Brand Disambiguation Rules, Immutable Offline Reanalysis & Human Review
# ---------------------------------------------------------------------------


@router.get("/disambiguation-rules", response_model=DisambiguationRulesResponse)
def get_disambiguation_rules(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DisambiguationRulesResponse:
    return reanalyze_service.get_disambiguation_rules(db, current, project_id)


@router.put("/disambiguation-rules", response_model=DisambiguationRulesResponse)
def update_disambiguation_rules(
    project_id: str,
    payload: DisambiguationRulesPayload,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> DisambiguationRulesResponse:
    return reanalyze_service.update_disambiguation_rules(db, current, project_id, payload)


@router.post("/reanalyze", response_model=ReanalyzeResponse, status_code=status.HTTP_201_CREATED)
def reanalyze_observations(
    project_id: str,
    payload: ReanalyzeRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> ReanalyzeResponse:
    return reanalyze_service.reanalyze_project_observations(db, current, project_id, payload)


@router.get("/analyses/runs", response_model=list[AnalysisRunSummary])
def list_analysis_runs(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AnalysisRunSummary]:
    return reanalyze_service.list_analysis_runs(db, current, project_id)


@router.get("/analyses", response_model=list[ObservationAnalysisItem])
def list_observation_analyses(
    project_id: str,
    run_id: str | None = Query(default=None),
    mention_status: str | None = Query(default=None),
    pending_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ObservationAnalysisItem]:
    return reanalyze_service.list_observation_analyses(
        db,
        current,
        project_id,
        run_id=run_id,
        mention_status=mention_status,
        pending_only=pending_only,
        limit=limit,
    )


@router.patch("/analyses/{analysis_id}/review", response_model=ObservationAnalysisItem)
def review_observation_analysis(
    project_id: str,
    analysis_id: str,
    payload: ObservationAnalysisReviewRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> ObservationAnalysisItem:
    return reanalyze_service.review_observation_analysis(db, current, project_id, analysis_id, payload)


# ---------------------------------------------------------------------------
# Publish Verification, Lightweight Site Audit & Post-Publish Reprobe (Batch 2)
# ---------------------------------------------------------------------------


@router.get("/publish-loops/publications", response_model=list[PublicationRefItem])
def list_publish_loop_publications(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PublicationRefItem]:
    return publish_loop_service.list_project_publications_ref(db, current, project_id)


@router.get("/publish-loops", response_model=list[PublishCampaignItem])
def list_publish_loops(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PublishCampaignItem]:
    return publish_loop_service.list_publish_campaigns(db, current, project_id)


@router.post("/publish-loops", response_model=PublishCampaignItem, status_code=status.HTTP_201_CREATED)
def create_publish_loop(
    project_id: str,
    payload: PublishCampaignCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> PublishCampaignItem:
    return publish_loop_service.create_publish_campaign(db, current, project_id, payload)


@router.post("/publish-loops/{loop_id}/audit", response_model=SiteAuditItem, status_code=status.HTTP_201_CREATED)
def audit_publish_loop(
    project_id: str,
    loop_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> SiteAuditItem:
    return publish_loop_service.trigger_publish_site_audit(db, current, project_id, loop_id)


@router.post("/publish-loops/{loop_id}/reprobe", response_model=PublishCampaignReprobeResponse, status_code=status.HTTP_201_CREATED)
def reprobe_publish_loop(
    project_id: str,
    loop_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> PublishCampaignReprobeResponse:
    return publish_loop_service.trigger_publish_reprobe(db, current, project_id, loop_id)


@router.get("/publish-loops/{loop_id}/comparison", response_model=PublishCampaignComparisonResponse)
def get_publish_loop_comparison(
    project_id: str,
    loop_id: str,
    reprobe_batch_id: str | None = Query(default=None),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PublishCampaignComparisonResponse:
    return publish_loop_service.get_publish_comparison(
        db, current, project_id, loop_id, reprobe_batch_id=reprobe_batch_id
    )


# ---------------------------------------------------------------------------
# PostgreSQL Persistent Probe Queue Observability (Batch 3 - Module 1)
# ---------------------------------------------------------------------------


@router.get("/queue/status", response_model=QueueStatusResponse)
def get_probe_queue_status(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QueueStatusResponse:
    return job_queue.get_project_queue_status(db, current, project_id, limit=limit)


# ---------------------------------------------------------------------------
# Cited External Content & Evidence Gap Analysis (Batch 3 - Module 2)
# ---------------------------------------------------------------------------


@router.get("/citation-gaps/candidates", response_model=list[CitationGapCandidateItem])
def list_citation_gap_candidates(
    project_id: str,
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=30, ge=1, le=100),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CitationGapCandidateItem]:
    return citation_gap_service.list_cited_external_candidates(
        db, current, project_id, days=days, limit=limit
    )


@router.post("/citation-gaps/analyze", response_model=CitationGapItem, status_code=status.HTTP_201_CREATED)
def analyze_citation_gap(
    project_id: str,
    payload: CitationGapAnalyzeRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> CitationGapItem:
    return citation_gap_service.analyze_cited_url_gap(db, current, project_id, payload)


@router.get("/citation-gaps", response_model=list[CitationGapItem])
def list_citation_gaps(
    project_id: str,
    question_id: str | None = Query(default=None),
    recommended_action: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CitationGapItem]:
    return citation_gap_service.list_citation_gap_analyses(
        db,
        current,
        project_id,
        question_id=question_id,
        recommended_action=recommended_action,
        limit=limit,
    )


# ---------------------------------------------------------------------------
# Website Crawler Log Ingestion & Sitemap Coverage (Batch 3 - Module 3)
# ---------------------------------------------------------------------------


@router.get("/crawler-logs/rules", response_model=list[CrawlerRuleItem])
def list_crawler_rules(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
) -> list[CrawlerRuleItem]:
    if not current.can_access_project(project_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return crawler_log_service.list_crawler_rules()


@router.post("/crawler-logs/import", response_model=CrawlerLogImportResponse, status_code=status.HTTP_201_CREATED)
def import_crawler_logs(
    project_id: str,
    payload: CrawlerLogImportRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> CrawlerLogImportResponse:
    return crawler_log_service.import_crawler_logs(
        db,
        current,
        project_id,
        raw_text=payload.raw_text,
        source_format=payload.source_format,
        filename=payload.filename,
    )


@router.post("/crawler-logs/import-file", response_model=CrawlerLogImportResponse, status_code=status.HTTP_201_CREATED)
async def import_crawler_logs_file(
    project_id: str,
    file: UploadFile = File(...),
    source_format: str = Form(default="auto"),
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> CrawlerLogImportResponse:
    raw_bytes = await file.read(crawler_log_service.MAX_LOG_BYTES + 1)
    if len(raw_bytes) > crawler_log_service.MAX_LOG_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="单次上传日志文件不能超过 5MB。",
        )
    text = raw_bytes.decode("utf-8", errors="replace")
    return crawler_log_service.import_crawler_logs(
        db,
        current,
        project_id,
        raw_text=text,
        source_format=source_format,
        filename=file.filename or "upload.log",
    )


@router.get("/crawler-logs/summary", response_model=CrawlerLogSummaryResponse)
def get_crawler_log_summary(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CrawlerLogSummaryResponse:
    return crawler_log_service.get_crawler_log_summary(db, current, project_id)


@router.post("/crawler-logs/sitemap-coverage", response_model=SitemapCoverageResponse)
def analyze_sitemap_coverage(
    project_id: str,
    payload: SitemapCoverageRequest,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SitemapCoverageResponse:
    return crawler_log_service.analyze_sitemap_coverage(db, current, project_id, payload)
