"""Authoritative medical-aesthetics knowledge base HTTP routes (B-line owned)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.security import CurrentUser, get_current_user, require_roles
from backend.app.modules.knowledge import service
from backend.app.modules.knowledge.schemas import (
    KnowledgeListResponse,
    KnowledgeSourceCreateRequest,
    KnowledgeSourceItem,
    KnowledgeVersionCreateRequest,
    KnowledgeVersionItem,
    MachineReadableExportResponse,
)

router = APIRouter(prefix="/api/v1/kb", tags=["knowledge"])


@router.get("/projects/{project_id}/sources", response_model=KnowledgeListResponse)
def list_sources(
    project_id: str,
    category: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> KnowledgeListResponse:
    return service.list_project_sources(
        db,
        current,
        project_id,
        category=category,
        status_filter=status_filter,
        q=q,
    )


@router.post(
    "/projects/{project_id}/sources",
    response_model=KnowledgeSourceItem,
    status_code=status.HTTP_201_CREATED,
)
def create_source(
    project_id: str,
    payload: KnowledgeSourceCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeSourceItem:
    return service.create_source(db, current, project_id, payload)


@router.post(
    "/projects/{project_id}/sources/{source_id}/versions",
    response_model=KnowledgeSourceItem,
    status_code=status.HTTP_201_CREATED,
)
def create_source_version(
    project_id: str,
    source_id: str,
    payload: KnowledgeVersionCreateRequest,
    current: CurrentUser = Depends(require_roles("org_admin", "operator", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeSourceItem:
    return service.create_new_version(db, current, project_id, source_id, payload)


@router.get(
    "/projects/{project_id}/sources/{source_id}/versions",
    response_model=list[KnowledgeVersionItem],
)
def list_source_versions(
    project_id: str,
    source_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[KnowledgeVersionItem]:
    return service.list_source_versions(db, current, project_id, source_id)


@router.post(
    "/projects/{project_id}/sources/{source_id}/approve",
    response_model=KnowledgeSourceItem,
)
def approve_source(
    project_id: str,
    source_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeSourceItem:
    return service.approve_current_version(db, current, project_id, source_id)


@router.post(
    "/projects/{project_id}/sources/{source_id}/revoke",
    response_model=KnowledgeSourceItem,
)
def revoke_source(
    project_id: str,
    source_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> KnowledgeSourceItem:
    return service.revoke_current_version(db, current, project_id, source_id)


@router.delete("/projects/{project_id}/sources/{source_id}")
def archive_source(
    project_id: str,
    source_id: str,
    current: CurrentUser = Depends(require_roles("org_admin", "compliance_reviewer")),
    db: Session = Depends(get_db),
) -> dict:
    return service.archive_source(db, current, project_id, source_id)


@router.get(
    "/projects/{project_id}/exports/machine-readable",
    response_model=MachineReadableExportResponse,
)
def export_machine_readable(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MachineReadableExportResponse:
    return service.export_machine_readable(db, current, project_id)
