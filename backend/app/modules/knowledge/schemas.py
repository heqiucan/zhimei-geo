"""Pydantic v2 request and response schemas for authoritative medical knowledge (A-line)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ExpiryStatusType = Literal["valid", "expiring_soon", "expired"]


class KnowledgeSourceCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    category: str = Field(min_length=1, max_length=64)
    content_text: str = Field(min_length=5, max_length=20000)
    approval_number: str = Field(default="", max_length=80)
    expires_at: datetime | None = None
    structured_meta: dict = Field(default_factory=dict)


class KnowledgeVersionCreateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    content_text: str = Field(min_length=5, max_length=20000)
    approval_number: str | None = Field(default=None, max_length=80)
    expires_at: datetime | None = None
    structured_meta: dict | None = None


class KnowledgeVersionItem(BaseModel):
    id: str
    source_id: str
    version: int
    content_text: str
    structured_meta: dict
    approval_number: str
    expires_at: str | None
    status: Literal["draft", "approved", "expired", "revoked"]
    expiry_state: Literal["none", "valid", "expiring_soon", "expired"]
    expiry_status: ExpiryStatusType = "valid"
    days_until_expiry: int | None = None
    approved_by: str | None
    approved_by_name: str | None
    approved_at: str | None
    created_at: str


class KnowledgeSourceItem(BaseModel):
    id: str
    org_id: str
    project_id: str
    title: str
    category: str
    current_version: int
    latest_approved_version: int | None
    status: Literal["draft", "approved", "expired", "revoked"]
    expiry_state: Literal["none", "valid", "expiring_soon", "expired"]
    expiry_status: ExpiryStatusType = "valid"
    days_until_expiry: int | None = None
    misstatement_count: int = 0
    approval_number: str
    expires_at: str | None
    content_text: str
    structured_meta: dict
    approved_by_name: str | None
    approved_at: str | None
    created_at: str
    updated_at: str


class KnowledgeListResponse(BaseModel):
    implementation_status: str = "implemented"
    project_id: str
    allowed_categories: list[str]
    counts: dict[str, int]
    items: list[KnowledgeSourceItem]


class MachineReadableExportResponse(BaseModel):
    project_id: str
    approved_source_count: int
    excluded_expired_count: int = 0
    schema_json_ld: str
    llms_txt: str


class KnowledgeImportPreviewItem(BaseModel):
    index: int
    title: str
    category: str
    approval_number: str = ""
    expires_at: str | None = None
    content_text: str
    expiry_status: ExpiryStatusType = "valid"
    privacy_blocked: bool = False
    privacy_reasons: list[str] = Field(default_factory=list)
    guardrail_warnings: list[str] = Field(default_factory=list)
    duplicate_existing: bool = False
    selected: bool = True


class KnowledgeImportFileResponse(BaseModel):
    dry_run: bool
    filename: str
    raw_chunk_count: int
    ready_count: int
    created_count: int
    privacy_blocked_count: int
    duplicate_count: int
    expired_count: int
    items: list[KnowledgeImportPreviewItem]
    created_items: list[KnowledgeSourceItem] = Field(default_factory=list)


class KnowledgeMisstatementItem(BaseModel):
    observation_id: str
    batch_id: str
    question_id: str
    question_text: str
    service_line: str
    intent: str
    platform: str
    capture_mode: str
    risk_level: str
    inaccurate_reason: str
    answer_excerpt: str
    model_reviewed: bool = False
    created_at: str


class KnowledgeMisstatementResponse(BaseModel):
    source_id: str
    source_title: str
    category: str
    total_count: int
    p0_count: int
    items: list[KnowledgeMisstatementItem] = Field(default_factory=list)


class KnowledgeExpiryCheckResponse(BaseModel):
    checked_sources: int
    expiring_soon_count: int
    expired_count: int
    alerted_count: int
    webhook_sent: bool
