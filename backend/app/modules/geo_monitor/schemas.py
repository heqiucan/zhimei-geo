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
    official_cited: bool = False
    third_party_cited: bool = False
    brand_rank: int | None = None
    competitors_found: list[str]
    competitor_ranks: dict[str, int] = Field(default_factory=dict)
    matched_fact_ids: list[str] = Field(default_factory=list)
    fact_check: dict = Field(default_factory=dict)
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
    completed_count: int = 0
    p0_count: int = 0
    schedule_id: str | None = None
    trigger_source: str = "manual"
    created_at: str
    finished_at: str | None


class ScheduleCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    frequency_type: Literal["daily", "weekly", "post_publish"] = "weekly"
    weekdays: list[int] = Field(default_factory=lambda: [1, 3, 5])
    run_time: str = Field(default="09:00", max_length=5)
    timezone: str = Field(default="Asia/Shanghai", max_length=40)
    platforms: list[str] = Field(min_length=1, max_length=6)
    question_scope: Literal["all_active", "high_priority", "service_line", "intent"] = "all_active"
    service_lines: list[str] = Field(default_factory=list)
    intents: list[str] = Field(default_factory=list)
    p0_alert_enabled: bool = True
    p0_alert_webhook: str = Field(default="", max_length=500)
    reprobe_after_publish: bool = False
    is_enabled: bool = True


class ScheduleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    frequency_type: Literal["daily", "weekly", "post_publish"] | None = None
    weekdays: list[int] | None = None
    run_time: str | None = Field(default=None, max_length=5)
    timezone: str | None = Field(default=None, max_length=40)
    platforms: list[str] | None = Field(default=None, min_length=1, max_length=6)
    question_scope: Literal["all_active", "high_priority", "service_line", "intent"] | None = None
    service_lines: list[str] | None = None
    intents: list[str] | None = None
    p0_alert_enabled: bool | None = None
    p0_alert_webhook: str | None = Field(default=None, max_length=500)
    reprobe_after_publish: bool | None = None
    is_enabled: bool | None = None


class ScheduleItem(BaseModel):
    id: str
    project_id: str
    name: str
    frequency_type: str
    weekdays: list[int]
    run_time: str
    timezone: str
    platforms: list[str]
    question_scope: str
    service_lines: list[str]
    intents: list[str]
    p0_alert_enabled: bool
    p0_alert_webhook_configured: bool
    p0_alert_webhook_masked: str
    uses_global_webhook: bool = False
    reprobe_after_publish: bool
    is_enabled: bool
    next_run_at: str | None
    last_run_at: str | None
    last_batch_id: str | None
    last_status: str
    last_error: str
    matched_question_count: int
    estimated_quota: int
    last_batch: BatchItem | None = None
    created_at: str
    updated_at: str


class ScheduleRunResponse(BaseModel):
    schedule: ScheduleItem
    batch: BatchItem


class BatchRetryResponse(BaseModel):
    batch: BatchItem
    retry_count: int
