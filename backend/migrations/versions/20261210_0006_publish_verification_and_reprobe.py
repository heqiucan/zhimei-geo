"""Add geo_publish_campaigns and geo_site_audits tables for Batch 2 publish-to-reprobe loop.

Revision ID: 20261210_0006
Revises: 20261210_0005
Create Date: 2026-12-10
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from backend.app.core.database import JSONType

revision = "20261210_0006"
down_revision = "20261210_0005"
branch_labels = None
depends_on = None


def _ensure_index(inspector, table_name: str, index_name: str, columns: list[str]) -> None:
    existing = {idx["name"] for idx in inspector.get_indexes(table_name)}
    if index_name not in existing:
        op.create_index(index_name, table_name, columns, unique=False)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "geo_publish_campaigns" not in tables:
        op.create_table(
            "geo_publish_campaigns",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("org_id", sa.String(36), sa.ForeignKey("sys_organizations.id"), nullable=False),
            sa.Column("project_id", sa.String(36), sa.ForeignKey("geo_projects.id"), nullable=False),
            sa.Column("publication_id", sa.String(36), sa.ForeignKey("geo_publications.id"), nullable=True),
            sa.Column("draft_id", sa.String(36), nullable=True),
            sa.Column("revision_id", sa.String(36), nullable=True),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("channel", sa.String(32), nullable=False, server_default="official_web"),
            sa.Column("published_url", sa.String(500), nullable=False),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("target_question_ids", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("target_platforms", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("baseline_analysis_version", sa.String(32), nullable=False, server_default="rules_v2"),
            sa.Column("baseline_window_days", sa.Integer(), nullable=False, server_default="30"),
            sa.Column("baseline_cutoff_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("baseline_snapshot", JSONType, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("latest_audit_id", sa.String(36), nullable=True),
            sa.Column("reprobe_batch_id", sa.String(36), sa.ForeignKey("geo_monitor_batches.id"), nullable=True),
            sa.Column("reprobe_batch_ids", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_by", sa.String(36), sa.ForeignKey("sys_users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

    if "geo_site_audits" not in tables:
        op.create_table(
            "geo_site_audits",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("org_id", sa.String(36), sa.ForeignKey("sys_organizations.id"), nullable=False),
            sa.Column("project_id", sa.String(36), sa.ForeignKey("geo_projects.id"), nullable=False),
            sa.Column("campaign_id", sa.String(36), sa.ForeignKey("geo_publish_campaigns.id"), nullable=True),
            sa.Column("target_url", sa.String(500), nullable=False),
            sa.Column("http_status", sa.Integer(), nullable=True),
            sa.Column("final_url", sa.String(500), nullable=False, server_default=""),
            sa.Column("content_type", sa.String(120), nullable=False, server_default=""),
            sa.Column("page_accessible", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("page_access_status", sa.String(32), nullable=False, server_default="network_error"),
            sa.Column("page_access_detail", sa.Text(), nullable=False, server_default=""),
            sa.Column("content_published", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("jsonld_found", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("jsonld_valid", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("jsonld_types", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("jsonld_matches_facts", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("llms_txt_url", sa.String(500), nullable=False, server_default=""),
            sa.Column("llms_txt_status", sa.String(32), nullable=False, server_default="missing"),
            sa.Column("llms_txt_detail", sa.Text(), nullable=False, server_default=""),
            sa.Column("robots_txt_status", sa.String(32), nullable=False, server_default="missing"),
            sa.Column("robots_rules", JSONType, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("editorial_suggestions", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("checks", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("audited_by", sa.String(36), sa.ForeignKey("sys_users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    inspector = sa.inspect(bind)
    _ensure_index(
        inspector,
        "geo_publish_campaigns",
        "ix_geo_publish_campaigns_org_project",
        ["org_id", "project_id", "created_at"],
    )
    _ensure_index(
        inspector,
        "geo_site_audits",
        "ix_geo_site_audits_org_campaign",
        ["org_id", "campaign_id", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "geo_site_audits" in tables:
        op.drop_table("geo_site_audits")
    if "geo_publish_campaigns" in tables:
        op.drop_table("geo_publish_campaigns")
