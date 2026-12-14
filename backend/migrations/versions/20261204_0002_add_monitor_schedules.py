"""Add geo_monitor_schedules table and additive schedule fields on geo_monitor_batches.

Revision ID: 20261204_0002
Revises: 20261201_0001
Create Date: 2026-12-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from backend.app.core.database import JSONType

revision = "20261204_0002"
down_revision = "20261201_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "geo_monitor_schedules" not in existing_tables:
        op.create_table(
            "geo_monitor_schedules",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("org_id", sa.String(36), sa.ForeignKey("sys_organizations.id"), nullable=False),
            sa.Column("project_id", sa.String(36), sa.ForeignKey("geo_projects.id"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("frequency_type", sa.String(24), nullable=False, server_default="weekly"),
            sa.Column("weekdays", JSONType, nullable=False),
            sa.Column("run_time", sa.String(5), nullable=False, server_default="09:00"),
            sa.Column("timezone", sa.String(40), nullable=False, server_default="Asia/Shanghai"),
            sa.Column("platforms", JSONType, nullable=False),
            sa.Column("question_scope", sa.String(24), nullable=False, server_default="all_active"),
            sa.Column("service_lines", JSONType, nullable=False),
            sa.Column("intents", JSONType, nullable=False),
            sa.Column("p0_alert_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("p0_alert_webhook", sa.String(500), nullable=False, server_default=""),
            sa.Column("reprobe_after_publish", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_batch_id", sa.String(36), nullable=True),
            sa.Column("last_status", sa.String(24), nullable=False, server_default="idle"),
            sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_by", sa.String(36), sa.ForeignKey("sys_users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

    schedule_indexes = {idx["name"] for idx in inspector.get_indexes("geo_monitor_schedules")} if "geo_monitor_schedules" in sa.inspect(bind).get_table_names() else set()
    if "ix_geo_schedules_org_project" not in schedule_indexes:
        op.create_index("ix_geo_schedules_org_project", "geo_monitor_schedules", ["org_id", "project_id"])
    if "ix_geo_schedules_due" not in schedule_indexes:
        op.create_index(
            "ix_geo_schedules_due",
            "geo_monitor_schedules",
            ["is_enabled", "is_archived", "next_run_at"],
        )

    if "geo_monitor_batches" in existing_tables:
        batch_cols = {col["name"] for col in inspector.get_columns("geo_monitor_batches")}
        batch_indexes = {idx["name"] for idx in inspector.get_indexes("geo_monitor_batches")}
        batch_fks = inspector.get_foreign_keys("geo_monitor_batches")
        has_schedule_fk = any(fk.get("referred_table") == "geo_monitor_schedules" for fk in batch_fks)

        if "schedule_id" not in batch_cols:
            op.add_column("geo_monitor_batches", sa.Column("schedule_id", sa.String(36), nullable=True))
        if bind.dialect.name != "sqlite" and not has_schedule_fk:
            op.create_foreign_key(
                "fk_geo_monitor_batches_schedule_id",
                "geo_monitor_batches",
                "geo_monitor_schedules",
                ["schedule_id"],
                ["id"],
            )
        if "ix_geo_monitor_batches_schedule_id" not in batch_indexes:
            op.create_index(
                "ix_geo_monitor_batches_schedule_id",
                "geo_monitor_batches",
                ["schedule_id"],
            )
        if "trigger_source" not in batch_cols:
            op.add_column(
                "geo_monitor_batches",
                sa.Column("trigger_source", sa.String(24), nullable=False, server_default="manual"),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "geo_monitor_batches" in existing_tables:
        batch_cols = {col["name"] for col in inspector.get_columns("geo_monitor_batches")}
        batch_indexes = {idx["name"] for idx in inspector.get_indexes("geo_monitor_batches")}
        batch_fks = {fk["name"] for fk in inspector.get_foreign_keys("geo_monitor_batches") if fk.get("name")}

        if "trigger_source" in batch_cols:
            op.drop_column("geo_monitor_batches", "trigger_source")
        if "ix_geo_monitor_batches_schedule_id" in batch_indexes:
            op.drop_index("ix_geo_monitor_batches_schedule_id", table_name="geo_monitor_batches")
        if bind.dialect.name != "sqlite" and "fk_geo_monitor_batches_schedule_id" in batch_fks:
            op.drop_constraint(
                "fk_geo_monitor_batches_schedule_id",
                "geo_monitor_batches",
                type_="foreignkey",
            )
        if "schedule_id" in batch_cols:
            op.drop_column("geo_monitor_batches", "schedule_id")

    if "geo_monitor_schedules" in existing_tables:
        schedule_indexes = {idx["name"] for idx in inspector.get_indexes("geo_monitor_schedules")}
        if "ix_geo_schedules_due" in schedule_indexes:
            op.drop_index("ix_geo_schedules_due", table_name="geo_monitor_schedules")
        if "ix_geo_schedules_org_project" in schedule_indexes:
            op.drop_index("ix_geo_schedules_org_project", table_name="geo_monitor_schedules")
        op.drop_table("geo_monitor_schedules")
