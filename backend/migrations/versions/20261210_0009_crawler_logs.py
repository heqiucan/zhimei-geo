"""Add geo_crawler_log_batches and geo_crawler_events tables (Batch 3 - Module 3).

Revision ID: 20261210_0009
Revises: 20261210_0008
Create Date: 2026-12-10
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261210_0009"
down_revision = "20261210_0008"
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

    if "geo_crawler_log_batches" not in tables:
        op.create_table(
            "geo_crawler_log_batches",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("org_id", sa.String(36), sa.ForeignKey("sys_organizations.id"), nullable=False),
            sa.Column("project_id", sa.String(36), sa.ForeignKey("geo_projects.id"), nullable=False),
            sa.Column("source_format", sa.String(32), nullable=False, server_default="nginx_combined"),
            sa.Column("filename", sa.String(200), nullable=False, server_default=""),
            sa.Column("rule_catalog_version", sa.String(48), nullable=False, server_default="crawler_rules_2026_12_10"),
            sa.Column("window_start", sa.DateTime(timezone=True), nullable=True),
            sa.Column("window_end", sa.DateTime(timezone=True), nullable=True),
            sa.Column("total_lines", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("matched_bot_events", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("ignored_lines", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("imported_by", sa.String(36), sa.ForeignKey("sys_users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    if "geo_crawler_events" not in tables:
        op.create_table(
            "geo_crawler_events",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("org_id", sa.String(36), sa.ForeignKey("sys_organizations.id"), nullable=False),
            sa.Column("project_id", sa.String(36), sa.ForeignKey("geo_projects.id"), nullable=False),
            sa.Column("batch_id", sa.String(36), sa.ForeignKey("geo_crawler_log_batches.id"), nullable=False),
            sa.Column("requested_path", sa.String(500), nullable=False),
            sa.Column("http_status", sa.Integer(), nullable=False, server_default="200"),
            sa.Column("bot_id", sa.String(48), nullable=False),
            sa.Column("bot_name", sa.String(80), nullable=False),
            sa.Column("bot_vendor", sa.String(80), nullable=False),
            sa.Column("bot_category", sa.String(32), nullable=False, server_default="ai_search"),
            sa.Column("match_confidence", sa.String(32), nullable=False, server_default="exact_ua_token"),
            sa.Column("user_agent_excerpt", sa.String(240), nullable=False, server_default=""),
            sa.Column("event_time", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    inspector = sa.inspect(bind)
    _ensure_index(
        inspector,
        "geo_crawler_log_batches",
        "ix_geo_crawler_log_batches_org_proj",
        ["org_id", "project_id", "created_at"],
    )
    _ensure_index(
        inspector,
        "geo_crawler_events",
        "ix_geo_crawler_events_org_proj_path",
        ["org_id", "project_id", "requested_path"],
    )
    _ensure_index(
        inspector,
        "geo_crawler_events",
        "ix_geo_crawler_events_org_proj_bot",
        ["org_id", "project_id", "bot_id", "event_time"],
    )
    _ensure_index(
        inspector,
        "geo_crawler_events",
        "ix_geo_crawler_events_batch",
        ["batch_id"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "geo_crawler_events" in tables:
        op.drop_table("geo_crawler_events")
    if "geo_crawler_log_batches" in tables:
        op.drop_table("geo_crawler_log_batches")
