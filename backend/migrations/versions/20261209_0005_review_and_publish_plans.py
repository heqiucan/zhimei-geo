"""Review comments and publish plans.

Revision ID: 20261209_0005
Revises: 20261205_0004
Create Date: 2026-12-08
"""
from alembic import op

from backend.app.core.models import GeoPublishPlan, GeoReviewComment

revision = "20261209_0005"
down_revision = "20261205_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    # checkfirst: revision 0001 and the dev bootstrap both use create_all, so these may already exist.
    GeoReviewComment.__table__.create(bind=bind, checkfirst=True)
    GeoPublishPlan.__table__.create(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    GeoPublishPlan.__table__.drop(bind=bind, checkfirst=True)
    GeoReviewComment.__table__.drop(bind=bind, checkfirst=True)
