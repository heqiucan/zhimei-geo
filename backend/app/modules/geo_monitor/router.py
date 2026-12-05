"""Dual-track monitoring HTTP routes (A-line owned)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.security import CurrentUser, get_current_user, require_roles
from backend.app.modules.geo_monitor import service
from backend.app.modules.geo_monitor.schemas import (
    BatchItem,
    BatchRetryResponse,
    FanoutPreviewRequest,
    ManualObservationCreateRequest,
    ObservationItem,
    OnlineBatchCreateRequest,
    QuestionBatchCreateRequest,
    QuestionImportFileResponse,
    QuestionItem,
    ScheduleCreateRequest,
    ScheduleItem,
    ScheduleRunResponse,
    ScheduleUpdateRequest,
)

router = APIRouter(prefix="/api/v1/geo/projects/{project_id}/monitor", tags=["geo-monitor"])


@router.get("/summary")
def monitor_summary(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return service.get_monitor_summary(db, current, project_id)


@router.get("/questions", response_model=list[QuestionItem])
def list_questions(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[QuestionItem]:
    return service.list_questions(db, current, project_id)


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


@router.get("/schedules", response_model=list[ScheduleItem])
def list_schedules(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ScheduleItem]:
    return service.list_schedules(db, current, project_id)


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
