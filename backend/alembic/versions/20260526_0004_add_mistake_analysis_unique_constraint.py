"""add partial unique index on resource_items for mistake_analysis

Revision ID: 20260526_0004
Revises: 20260525_0003
Create Date: 2026-05-26 00:00:00.000000

Ensures at most one mistake_analysis per learning pack at the database level.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260526_0004"
down_revision: str | Sequence[str] | None = "20260525_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_resource_items_pack_mistake_analysis",
        "resource_items",
        ["learning_pack_id"],
        unique=True,
        postgresql_where="type = 'mistake_analysis'",
    )


def downgrade() -> None:
    op.drop_index(
        "uq_resource_items_pack_mistake_analysis",
        table_name="resource_items",
        postgresql_where="type = 'mistake_analysis'",
    )
