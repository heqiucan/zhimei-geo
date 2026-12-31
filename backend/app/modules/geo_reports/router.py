"""GEO visibility & citation map reporting HTTP routes (A-line owned)."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.security import CurrentUser, get_current_user
from backend.app.modules.geo_reports import service
from backend.app.modules.geo_reports.schemas import MarkdownReportResponse, ReportSummaryResponse

router = APIRouter(prefix="/api/v1/geo/projects/{project_id}/reports", tags=["geo-reports"])


@router.get("/summary", response_model=ReportSummaryResponse)
def report_summary(
    project_id: str,
    capture_mode: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReportSummaryResponse:
    return service.build_report_summary(
        db, current, project_id, capture_mode=capture_mode, date_from=date_from, date_to=date_to
    )


@router.get("/export/markdown", response_model=MarkdownReportResponse)
def export_markdown(
    project_id: str,
    capture_mode: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MarkdownReportResponse:
    return service.export_markdown_report(
        db, current, project_id, capture_mode=capture_mode, date_from=date_from, date_to=date_to
    )


@router.get("/diagnosis")
def diagnosis(
    project_id: str,
    batch_id: str | None = Query(default=None, max_length=36),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return service.build_diagnosis(db, current, project_id, batch_id=batch_id)
