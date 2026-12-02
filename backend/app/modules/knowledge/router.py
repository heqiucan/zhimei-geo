"""Authoritative medical knowledge base routes (B-line owned; Sprint 0 foundation stub)."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.models import GeoProject, KnowledgeSource
from backend.app.core.security import CurrentUser, get_current_user

router = APIRouter(prefix="/api/v1/kb", tags=["knowledge"])


@router.get("/projects/{project_id}/sources")
def list_sources(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")

    rows = db.scalars(
        select(KnowledgeSource).where(
            KnowledgeSource.org_id == current.org_id,
            KnowledgeSource.project_id == project.id,
            KnowledgeSource.is_archived.is_(False),
        )
    ).all()
    return {
        "implementation_status": "foundation_ready",
        "project_id": project.id,
        "items": [
            {
                "id": item.id,
                "title": item.title,
                "category": item.category,
                "current_version": item.current_version,
            }
            for item in rows
        ],
    }
