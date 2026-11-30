"""add code lab style hint fields

Revision ID: 20260522_0002
Revises: 20260517_0001
Create Date: 2026-05-22 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260522_0002"
down_revision: str | Sequence[str] | None = "20260517_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add separate style-hint persistence for profiles and code submissions."""
    op.add_column(
        "student_profiles",
        sa.Column(
            "style_hint_stats",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text('\'{"ITERATIVE_NOT_EXPECTED": 0}\'::jsonb'),
            nullable=False,
        ),
    )
    op.add_column(
        "code_lab_submissions",
        sa.Column(
            "style_hints",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.execute(
        """
        UPDATE student_profiles
        SET style_hint_stats = jsonb_set(
                style_hint_stats,
                '{ITERATIVE_NOT_EXPECTED}',
                COALESCE(error_mode_stats->'ITERATIVE_NOT_EXPECTED', '0'::jsonb),
                true
                               ),
            error_mode_stats = error_mode_stats - 'ITERATIVE_NOT_EXPECTED'
        WHERE error_mode_stats ? 'ITERATIVE_NOT_EXPECTED'
        """
    )
    op.alter_column("student_profiles", "style_hint_stats", server_default=None)
    op.alter_column("code_lab_submissions", "style_hints", server_default=None)


def downgrade() -> None:
    """Remove separate style-hint persistence."""
    op.execute(
        """
        UPDATE student_profiles
        SET error_mode_stats = jsonb_set(
                error_mode_stats,
                '{ITERATIVE_NOT_EXPECTED}',
                COALESCE(style_hint_stats->'ITERATIVE_NOT_EXPECTED', '0'::jsonb),
                true
                               )
        WHERE style_hint_stats ? 'ITERATIVE_NOT_EXPECTED'
        """
    )
    op.drop_column("code_lab_submissions", "style_hints")
    op.drop_column("student_profiles", "style_hint_stats")
