"""Multi-agent 5-step optimization workflow & compliant content review routes (B-line)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.security import CurrentUser, get_current_user, require_roles
from backend.app.modules.geo_workflow import agents, gateway_view, service
from backend.app.modules.geo_workflow.schemas import (
    ComplianceTryRequest,
    DraftItem,
    DraftRevisionCreateRequest,
    PublicationCreateRequest,
    TaskCreateRequest,
    TaskItem,
    TaskRunRequest,
)

router = APIRouter(prefix="/api/v1/geo/projects/{project_id}/workflow", tags=["geo-workflow"])


@router.get("/status")
def workflow_status(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return service.workflow_status_summary(db, current, project_id)


@router.get("/tasks", response_model=list[TaskItem])
def list_tasks(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TaskItem]:
    return service.list_tasks(db, current, project_id)


@router.post("/tasks", response_model=TaskItem, status_code=status.HTTP_201_CREATED)
def create_task(
    project_id: str,
    payload: TaskCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> TaskItem:
    return service.create_task(db, current, project_id, payload)


@router.post("/tasks/{task_id}/run")
def run_task(
    project_id: str,
    task_id: str,
    payload: TaskRunRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    return service.run_task_pipeline(db, current, project_id, task_id, payload)


@router.get("/drafts", response_model=list[DraftItem])
def list_drafts(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DraftItem]:
    return service.list_drafts(db, current, project_id)


@router.post(
    "/drafts/{draft_id}/revisions",
    response_model=DraftItem,
    status_code=status.HTTP_201_CREATED,
)
def create_revision(
    project_id: str,
    draft_id: str,
    payload: DraftRevisionCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> DraftItem:
    return service.create_draft_revision(db, current, project_id, draft_id, payload)


@router.post("/drafts/{draft_id}/approve", response_model=DraftItem)
def approve_draft(
    project_id: str,
    draft_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> DraftItem:
    return service.approve_draft(db, current, project_id, draft_id)


@router.post(
    "/drafts/{draft_id}/publications",
    response_model=DraftItem,
    status_code=status.HTTP_201_CREATED,
)
def record_publication(
    project_id: str,
    draft_id: str,
    payload: PublicationCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> DraftItem:
    return service.record_publication(db, current, project_id, draft_id, payload)


@router.get("/agents")
def agents_overview(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return agents.agents_overview(db, current, project_id)


@router.get("/agents/grounding/preview")
def grounding_preview(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return agents.preview_grounding_facts(db, current, project_id)


@router.post("/agents/compliance/scan")
def compliance_try_scan(
    project_id: str,
    payload: ComplianceTryRequest,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return agents.try_compliance_scan(db, current, project_id, payload.text)


@router.get("/gateway")
def gateway_overview(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return gateway_view.gateway_overview(db, current, project_id)

