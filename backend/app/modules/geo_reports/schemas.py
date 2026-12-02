"""Pydantic v2 schemas for GEO visibility & citation map reports (A-line)."""
from __future__ import annotations

from pydantic import BaseModel


class PlatformMetric(BaseModel):
    platform: str
    valid_count: int
    failed_count: int
    mention_count: int
    citation_count: int
    mention_rate: float | None
    citation_rate: float | None


class CitationMapItem(BaseModel):
    channel: str
    domain: str
    count: int
    share: float
    platforms: list[str]
    is_official: bool


class SovItem(BaseModel):
    name: str
    count: int
    rate: float | None
    is_self: bool


class BatchTrendItem(BaseModel):
    id: str
    capture_mode: str
    created_at: str
    total_count: int
    valid_count: int
    failed_count: int
    mention_rate: float | None
    citation_rate: float | None
    p0_count: int


class ReportSummaryResponse(BaseModel):
    implementation_status: str = "implemented"
    project_id: str
    total_observations: int
    valid_observations: int
    failed_observations: int
    mention_rate: float | None
    citation_rate: float | None
    p0_misstatement_count: int
    platform_breakdown: list[PlatformMetric]
    citation_map: list[CitationMapItem]
    sov_list: list[SovItem]
    batch_trends: list[BatchTrendItem]
    note: str


class MarkdownReportResponse(BaseModel):
    filename: str
    content_md: str
