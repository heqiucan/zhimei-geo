"""Multi-agent 5-step optimization workflow & compliant content review routes (B-line)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.security import CurrentUser, get_current_user, require_roles
from backend.app.modules.geo_workflow import agents, gateway_view, service
from backend.app.modules.geo_workflow.schemas import (
    CommentCreateRequest,
    ComplianceTryRequest,
    DraftCreateRequest,
    DraftItem,
    DraftRevisionCreateRequest,
    PublicationCreateRequest,
    PublishPlanCreateRequest,
    RejectRequest,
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
    response: Response,
    status_filter: str | None = Query(default=None, alias="status", pattern="^(draft|in_review|approved|published|rejected)$"),
    channel: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=100),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DraftItem]:
    items, total = service.list_drafts(
        db, current, project_id, status_filter=status_filter, channel=channel, q=q, limit=limit, offset=offset
    )
    response.headers["X-Total-Count"] = str(total)
    return items


@router.post("/drafts", response_model=DraftItem, status_code=status.HTTP_201_CREATED)
def create_draft(
    project_id: str,
    payload: DraftCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> DraftItem:
    return service.create_draft(db, current, project_id, payload)


@router.post("/drafts/{draft_id}/submit", response_model=DraftItem)
def submit_draft(
    project_id: str,
    draft_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> DraftItem:
    return service.submit_draft(db, current, project_id, draft_id)


@router.post("/drafts/{draft_id}/reject", response_model=DraftItem)
def reject_draft(
    project_id: str,
    draft_id: str,
    payload: RejectRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> DraftItem:
    return service.reject_draft(db, current, project_id, draft_id, payload)


@router.post("/drafts/{draft_id}/comments", response_model=DraftItem, status_code=status.HTTP_201_CREATED)
def add_comment(
    project_id: str,
    draft_id: str,
    payload: CommentCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> DraftItem:
    return service.add_review_comment(db, current, project_id, draft_id, payload)


@router.post("/drafts/{draft_id}/publish-plans", response_model=DraftItem, status_code=status.HTTP_201_CREATED)
def create_publish_plan(
    project_id: str,
    draft_id: str,
    payload: PublishPlanCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> DraftItem:
    return service.create_publish_plan(db, current, project_id, draft_id, payload)


@router.delete("/drafts/{draft_id}/publish-plans/{plan_id}", response_model=DraftItem)
def cancel_publish_plan(
    project_id: str,
    draft_id: str,
    plan_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "operator")),
    db: Session = Depends(get_db),
) -> DraftItem:
    return service.cancel_publish_plan(db, current, project_id, draft_id, plan_id)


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
    question_id: str | None = Query(default=None, max_length=64),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return agents.preview_grounding_facts(db, current, project_id, question_id)


@router.get("/tasks/{task_id}/grounding")
def task_grounding(
    project_id: str,
    task_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return agents.task_grounding(db, current, project_id, task_id)


@router.post("/agents/compliance/scan")
def compliance_try_scan(
    project_id: str,
    payload: ComplianceTryRequest,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return agents.try_compliance_scan(db, current, project_id, payload.text)


@router.get("/agents/diagnosis/preview")
def diagnosis_preview(
    project_id: str,
    question_id: str | None = Query(default=None, max_length=36),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return agents.preview_diagnosis(db, current, project_id, question_id)


@router.get("/agents/tasks/{task_id}/trace")
def task_trace(
    project_id: str,
    task_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return agents.task_trace(db, current, project_id, task_id)


@router.get("/gateway")
def gateway_overview(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return gateway_view.gateway_overview(db, current, project_id)

