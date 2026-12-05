"""Add additive rank, official citation, and matched fact columns to geo_observations.

Revision ID: 20261205_0003
Revises: 20261204_0002
Create Date: 2026-12-05
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from backend.app.core.database import JSONType

revision = "20261205_0003"
down_revision = "20261204_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "geo_observations" not in set(inspector.get_table_names()):
        return

    existing_cols = {col["name"] for col in inspector.get_columns("geo_observations")}
    is_pg = bind.dialect.name == "postgresql"
    empty_dict_default = sa.text("'{}'::jsonb") if is_pg else sa.text("'{}'")
    empty_list_default = sa.text("'[]'::jsonb") if is_pg else sa.text("'[]'")

    if "official_cited" not in existing_cols:
        op.add_column(
            "geo_observations",
            sa.Column("official_cited", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if "brand_rank" not in existing_cols:
        op.add_column(
            "geo_observations",
            sa.Column("brand_rank", sa.Integer(), nullable=True),
        )
    if "competitor_ranks" not in existing_cols:
        op.add_column(
            "geo_observations",
            sa.Column("competitor_ranks", JSONType, nullable=False, server_default=empty_dict_default),
        )
    if "matched_fact_ids" not in existing_cols:
        op.add_column(
            "geo_observations",
            sa.Column("matched_fact_ids", JSONType, nullable=False, server_default=empty_list_default),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "geo_observations" not in set(inspector.get_table_names()):
        return

    existing_cols = {col["name"] for col in inspector.get_columns("geo_observations")}
    for col_name in ("matched_fact_ids", "competitor_ranks", "brand_rank", "official_cited"):
        if col_name in existing_cols:
            op.drop_column("geo_observations", col_name)
