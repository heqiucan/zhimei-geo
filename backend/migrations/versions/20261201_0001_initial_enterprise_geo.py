"""Initial enterprise medical-aesthetics GEO schema.

Revision ID: 20261201_0001
Revises:
Create Date: 2026-12-01
"""
from alembic import op

from backend.app.core.database import Base
from backend.app.core import models  # noqa: F401

revision = "20261201_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
