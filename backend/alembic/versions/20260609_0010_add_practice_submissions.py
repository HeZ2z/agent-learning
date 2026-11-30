"""add practice_submissions table and best_score column

Revision ID: 20260609_0010
Revises: 20260607_0009
Create Date: 2026-06-09 00:00:00.000000

Adds:
- practice_submissions table with status, score, breakdown, and task tracking
- best_score INTEGER column to learning_path_nodes (nullable, for cached best practice score)
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260609_0010"
down_revision: str | Sequence[str] | None = "20260607_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── practice_submissions ──
    op.create_table(
        "practice_submissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("learning_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("learning_sessions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("learning_path_node_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("learning_path_nodes.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="running"),
        sa.Column("total_score", sa.Integer(), nullable=True),
        sa.Column("breakdown", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "submitted_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("completion_mode_at_submission", sa.String(32), nullable=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("async_tasks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # ── learning_path_nodes: add completion_mode, track, best_score ──
    op.add_column(
        "learning_path_nodes",
        sa.Column("completion_mode", sa.String(32), nullable=False, server_default="mainline"),
    )
    op.add_column(
        "learning_path_nodes",
        sa.Column("track", sa.String(32), nullable=False, server_default="mainline"),
    )
    op.add_column(
        "learning_path_nodes",
        sa.Column("best_score", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    # Drop learning_path_nodes columns
    op.drop_column("learning_path_nodes", "best_score")
    op.drop_column("learning_path_nodes", "track")
    op.drop_column("learning_path_nodes", "completion_mode")

    # Drop practice_submissions table
    op.drop_table("practice_submissions")
