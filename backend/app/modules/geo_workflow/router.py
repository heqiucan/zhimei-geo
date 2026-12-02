"""Multi-agent optimization workflow & content review routes (B-line owned; Sprint 0 stub)."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.models import GeoDraft, GeoProject, GeoTask
from backend.app.core.security import CurrentUser, get_current_user
from backend.app.infra.model_gateway.gateway import describe_routes

router = APIRouter(prefix="/api/v1/geo/projects/{project_id}/workflow", tags=["geo-workflow"])


@router.get("/status")
def workflow_status(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")

    task_count = db.scalar(
        select(func.count(GeoTask.id)).where(GeoTask.org_id == current.org_id, GeoTask.project_id == project.id)
    ) or 0
    draft_count = db.scalar(
        select(func.count(GeoDraft.id)).where(GeoDraft.org_id == current.org_id, GeoDraft.project_id == project.id)
    ) or 0
    return {
        "implementation_status": "foundation_ready",
        "project_id": project.id,
        "task_count": task_count,
        "draft_count": draft_count,
        "model_routes": describe_routes(),
    }
