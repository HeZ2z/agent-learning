"""add material study tables (materials, segments, QA, agent traces, backflow signals)

Revision ID: 20260607_0009
Revises: 2ad33966a0c8
Create Date: 2026-06-07 00:00:00.000000

Adds tables and columns for the material study (资料研读) feature:
- materials: student-scoped material library
- material_segments: rule-based text segments for retrieval
- material_question_answers: QA history per material
- agent_traces: agent collaboration timeline
- backflow_signals: confirmed backflow signals
- learning_sessions: active_material_id, pending_signals, material_session_context
- student_profiles: signal_decisions
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260607_0009"
down_revision: str | Sequence[str] | None = "dcf0bf953b7b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── materials ──
    op.create_table(
        "materials",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("student_id", sa.String(128), nullable=False, index=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("truncated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("segment_count", sa.Integer(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("summary_status", sa.String(32), nullable=False, server_default="not_generated"),
        sa.Column("summary_provider", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # ── material_segments ──
    op.create_table(
        "material_segments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("material_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("materials.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.UniqueConstraint("material_id", "segment_index", name="uq_material_segments_mat_idx"),
    )

    # ── material_question_answers ──
    op.create_table(
        "material_question_answers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("material_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("materials.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("answer_status", sa.String(32), nullable=False),
        sa.Column("answer_provider", sa.String(32), nullable=True),
        sa.Column("source_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # ── agent_traces ──
    op.create_table(
        "agent_traces",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("learning_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("learning_sessions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("agent", sa.String(32), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("evidence_summary", sa.String(255), nullable=False),
        sa.Column("output_summary", sa.String(255), nullable=False),
        sa.Column("adopted", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("source_material_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_material_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Index("ix_agent_traces_session_created", "learning_session_id", "created_at"),
    )

    # ── backflow_signals ──
    op.create_table(
        "backflow_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("learning_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("learning_sessions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("material_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("signal_type", sa.String(64), nullable=False),
        sa.Column("target", sa.String(128), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("evidence_summary", sa.String(255), nullable=False),
        sa.Column("source_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("source_material_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )

    # ── learning_sessions: new columns ──
    op.add_column(
        "learning_sessions",
        sa.Column("active_material_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "learning_sessions",
        sa.Column(
            "pending_signals",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "learning_sessions",
        sa.Column(
            "material_session_context",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )

    # ── student_profiles: new column ──
    op.add_column(
        "student_profiles",
        sa.Column(
            "signal_decisions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    # Drop student_profiles column
    op.drop_column("student_profiles", "signal_decisions")

    # Drop learning_sessions columns
    op.drop_column("learning_sessions", "material_session_context")
    op.drop_column("learning_sessions", "pending_signals")
    op.drop_column("learning_sessions", "active_material_id")

    # Drop tables
    op.drop_table("backflow_signals")
    op.drop_table("agent_traces")
    op.drop_table("material_question_answers")
    op.drop_table("material_segments")
    op.drop_table("materials")
