"""Add geo_citation_gap_analyses table for Batch 3 - Module 2 cited content gap analysis.

Revision ID: 20261210_0008
Revises: 20261210_0007
Create Date: 2026-12-10
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from backend.app.core.database import JSONType

revision = "20261210_0008"
down_revision = "20261210_0007"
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

    if "geo_citation_gap_analyses" not in tables:
        op.create_table(
            "geo_citation_gap_analyses",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("org_id", sa.String(36), sa.ForeignKey("sys_organizations.id"), nullable=False),
            sa.Column("project_id", sa.String(36), sa.ForeignKey("geo_projects.id"), nullable=False),
            sa.Column("question_id", sa.String(36), sa.ForeignKey("geo_questions.id"), nullable=True),
            sa.Column("target_url", sa.String(500), nullable=False),
            sa.Column("domain", sa.String(160), nullable=False, server_default=""),
            sa.Column("channel_label", sa.String(64), nullable=False, server_default="其他外部网站"),
            sa.Column("cited_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("cited_platforms", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("fetch_status", sa.String(32), nullable=False, server_default="network_error"),
            sa.Column("http_status", sa.Integer(), nullable=True),
            sa.Column("fetch_detail", sa.Text(), nullable=False, server_default=""),
            sa.Column("page_title", sa.String(300), nullable=False, server_default=""),
            sa.Column("headings", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("text_excerpt", sa.Text(), nullable=False, server_default=""),
            sa.Column("structure_signals", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("detected_evidence_types", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("supported_by_approved_facts", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("missing_in_approved_facts", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("recommended_action", sa.String(48), nullable=False, server_default="monitor_only"),
            sa.Column("action_items", JSONType, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("research_disclaimer", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_by", sa.String(36), sa.ForeignKey("sys_users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    inspector = sa.inspect(bind)
    _ensure_index(
        inspector,
        "geo_citation_gap_analyses",
        "ix_geo_citation_gap_org_proj_created",
        ["org_id", "project_id", "created_at"],
    )
    _ensure_index(
        inspector,
        "geo_citation_gap_analyses",
        "ix_geo_citation_gap_url",
        ["org_id", "project_id", "target_url"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "geo_citation_gap_analyses" in set(inspector.get_table_names()):
        op.drop_table("geo_citation_gap_analyses")
