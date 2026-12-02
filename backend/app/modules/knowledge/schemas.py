"""Pydantic v2 request and response schemas for authoritative medical knowledge (B-line)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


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
    schema_json_ld: str
    llms_txt: str
