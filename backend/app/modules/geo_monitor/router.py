"""Dual-track monitoring routes (A-line owned; Sprint 0 foundation stub)."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.models import GeoMonitorBatch, GeoProject, GeoQuestion
from backend.app.core.security import CurrentUser, get_current_user

router = APIRouter(prefix="/api/v1/geo/projects/{project_id}/monitor", tags=["geo-monitor"])


@router.get("/summary")
def monitor_summary(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")

    question_count = db.scalar(
        select(func.count(GeoQuestion.id)).where(
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
            GeoQuestion.is_active.is_(True),
        )
    ) or 0
    batch_count = db.scalar(
        select(func.count(GeoMonitorBatch.id)).where(
            GeoMonitorBatch.org_id == current.org_id,
            GeoMonitorBatch.project_id == project.id,
        )
    ) or 0
    return {
        "implementation_status": "foundation_ready",
        "project_id": project.id,
        "question_count": question_count,
        "batch_count": batch_count,
        "supported_capture_modes": ["api_auto", "manual_app"],
    }
