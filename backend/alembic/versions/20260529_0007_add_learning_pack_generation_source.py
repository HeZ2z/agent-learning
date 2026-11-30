"""add generation_source and fallback_reason to learning_packs

Revision ID: 20260529_0007
Revises: 20260528_0006
Create Date: 2026-05-29 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260529_0007"
down_revision: str | Sequence[str] | None = "20260528_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "learning_packs",
        sa.Column("generation_source", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "learning_packs",
        sa.Column("fallback_reason", sa.String(length=64), nullable=True),
    )
    op.execute(
        "UPDATE learning_packs "
        "SET generation_source = 'static' "
        "WHERE generation_source IS NULL"
    )
    op.alter_column("learning_packs", "generation_source", nullable=False)
    op.create_check_constraint(
        "ck_learning_packs_generation_source",
        "learning_packs",
        "generation_source IN ('static', 'llm')",
    )
    op.create_check_constraint(
        "ck_learning_packs_fallback_reason",
        "learning_packs",
        "fallback_reason IS NULL "
        "OR fallback_reason IN ('llm_generation_failed', 'llm_output_invalid')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_learning_packs_fallback_reason",
        "learning_packs",
        type_="check",
    )
    op.drop_constraint(
        "ck_learning_packs_generation_source",
        "learning_packs",
        type_="check",
    )
    op.drop_column("learning_packs", "fallback_reason")
    op.drop_column("learning_packs", "generation_source")
