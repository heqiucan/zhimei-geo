"""Pydantic v2 schemas for GEO question bank & dual-track monitoring (A-line)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class QuestionCreateRequest(BaseModel):
    text: str = Field(min_length=2, max_length=300)
    city: str = Field(default="", max_length=64)
    service_line: str = Field(default="抗衰光电", max_length=64)
    intent: str = Field(default="品类与城市找院", max_length=64)
    priority: Literal["high", "medium", "low"] = "high"
    source_type: Literal["manual", "csv", "fanout"] = "manual"


class QuestionBatchCreateRequest(BaseModel):
    items: list[QuestionCreateRequest] = Field(min_length=1, max_length=2000)


class QuestionImportPreviewItem(BaseModel):
    text: str
    original_text: str
    city: str
    service_line: str
    intent: str
    priority: Literal["high", "medium", "low"]
    rewritten: bool = False


class QuestionImportFileResponse(BaseModel):
    dry_run: bool
    filename: str
    raw_cell_count: int
    ready_count: int
    created_count: int
    skipped_noise: int
    skipped_duplicate_in_file: int
    skipped_existing: int
    service_breakdown: dict[str, int]
    intent_breakdown: dict[str, int]
    preview_items: list[QuestionImportPreviewItem]
    created_items: list[QuestionItem] = Field(default_factory=list)


class QuestionItem(BaseModel):
    id: str
    project_id: str
    text: str
    city: str
    service_line: str
    intent: str
    priority: str
    source_type: str
    is_active: bool
    created_at: str


class FanoutPreviewRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=64)
    city: str = Field(default="", max_length=64)


class OnlineBatchCreateRequest(BaseModel):
    platforms: list[str] = Field(min_length=1, max_length=6)
    question_ids: list[str] = Field(default_factory=list)


class ManualObservationCreateRequest(BaseModel):
    question_id: str = Field(min_length=1, max_length=36)
    platform: str = Field(min_length=1, max_length=32)
    answer_text: str = Field(min_length=2, max_length=20000)
    citation_urls: list[str] = Field(default_factory=list)
    web_search_enabled: bool = True


class ObservationItem(BaseModel):
    id: str
    batch_id: str
    question_id: str
    question_text: str
    question_city: str
    question_intent: str
    platform: str
    capture_mode: str
    model_version: str
    web_search_enabled: bool
    status: str
    error_code: str
    answer_text: str
    citations: list[dict]
    mentioned: bool
    cited: bool
    competitors_found: list[str]
    sentiment: str
    risk_level: str
    inaccurate_flag: bool
    inaccurate_reason: str
    created_at: str


class BatchItem(BaseModel):
    id: str
    project_id: str
    capture_mode: str
    platforms: list[str]
    status: str
    total_count: int
    valid_count: int
    failed_count: int
    created_at: str
    finished_at: str | None
