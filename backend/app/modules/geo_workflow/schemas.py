"""Pydantic v2 schemas for 5-step optimization workflow, drafts, and publications (B-line)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import field_validator, BaseModel, Field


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
    # False keeps the content as a private draft instead of sending it to review.
    submit: bool = True


class DraftCreateRequest(BaseModel):
    question_id: str = Field(min_length=1, max_length=36)
    title: str = Field(min_length=1, max_length=200)
    body_md: str = Field(min_length=10, max_length=40000)
    template_type: str = Field(default="pdp_decision", max_length=48)
    channel: str = Field(default="official_web", max_length=32)
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    submit: bool = False


class RejectRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=1000)


class CommentCreateRequest(BaseModel):
    body: str = Field(min_length=1, max_length=1000)


class PublishPlanCreateRequest(BaseModel):
    channel: Literal["official_web", "wechat_oa", "zhihu", "douyin_toutiao"] = "official_web"
    scheduled_at: datetime
    note: str = Field(default="", max_length=300)

    @field_validator("scheduled_at")
    @classmethod
    def _scheduled_at_in_range(cls, value: datetime) -> datetime:
        # Reject absurd dates (e.g. year 9999): they overflow the DB timezone conversion
        # and would make every later read of the draft fail.
        if value.year < 2000 or value.year > 2100:
            raise ValueError("计划发布时间需在 2000–2100 年之间。")
        return value


class ReviewCommentItem(BaseModel):
    id: str
    revision: int
    kind: str
    body: str
    author_name: str | None
    created_at: str


class PublishPlanItem(BaseModel):
    id: str
    channel: str
    scheduled_at: str
    note: str
    status: str
    created_at: str


class PublicationCreateRequest(BaseModel):
    channel: Literal["official_web", "wechat_oa", "zhihu", "douyin_toutiao"] = "official_web"
    # http(s) only: the URL is rendered as a clickable link in the console.
    published_url: str = Field(min_length=8, max_length=500, pattern=r"^\s*https?://\S+\s*$")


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
    comments: list[ReviewCommentItem] = Field(default_factory=list)
    publish_plans: list[PublishPlanItem] = Field(default_factory=list)
    rejection_reason: str | None = None
    updated_at: str
