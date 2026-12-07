"""Add geo_question_clusters, additive question governance columns, composite indexes, and lossless backfill.

Revision ID: 20261205_0004
Revises: 20261205_0003
Create Date: 2026-12-05
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

from backend.app.core.database import JSONType
from backend.app.modules.geo_monitor.normalizer import analyze_question_text

revision = "20261205_0004"
down_revision = "20261205_0003"
branch_labels = None
depends_on = None


def _ensure_index(inspector, table_name: str, index_name: str, columns: list[str]) -> None:
    existing = {idx["name"] for idx in inspector.get_indexes(table_name)}
    if index_name not in existing:
        op.create_index(index_name, table_name, columns, unique=False)


def _as_str_list(val) -> list[str]:
    if isinstance(val, list):
        return [str(x) for x in val if x]
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return [str(x) for x in parsed if x]
        except Exception:
            return []
    return []


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    is_pg = bind.dialect.name == "postgresql"
    empty_list_default = sa.text("'[]'::jsonb") if is_pg else sa.text("'[]'")
    now_default = sa.text("CURRENT_TIMESTAMP")

    # 1. Create geo_question_clusters if missing
    if "geo_question_clusters" not in tables:
        op.create_table(
            "geo_question_clusters",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("org_id", sa.String(36), sa.ForeignKey("sys_organizations.id"), nullable=False),
            sa.Column("project_id", sa.String(36), sa.ForeignKey("geo_projects.id"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("service_line", sa.String(64), nullable=False, server_default=""),
            sa.Column("intent", sa.String(64), nullable=False, server_default="品类与城市找院"),
            sa.Column("canonical_question_id", sa.String(36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
        )
        op.create_index("ix_geo_clusters_org_project", "geo_question_clusters", ["org_id", "project_id"])

    # 2. Additive governance columns on geo_questions
    if "geo_questions" in tables:
        q_cols = {col["name"] for col in inspector.get_columns("geo_questions")}
        if "pool" not in q_cols:
            op.add_column(
                "geo_questions",
                sa.Column("pool", sa.String(24), nullable=False, server_default="candidate"),
            )
        if "query_type" not in q_cols:
            op.add_column(
                "geo_questions",
                sa.Column("query_type", sa.String(24), nullable=False, server_default="generic"),
            )
        if "cluster_id" not in q_cols:
            op.add_column(
                "geo_questions",
                sa.Column("cluster_id", sa.String(36), nullable=True),
            )
            if is_pg:
                op.create_foreign_key(
                    "fk_geo_questions_cluster_id",
                    "geo_questions",
                    "geo_question_clusters",
                    ["cluster_id"],
                    ["id"],
                )
        if "is_canonical" not in q_cols:
            op.add_column(
                "geo_questions",
                sa.Column("is_canonical", sa.Boolean(), nullable=False, server_default=sa.true()),
            )
        if "normalized_stem" not in q_cols:
            op.add_column(
                "geo_questions",
                sa.Column("normalized_stem", sa.String(160), nullable=False, server_default=""),
            )
        if "source_batch" not in q_cols:
            op.add_column(
                "geo_questions",
                sa.Column("source_batch", sa.String(80), nullable=False, server_default=""),
            )
        if "origin_text" not in q_cols:
            op.add_column(
                "geo_questions",
                sa.Column("origin_text", sa.String(300), nullable=False, server_default=""),
            )
        if "updated_at" not in q_cols:
            op.add_column(
                "geo_questions",
                sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
            )

        inspector = sa.inspect(bind)
        _ensure_index(
            inspector,
            "geo_questions",
            "ix_geo_questions_scope",
            ["org_id", "project_id", "is_active", "pool", "service_line", "intent"],
        )
        _ensure_index(
            inspector,
            "geo_questions",
            "ix_geo_questions_stem",
            ["org_id", "project_id", "normalized_stem"],
        )
        _ensure_index(
            inspector,
            "geo_questions",
            "ix_geo_questions_cluster",
            ["org_id", "project_id", "cluster_id"],
        )
        _ensure_index(
            inspector,
            "geo_questions",
            "ix_geo_questions_batch",
            ["org_id", "project_id", "source_batch"],
        )

        # Lossless backfill for existing questions (zero deletes, zero observation edits)
        proj_rows = bind.execute(
            sa.text(
                "SELECT id, city, brand_name, clinic_name, brand_aliases, doctor_names, competitors "
                "FROM geo_projects"
            )
        ).mappings().all()
        proj_map = {row["id"]: dict(row) for row in proj_rows}

        q_rows = bind.execute(
            sa.text(
                "SELECT id, project_id, text, service_line, intent, priority, is_active, "
                "normalized_stem, created_at FROM geo_questions"
            )
        ).mappings().all()
        now_utc = datetime.now(timezone.utc)
        for row in q_rows:
            if (row["normalized_stem"] or "").strip():
                continue
            proj = proj_map.get(row["project_id"], {})
            info = analyze_question_text(
                row["text"] or "",
                project_city=proj.get("city") or "",
                brand_name=proj.get("brand_name") or "",
                clinic_name=proj.get("clinic_name") or "",
                brand_aliases=_as_str_list(proj.get("brand_aliases")),
                doctor_names=_as_str_list(proj.get("doctor_names")),
                competitors=_as_str_list(proj.get("competitors")),
                explicit_service_line=row["service_line"] or None,
                explicit_intent=row["intent"] or None,
                explicit_priority=row["priority"] or None,
            )
            if not row["is_active"]:
                pool = "archived"
            elif (row["priority"] or "") == "high" and info.query_type not in ("cross_city", "noise"):
                pool = "benchmark"
            else:
                pool = "candidate"

            bind.execute(
                sa.text(
                    "UPDATE geo_questions "
                    "SET pool = :pool, query_type = :qtype, normalized_stem = :stem, "
                    "    is_canonical = :is_can, updated_at = :upd "
                    "WHERE id = :qid"
                ),
                {
                    "pool": pool,
                    "qtype": info.query_type,
                    "stem": info.normalized_stem,
                    "is_can": True,
                    "upd": row["created_at"] or now_utc,
                    "qid": row["id"],
                },
            )

    # 3. Additive source_batches column on geo_monitor_schedules
    if "geo_monitor_schedules" in tables:
        s_cols = {col["name"] for col in inspector.get_columns("geo_monitor_schedules")}
        if "source_batches" not in s_cols:
            op.add_column(
                "geo_monitor_schedules",
                sa.Column("source_batches", JSONType, nullable=False, server_default=empty_list_default),
            )

    # 4. Composite performance indexes on geo_observations
    if "geo_observations" in tables:
        inspector = sa.inspect(bind)
        _ensure_index(
            inspector,
            "geo_observations",
            "ix_geo_obs_question_platform_latest",
            ["org_id", "question_id", "platform", "created_at"],
        )
        _ensure_index(
            inspector,
            "geo_observations",
            "ix_geo_obs_batch_status_error",
            ["org_id", "batch_id", "status", "platform", "error_code"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    is_pg = bind.dialect.name == "postgresql"

    if "geo_observations" in tables:
        existing_idx = {idx["name"] for idx in inspector.get_indexes("geo_observations")}
        for idx_name in ("ix_geo_obs_batch_status_error", "ix_geo_obs_question_platform_latest"):
            if idx_name in existing_idx:
                op.drop_index(idx_name, table_name="geo_observations")

    if "geo_monitor_schedules" in tables:
        s_cols = {col["name"] for col in inspector.get_columns("geo_monitor_schedules")}
        if "source_batches" in s_cols:
            op.drop_column("geo_monitor_schedules", "source_batches")

    if "geo_questions" in tables:
        existing_idx = {idx["name"] for idx in inspector.get_indexes("geo_questions")}
        for idx_name in (
            "ix_geo_questions_batch",
            "ix_geo_questions_cluster",
            "ix_geo_questions_stem",
            "ix_geo_questions_scope",
        ):
            if idx_name in existing_idx:
                op.drop_index(idx_name, table_name="geo_questions")
        if is_pg:
            fks = {fk["name"] for fk in inspector.get_foreign_keys("geo_questions")}
            if "fk_geo_questions_cluster_id" in fks:
                op.drop_constraint("fk_geo_questions_cluster_id", "geo_questions", type_="foreignkey")
        q_cols = {col["name"] for col in inspector.get_columns("geo_questions")}
        for col_name in (
            "updated_at",
            "origin_text",
            "source_batch",
            "normalized_stem",
            "is_canonical",
            "cluster_id",
            "query_type",
            "pool",
        ):
            if col_name in q_cols:
                op.drop_column("geo_questions", col_name)

    if "geo_question_clusters" in tables:
        op.drop_table("geo_question_clusters")
