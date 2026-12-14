"""Core enterprise PostgreSQL ORM models (sys_*, kb_*, geo_*).

All business tables carry org_id for strict multi-tenant isolation.
Historical snapshots (kb_source_versions, geo_observations, geo_draft_revisions,
sys_audit_logs) are append-only by design.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.database import Base, JSONType, new_id, utc_now


# ---------------------------------------------------------------------------
# System / Multi-Tenant Enterprise Tables (sys_*)
# ---------------------------------------------------------------------------


class Organization(Base):
    __tablename__ = "sys_organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("org"))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    industry: Mapped[str] = mapped_column(String(64), nullable=False, default="medical_aesthetics_cn")
    plan_tier: Mapped[str] = mapped_column(String(32), nullable=False, default="enterprise_trial")
    max_seats: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    monthly_probe_quota: Mapped[int] = mapped_column(Integer, nullable=False, default=3000)
    monthly_probe_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    monthly_token_quota: Mapped[int] = mapped_column(Integer, nullable=False, default=2_000_000)
    monthly_token_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class User(Base):
    __tablename__ = "sys_users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("usr"))
    email: Mapped[str] = mapped_column(String(160), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(80), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class Membership(Base):
    __tablename__ = "sys_memberships"
    __table_args__ = (UniqueConstraint("org_id", "user_id", name="uq_sys_membership_org_user"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("mem"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=False, index=True)
    # org_admin | operator | compliance_reviewer | viewer
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="operator")
    allowed_project_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AuditLog(Base):
    __tablename__ = "sys_audit_logs"
    __table_args__ = (Index("ix_sys_audit_org_created", "org_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("aud"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(48), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class ModelCallLog(Base):
    __tablename__ = "sys_model_calls"
    __table_args__ = (Index("ix_sys_model_calls_org_created", "org_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("mcl"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    tier: Mapped[str] = mapped_column(String(16), nullable=False)  # fast | strong
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)  # ok | failed | timeout
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


# ---------------------------------------------------------------------------
# GEO Projects & Brand Entity Profiles (geo_*)
# ---------------------------------------------------------------------------


class GeoProject(Base):
    __tablename__ = "geo_projects"
    __table_args__ = (Index("ix_geo_projects_org_city", "org_id", "city"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("prj"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    clinic_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    brand_name: Mapped[str] = mapped_column(String(80), nullable=False)
    brand_aliases: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    disambiguation_rules: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    doctor_names: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    official_domains: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    competitors: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    domain_pack_id: Mapped[str] = mapped_column(String(64), nullable=False, default="medical_aesthetics_cn")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


# ---------------------------------------------------------------------------
# Authoritative Medical Aesthetics Knowledge Base (kb_*)
# ---------------------------------------------------------------------------


class KnowledgeSource(Base):
    __tablename__ = "kb_sources"
    __table_args__ = (Index("ix_kb_sources_org_project", "org_id", "project_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("kbs"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    # 机构执业资质 | 主诊医生执业档案 | 正品仪器与药械授权 | 广审号与有效期凭证 | 项目适用边界与禁忌症
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class KnowledgeSourceVersion(Base):
    __tablename__ = "kb_source_versions"
    __table_args__ = (UniqueConstraint("source_id", "version", name="uq_kb_source_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("kbv"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("kb_sources.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    structured_meta: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    approval_number: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # draft | approved | expired | revoked
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    approved_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


# ---------------------------------------------------------------------------
# Questions & Dual-Track Monitoring Evidence (geo_*)
# ---------------------------------------------------------------------------


class GeoQuestionCluster(Base):
    __tablename__ = "geo_question_clusters"
    __table_args__ = (Index("ix_geo_clusters_org_project", "org_id", "project_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("cls"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    service_line: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    intent: Mapped[str] = mapped_column(String(64), nullable=False, default="品类与城市找院")
    # Denormalized pointer (no FK to avoid circular FK dependency with geo_questions.cluster_id)
    canonical_question_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class GeoQuestion(Base):
    __tablename__ = "geo_questions"
    __table_args__ = (
        Index("ix_geo_questions_org_project", "org_id", "project_id"),
        Index("ix_geo_questions_scope", "org_id", "project_id", "is_active", "pool", "service_line", "intent"),
        Index("ix_geo_questions_stem", "org_id", "project_id", "normalized_stem"),
        Index("ix_geo_questions_cluster", "org_id", "project_id", "cluster_id"),
        Index("ix_geo_questions_batch", "org_id", "project_id", "source_batch"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("qst"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    service_line: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    intent: Mapped[str] = mapped_column(String(64), nullable=False, default="discovery")
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")  # high | medium | low
    source_type: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")  # manual | csv | fanout
    # benchmark | active | candidate | archived (invariant: is_active == (pool != 'archived'))
    pool: Mapped[str] = mapped_column(String(24), nullable=False, default="candidate", server_default="candidate")
    # generic | brand | competitor | cross_city | noise
    query_type: Mapped[str] = mapped_column(String(24), nullable=False, default="generic", server_default="generic")
    cluster_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("geo_question_clusters.id"), nullable=True
    )
    is_canonical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    normalized_stem: Mapped[str] = mapped_column(String(160), nullable=False, default="", server_default="")
    source_batch: Mapped[str] = mapped_column(String(80), nullable=False, default="", server_default="")
    origin_text: Mapped[str] = mapped_column(String(300), nullable=False, default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class GeoMonitorSchedule(Base):
    __tablename__ = "geo_monitor_schedules"
    __table_args__ = (
        Index("ix_geo_schedules_org_project", "org_id", "project_id"),
        Index("ix_geo_schedules_due", "is_enabled", "is_archived", "next_run_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("sch"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # daily | weekly | post_publish (post_publish reserved for B-line publish integration)
    frequency_type: Mapped[str] = mapped_column(String(24), nullable=False, default="weekly")
    # ISO weekdays: 1=Mon .. 7=Sun (empty for daily/post_publish)
    weekdays: Mapped[list[int]] = mapped_column(JSONType, nullable=False, default=list)
    run_time: Mapped[str] = mapped_column(String(5), nullable=False, default="09:00")
    timezone: Mapped[str] = mapped_column(String(40), nullable=False, default="Asia/Shanghai")
    platforms: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    # all_active | high_priority | benchmark | service_line | intent | source_batch
    question_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="all_active")
    service_lines: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    intents: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    source_batches: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    p0_alert_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    p0_alert_webhook: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    reprobe_after_publish: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Denormalized pointer (no FK to avoid circular FK dependency with geo_monitor_batches.schedule_id)
    last_batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # idle | queued | running | completed | partial_failed | failed | cancelled | skipped_quota | skipped_empty
    last_status: Mapped[str] = mapped_column(String(24), nullable=False, default="idle")
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class GeoMonitorBatch(Base):
    __tablename__ = "geo_monitor_batches"
    __table_args__ = (Index("ix_geo_batches_org_project", "org_id", "project_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("bat"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    # api_auto | manual_app
    capture_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="api_auto")
    platforms: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    question_snapshot: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    # queued | running | completed | partial_failed | cancelled
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    total_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    schedule_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("geo_monitor_schedules.id"), nullable=True, index=True
    )
    # manual | manual_app | schedule_auto | schedule_manual | post_publish
    trigger_source: Mapped[str] = mapped_column(
        String(24), nullable=False, default="manual", server_default="manual"
    )
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GeoObservation(Base):
    __tablename__ = "geo_observations"
    __table_args__ = (
        Index("ix_geo_obs_batch_platform", "batch_id", "platform"),
        Index("ix_geo_obs_question_platform_latest", "org_id", "question_id", "platform", "created_at"),
        Index("ix_geo_obs_batch_status_error", "org_id", "batch_id", "status", "platform", "error_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("obs"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False, index=True)
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_monitor_batches.id"), nullable=False)
    question_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_questions.id"), nullable=False, index=True)
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    capture_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="api_auto")
    model_version: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    web_search_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ok")  # ok | failed
    error_code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    answer_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    citations: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    mentioned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    official_cited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    brand_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    competitors_found: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    competitor_ranks: Mapped[dict[str, int]] = mapped_column(JSONType, nullable=False, default=dict)
    matched_fact_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    sentiment: Mapped[str] = mapped_column(String(24), nullable=False, default="neutral")
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="none")  # none | p1 | p0
    inaccurate_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inaccurate_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    raw_payload: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class GeoObservationAnalysis(Base):
    """Immutable versioned analysis derivations over raw GeoObservation answers (A-line).

    Never mutates geo_observations.answer_text or legacy v1 fields; supports comparing
    analysis versions (e.g. legacy_v1 vs rules_v2) and storing human disambiguation reviews.
    """

    __tablename__ = "geo_observation_analyses"
    __table_args__ = (
        Index("ix_geo_obs_analyses_proj_ver_run", "org_id", "project_id", "analysis_version", "reanalyze_run_id"),
        Index("ix_geo_obs_analyses_obs_created", "observation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("ana"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False, index=True)
    observation_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_observations.id"), nullable=False)
    analysis_version: Mapped[str] = mapped_column(String(32), nullable=False, default="rules_v2")
    reanalyze_run_id: Mapped[str] = mapped_column(String(48), nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="local_rules")
    fact_snapshot_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="as_of_observation")
    # matched | ambiguous | excluded | not_mentioned
    mention_status: Mapped[str] = mapped_column(String(24), nullable=False, default="not_mentioned")
    mentioned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mention_evidence: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    brand_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    competitors_found: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    competitor_ranks: Mapped[dict[str, int]] = mapped_column(JSONType, nullable=False, default=dict)
    cited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    official_cited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    third_party_cited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    provider_cited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inline_url_cited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    citations: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    matched_fact_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    sentiment: Mapped[str] = mapped_column(String(24), nullable=False, default="neutral")
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    inaccurate_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inaccurate_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    fact_check: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    # none | pending_review | confirmed_match | confirmed_false_positive | confirmed_p0 | dismissed_p0
    human_review_status: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    human_review_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reviewed_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


# ---------------------------------------------------------------------------
# Multi-Agent Optimization Workflow, Drafts & Publications (geo_*)
# ---------------------------------------------------------------------------


class GeoTask(Base):
    __tablename__ = "geo_tasks"
    __table_args__ = (Index("ix_geo_tasks_org_project", "org_id", "project_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("tsk"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    question_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_questions.id"), nullable=False)
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 0..5
    # queued | running | blocked_missing_facts | awaiting_review | completed | paused | failed
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    draft_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    missing_facts: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class GeoTaskEvent(Base):
    __tablename__ = "geo_task_events"
    __table_args__ = (Index("ix_geo_task_events_task", "task_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("tev"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_tasks.id"), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(48), nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class GeoDraft(Base):
    __tablename__ = "geo_drafts"
    __table_args__ = (Index("ix_geo_drafts_org_project", "org_id", "project_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("drf"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    question_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_questions.id"), nullable=False)
    template_type: Mapped[str] = mapped_column(String(48), nullable=False, default="pdp_decision")
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="official_web")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # draft | in_review | approved | published | rejected
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class GeoDraftRevision(Base):
    __tablename__ = "geo_draft_revisions"
    __table_args__ = (UniqueConstraint("draft_id", "revision", name="uq_geo_draft_revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("drv"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False, index=True)
    draft_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_drafts.id"), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    source_snapshots: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    guardrail_report: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class GeoPublication(Base):
    __tablename__ = "geo_publications"
    __table_args__ = (Index("ix_geo_publications_org_draft", "org_id", "draft_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("pub"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    draft_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_drafts.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_draft_revisions.id"), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    published_url: Mapped[str] = mapped_column(String(500), nullable=False)
    recorded_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class GeoReviewComment(Base):
    """Append-only review trail: free comments plus submit / approve / reject actions."""

    __tablename__ = "geo_review_comments"
    __table_args__ = (Index("ix_geo_review_comments_draft", "org_id", "draft_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("rvc"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    draft_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_drafts.id"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    # comment | submit | approve | reject
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="comment")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class GeoPublishPlan(Base):
    """A scheduled publication reminder. No channel API is connected, so nothing is auto-posted."""

    __tablename__ = "geo_publish_plans"
    __table_args__ = (Index("ix_geo_publish_plans_draft", "org_id", "draft_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("ppl"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    draft_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_drafts.id"), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    # planned | done | cancelled
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="planned")
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


# ---------------------------------------------------------------------------
# Publish Verification, Lightweight Site Audit & Post-Publish Reprobe (Batch 2)
# ---------------------------------------------------------------------------


class GeoPublishCampaign(Base):
    __tablename__ = "geo_publish_campaigns"
    __table_args__ = (
        Index("ix_geo_publish_campaigns_org_project", "org_id", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("plp"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    publication_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("geo_publications.id"), nullable=True
    )
    draft_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    revision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="official_web")
    published_url: Mapped[str] = mapped_column(String(500), nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    target_question_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    target_platforms: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    baseline_analysis_version: Mapped[str] = mapped_column(String(32), nullable=False, default="rules_v2")
    baseline_window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    baseline_cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    baseline_snapshot: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    latest_audit_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reprobe_batch_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("geo_monitor_batches.id"), nullable=True
    )
    reprobe_batch_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class GeoSiteAudit(Base):
    __tablename__ = "geo_site_audits"
    __table_args__ = (
        Index("ix_geo_site_audits_org_campaign", "org_id", "campaign_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("aud"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    campaign_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("geo_publish_campaigns.id"), nullable=True
    )
    target_url: Mapped[str] = mapped_column(String(500), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    final_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    content_type: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    page_accessible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # ok | http_error | login_wall | anti_bot | empty_shell | blocked_ssrf | network_error
    page_access_status: Mapped[str] = mapped_column(String(32), nullable=False, default="network_error")
    page_access_detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    content_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    jsonld_found: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    jsonld_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    jsonld_types: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    jsonld_matches_facts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    llms_txt_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    # valid | missing | invalid_html | empty | error
    llms_txt_status: Mapped[str] = mapped_column(String(32), nullable=False, default="missing")
    llms_txt_detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # checked | missing | error
    robots_txt_status: Mapped[str] = mapped_column(String(32), nullable=False, default="missing")
    robots_rules: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    editorial_suggestions: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    checks: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    audited_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


# ---------------------------------------------------------------------------
# PostgreSQL Persistent Probe Job Queue (Batch 3 - Module 1)
# ---------------------------------------------------------------------------


class GeoProbeJob(Base):
    __tablename__ = "geo_probe_jobs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_geo_probe_jobs_idempotency_key"),
        Index("ix_geo_probe_jobs_claim", "status", "available_at", "created_at"),
        Index("ix_geo_probe_jobs_batch_status", "batch_id", "status"),
        Index("ix_geo_probe_jobs_lease_expiry", "status", "lease_expires_at"),
        Index("ix_geo_probe_jobs_org_proj", "org_id", "project_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("job"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_monitor_batches.id"), nullable=False)
    question_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_questions.id"), nullable=False)
    platform_id: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(140), nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    retry_of_obs_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # queued | leased | completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    leased_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    leased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Explicitly marks jobs reclaimed after lease timeout so external double-billing risk is observable
    duplicate_call_risk: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reclaimed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------------------
# Cited External Content & Evidence Gap Analysis (Batch 3 - Module 2)
# ---------------------------------------------------------------------------


class GeoCitationGapAnalysis(Base):
    __tablename__ = "geo_citation_gap_analyses"
    __table_args__ = (
        Index("ix_geo_citation_gap_org_proj_created", "org_id", "project_id", "created_at"),
        Index("ix_geo_citation_gap_url", "org_id", "project_id", "target_url"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("gap"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    question_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("geo_questions.id"), nullable=True
    )
    target_url: Mapped[str] = mapped_column(String(500), nullable=False)
    domain: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    channel_label: Mapped[str] = mapped_column(String(64), nullable=False, default="其他外部网站")
    cited_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cited_platforms: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    # ok | blocked_ssrf | login_wall | anti_bot | empty_shell | http_error | network_error
    fetch_status: Mapped[str] = mapped_column(String(32), nullable=False, default="network_error")
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fetch_detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    page_title: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    headings: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    text_excerpt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    structure_signals: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    detected_evidence_types: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    supported_by_approved_facts: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    missing_in_approved_facts: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    # update_or_create_page | add_approved_fact_first | manual_review_fetch_blocked | monitor_only
    recommended_action: Mapped[str] = mapped_column(String(48), nullable=False, default="monitor_only")
    action_items: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    research_disclaimer: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


# ---------------------------------------------------------------------------
# Website Crawler Log Ingestion & Crawl Coverage (Batch 3 - Module 3)
# ---------------------------------------------------------------------------


class GeoCrawlerLogBatch(Base):
    __tablename__ = "geo_crawler_log_batches"
    __table_args__ = (
        Index("ix_geo_crawler_log_batches_org_proj", "org_id", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("clb"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    # nginx_combined | jsonl | csv | auto
    source_format: Mapped[str] = mapped_column(String(32), nullable=False, default="nginx_combined")
    filename: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    rule_catalog_version: Mapped[str] = mapped_column(String(48), nullable=False, default="crawler_rules_2026_12_10")
    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched_bot_events: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ignored_lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imported_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("sys_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class GeoCrawlerEvent(Base):
    __tablename__ = "geo_crawler_events"
    __table_args__ = (
        Index("ix_geo_crawler_events_org_proj_path", "org_id", "project_id", "requested_path"),
        Index("ix_geo_crawler_events_org_proj_bot", "org_id", "project_id", "bot_id", "event_time"),
        Index("ix_geo_crawler_events_batch", "batch_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: new_id("cev"))
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("sys_organizations.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_projects.id"), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("geo_crawler_log_batches.id"), nullable=False)
    # Normalized path without query string or visitor IP (privacy-safe)
    requested_path: Mapped[str] = mapped_column(String(500), nullable=False)
    http_status: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    bot_id: Mapped[str] = mapped_column(String(48), nullable=False)
    bot_name: Mapped[str] = mapped_column(String(80), nullable=False)
    bot_vendor: Mapped[str] = mapped_column(String(80), nullable=False)
    # ai_search | ai_training | traditional_search
    bot_category: Mapped[str] = mapped_column(String(32), nullable=False, default="ai_search")
    match_confidence: Mapped[str] = mapped_column(String(32), nullable=False, default="exact_ua_token")
    user_agent_excerpt: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
