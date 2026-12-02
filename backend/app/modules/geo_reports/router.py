"""GEO visibility & citation map reporting routes (A-line owned; Sprint 0 stub)."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.models import GeoProject
from backend.app.core.security import CurrentUser, get_current_user

router = APIRouter(prefix="/api/v1/geo/projects/{project_id}/reports", tags=["geo-reports"])


@router.get("/summary")
def report_summary(
    project_id: str,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")

    return {
        "implementation_status": "foundation_ready",
        "project_id": project.id,
        "mention_rate": None,
        "citation_rate": None,
        "p0_misstatement_count": 0,
        "note": "尚无真实监测批次；缺失样本不补填 0%，未接入自动成交归因。",
    }
