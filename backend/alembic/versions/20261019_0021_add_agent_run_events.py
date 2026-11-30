"""add agent_run_events event log

Revision ID: 20261019_0021
Revises: f049c320a637
Create Date: 2026-10-19
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261019_0021"
down_revision: str | Sequence[str] | None = "f049c320a637"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_run_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column(
            "visibility",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'student'::character varying"),
        ),
        sa.Column("status", sa.String(length=32), nullable=True),
        sa.Column(
            "message",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''::text"),
        ),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["agent_run_id"],
            ["agent_runs.id"],
            name="fk_agent_run_events_agent_run_id_agent_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_agent_run_events"),
        sa.UniqueConstraint(
            "agent_run_id",
            "seq",
            name="uq_agent_run_events_run_seq",
        ),
        comment="Agent run 事件日志，前端 SSE 的事实源",
    )
    op.create_index(
        "ix_agent_run_events_run_seq",
        "agent_run_events",
        ["agent_run_id", "seq"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_agent_run_events_run_seq", table_name="agent_run_events")
    op.drop_table("agent_run_events")
