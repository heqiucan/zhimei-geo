"""Pydantic v2 schemas for 5-step optimization workflow, drafts, and publications (B-line)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class TaskCreateRequest(BaseModel):
    question_id: str = Field(min_length=1, max_length=36)
    template_type: str = Field(default="pdp_decision", max_length=48)
    channel: str = Field(default="official_web", max_length=32)


class TaskRunRequest(BaseModel):
    template_type: str = Field(default="pdp_decision", max_length=48)
    channel: str = Field(default="official_web", max_length=32)


class ComplianceTryRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class TaskEventItem(BaseModel):
    id: str
    agent_name: str
    step_index: int
    status: str
    summary: str
    payload: dict
    created_at: str


class TaskItem(BaseModel):
    id: str
    project_id: str
    question_id: str
    question_text: str
    current_step: int
    status: str
    draft_id: str | None
    missing_facts: list[str]
    events: list[TaskEventItem]
    created_at: str
    updated_at: str


class DraftRevisionCreateRequest(BaseModel):
    body_md: str = Field(min_length=10, max_length=40000)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    channel: str | None = Field(default=None, max_length=32)


class PublicationCreateRequest(BaseModel):
    channel: Literal["official_web", "wechat_oa", "zhihu", "douyin_toutiao"] = "official_web"
    published_url: str = Field(min_length=8, max_length=500)


class PublicationItem(BaseModel):
    id: str
    draft_id: str
    revision_id: str
    channel: str
    published_url: str
    published_at: str


class DraftItem(BaseModel):
    id: str
    project_id: str
    question_id: str
    template_type: str
    channel: str
    title: str
    current_revision: int
    status: str
    body_md: str
    previous_body_md: str | None
    source_snapshots: list[dict]
    guardrail_report: dict
    approved_by_name: str | None
    approved_at: str | None
    publications: list[PublicationItem]
    updated_at: str
