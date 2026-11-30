"""add profiling_submissions table and evidence_refs to student_profiles

Revision ID: 20260527_0005
Revises: 20260526_0004
Create Date: 2026-05-27 00:00:00.000000

Adds the profiling_submissions table for persisting initial profiling evidence,
and an evidence_refs JSONB column to student_profiles for bidirectional
evidence traceability.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "20260527_0005"
down_revision: str | Sequence[str] | None = "20260526_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "profiling_submissions",
        sa.Column("id", pg.UUID(), nullable=False),
        sa.Column("learning_session_id", pg.UUID(), nullable=False),
        sa.Column("student_id", sa.String(128), nullable=False),
        sa.Column("evidence", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("derived_profile_id", pg.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["learning_session_id"], ["learning_sessions.id"],
            name="fk_profiling_submissions_session", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["derived_profile_id"], ["student_profiles.id"],
            name="fk_profiling_submissions_profile", ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_profiling_submissions"),
        sa.UniqueConstraint("learning_session_id", name="uq_profiling_submissions_session"),
    )
    op.create_index(
        "ix_profiling_submissions_learning_session_id",
        "profiling_submissions",
        ["learning_session_id"],
    )
    op.create_index(
        "ix_profiling_submissions_student_id",
        "profiling_submissions",
        ["student_id"],
    )
    op.add_column(
        "student_profiles",
        sa.Column(
            "evidence_refs",
            pg.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("student_profiles", "evidence_refs")
    op.drop_constraint("uq_profiling_submissions_session", "profiling_submissions", type_="unique")
    op.drop_index("ix_profiling_submissions_student_id", table_name="profiling_submissions")
    op.drop_index("ix_profiling_submissions_learning_session_id", table_name="profiling_submissions")
    op.drop_table("profiling_submissions")
