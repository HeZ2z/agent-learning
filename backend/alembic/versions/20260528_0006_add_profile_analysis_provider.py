"""add analysis_provider to student_profiles

Revision ID: 20260528_0006
Revises: 20260527_0005
Create Date: 2026-05-28 00:00:00.000000

Adds analysis_provider column to student_profiles to track how each
profile version was created (rule_based, llm, or llm_fallback_rule_based).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260528_0006"
down_revision: str | Sequence[str] | None = "20260527_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "student_profiles",
        sa.Column("analysis_provider", sa.String(length=32), nullable=True),
    )
    op.execute(
        "UPDATE student_profiles "
        "SET analysis_provider = 'rule_based' "
        "WHERE analysis_provider IS NULL"
    )
    op.alter_column("student_profiles", "analysis_provider", nullable=False)
    op.create_check_constraint(
        "ck_analysis_provider",
        "student_profiles",
        "analysis_provider IN ('rule_based', 'llm', 'llm_fallback_rule_based')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_analysis_provider",
        "student_profiles",
        type_="check",
    )
    op.drop_column("student_profiles", "analysis_provider")
