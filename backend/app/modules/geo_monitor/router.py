"""Dual-track monitoring HTTP routes (A-line owned)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.security import CurrentUser, get_current_user, require_roles
from backend.app.modules.geo_monitor import service
from backend.app.modules.geo_monitor.schemas import (
    BatchItem,
    FanoutPreviewRequest,
    ManualObservationCreateRequest,
    ObservationItem,
    OnlineBatchCreateRequest,
    QuestionBatchCreateRequest,
    QuestionItem,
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


@router.get("/observations", response_model=list[ObservationItem])
def list_observations(
    project_id: str,
    batch_id: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    capture_mode: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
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
