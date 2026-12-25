"""GEO visibility & citation map reporting HTTP routes (A-line owned)."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from sqlalchemy import func, select

from backend.app.core.database import get_db
from backend.app.core.models import GeoDraft
from backend.app.core.ttl_cache import TTLCache
from backend.app.core.security import CurrentUser, get_current_user
from backend.app.modules.geo_monitor import overview_service
from backend.app.modules.geo_reports import service
from backend.app.modules.geo_reports.schemas import MarkdownReportResponse, ReportSummaryResponse

router = APIRouter(prefix="/api/v1/geo/projects/{project_id}/reports", tags=["geo-reports"])

# The summary scans every observation in range; identical requests share one result (see ttl_cache).
_SUMMARY_CACHE = TTLCache(ttl_seconds=10.0, max_entries=128)


@router.get("/summary", response_model=ReportSummaryResponse)
def report_summary(
    project_id: str,
    capture_mode: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReportSummaryResponse:
    project = overview_service._get_project(db, current, project_id)  # access check before any cache lookup
    drafts = tuple(
        db.execute(
            select(func.count(GeoDraft.id), func.max(GeoDraft.updated_at)).where(
                GeoDraft.org_id == current.org_id, GeoDraft.project_id == project.id
            )
        ).one()
    )
    key = (
        current.org_id, project.id, capture_mode, date_from, date_to,
        overview_service.data_fingerprint(db, current.org_id, project.id), drafts,
    )
    return _SUMMARY_CACHE.get_or_compute(
        key,
        lambda: service.build_report_summary(
            db, current, project_id, capture_mode=capture_mode, date_from=date_from, date_to=date_to
        ),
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
