"""Add project brand disambiguation rules and immutable geo_observation_analyses table.

Revision ID: 20261210_0005
Revises: 20261205_0004
Create Date: 2026-12-10
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from backend.app.core.database import JSONType

revision = "20261210_0005"
down_revision = "20261205_0004"
branch_labels = None
depends_on = None


def _ensure_index(inspector, table_name: str, index_name: str, columns: list[str]) -> None:
    existing = {idx["name"] for idx in inspector.get_indexes(table_name)}
    if index_name not in existing:
        op.create_index(index_name, table_name, columns, unique=False)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # 1. Additive disambiguation_rules JSON column on geo_projects (backward-compatible default '{}')
    proj_cols = {c["name"] for c in inspector.get_columns("geo_projects")}
    if "disambiguation_rules" not in proj_cols:
        op.add_column(
            "geo_projects",
            sa.Column("disambiguation_rules", JSONType(), nullable=False, server_default=sa.text("'{}'")),
        )

    # 2. Append-only versioned derivation table geo_observation_analyses
    tables = set(inspector.get_table_names())
    if "geo_observation_analyses" not in tables:
        op.create_table(
            "geo_observation_analyses",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("org_id", sa.String(36), sa.ForeignKey("sys_organizations.id"), nullable=False),
            sa.Column("project_id", sa.String(36), sa.ForeignKey("geo_projects.id"), nullable=False),
            sa.Column("observation_id", sa.String(36), sa.ForeignKey("geo_observations.id"), nullable=False),
            sa.Column("analysis_version", sa.String(32), nullable=False, server_default="rules_v2"),
            sa.Column("reanalyze_run_id", sa.String(48), nullable=False, server_default=""),
            sa.Column("mode", sa.String(24), nullable=False, server_default="local_rules"),
            sa.Column("fact_snapshot_mode", sa.String(24), nullable=False, server_default="as_of_observation"),
            sa.Column("mention_status", sa.String(24), nullable=False, server_default="not_mentioned"),
            sa.Column("mentioned", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("mention_evidence", JSONType(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("brand_rank", sa.Integer(), nullable=True),
            sa.Column("competitors_found", JSONType(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("competitor_ranks", JSONType(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("cited", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("official_cited", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("third_party_cited", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("provider_cited", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("inline_url_cited", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("citations", JSONType(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("matched_fact_ids", JSONType(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("sentiment", sa.String(24), nullable=False, server_default="neutral"),
            sa.Column("risk_level", sa.String(16), nullable=False, server_default="none"),
            sa.Column("inaccurate_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("inaccurate_reason", sa.Text(), nullable=False, server_default=""),
            sa.Column("fact_check", JSONType(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("human_review_status", sa.String(32), nullable=False, server_default="none"),
            sa.Column("human_review_note", sa.Text(), nullable=False, server_default=""),
            sa.Column("reviewed_by", sa.String(36), sa.ForeignKey("sys_users.id"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    inspector = sa.inspect(bind)
    _ensure_index(
        inspector,
        "geo_observation_analyses",
        "ix_geo_obs_analyses_proj_ver_run",
        ["org_id", "project_id", "analysis_version", "reanalyze_run_id"],
    )
    _ensure_index(
        inspector,
        "geo_observation_analyses",
        "ix_geo_obs_analyses_obs_created",
        ["observation_id", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "geo_observation_analyses" in set(inspector.get_table_names()):
        op.drop_table("geo_observation_analyses")
    proj_cols = {c["name"] for c in inspector.get_columns("geo_projects")}
    if "disambiguation_rules" in proj_cols:
        op.drop_column("geo_projects", "disambiguation_rules")
