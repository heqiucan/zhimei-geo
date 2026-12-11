"""Add geo_probe_jobs PostgreSQL persistent probe queue table (Batch 3 - Module 1).

Revision ID: 20261210_0007
Revises: 20261210_0006
Create Date: 2026-12-10
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261210_0007"
down_revision = "20261210_0006"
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

    if "geo_probe_jobs" not in tables:
        op.create_table(
            "geo_probe_jobs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("org_id", sa.String(36), sa.ForeignKey("sys_organizations.id"), nullable=False),
            sa.Column("project_id", sa.String(36), sa.ForeignKey("geo_projects.id"), nullable=False),
            sa.Column("batch_id", sa.String(36), sa.ForeignKey("geo_monitor_batches.id"), nullable=False),
            sa.Column("question_id", sa.String(36), sa.ForeignKey("geo_questions.id"), nullable=False),
            sa.Column("platform_id", sa.String(32), nullable=False),
            sa.Column("idempotency_key", sa.String(140), nullable=False),
            sa.Column("question_text", sa.Text(), nullable=False),
            sa.Column("city", sa.String(64), nullable=False, server_default=""),
            sa.Column("retry_of_obs_id", sa.String(36), nullable=True),
            sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("leased_by", sa.String(80), nullable=True),
            sa.Column("leased_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("observation_id", sa.String(36), nullable=True),
            sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
            sa.Column("duplicate_call_risk", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("reclaimed_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("idempotency_key", name="uq_geo_probe_jobs_idempotency_key"),
        )

    inspector = sa.inspect(bind)
    _ensure_index(
        inspector,
        "geo_probe_jobs",
        "ix_geo_probe_jobs_claim",
        ["status", "available_at", "created_at"],
    )
    _ensure_index(
        inspector,
        "geo_probe_jobs",
        "ix_geo_probe_jobs_batch_status",
        ["batch_id", "status"],
    )
    _ensure_index(
        inspector,
        "geo_probe_jobs",
        "ix_geo_probe_jobs_lease_expiry",
        ["status", "lease_expires_at"],
    )
    _ensure_index(
        inspector,
        "geo_probe_jobs",
        "ix_geo_probe_jobs_org_proj",
        ["org_id", "project_id", "status"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "geo_probe_jobs" in set(inspector.get_table_names()):
        op.drop_table("geo_probe_jobs")
