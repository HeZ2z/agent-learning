"""add node conversation turns

Revision ID: 20260707_0016
Revises: 20260707_0015
Create Date: 2026-07-07 20:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260707_0016"
down_revision: str | Sequence[str] | None = "20260707_0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "node_conversation_turns",
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("learning_path_node_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("user_message", sa.Text(), nullable=False),
        sa.Column("assistant_content", sa.Text(), nullable=False),
        sa.Column("answer_status", sa.String(length=32), nullable=True),
        sa.Column("finish_reason", sa.String(length=64), nullable=True),
        sa.Column("stop_requested", sa.Boolean(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("persisted", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["node_conversations.id"], name=op.f("fk_node_conversation_turns_conversation_id_node_conversations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["learning_path_node_id"], ["learning_path_nodes.id"], name=op.f("fk_node_conversation_turns_learning_path_node_id_learning_path_nodes"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["learning_session_id"], ["learning_sessions.id"], name=op.f("fk_node_conversation_turns_learning_session_id_learning_sessions"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_node_conversation_turns")),
    )
    op.create_index("ix_node_conversation_turns_conversation_status", "node_conversation_turns", ["conversation_id", "status"])
    op.create_index(op.f("ix_node_conversation_turns_conversation_id"), "node_conversation_turns", ["conversation_id"])
    op.create_index(op.f("ix_node_conversation_turns_learning_path_node_id"), "node_conversation_turns", ["learning_path_node_id"])
    op.create_index(op.f("ix_node_conversation_turns_learning_session_id"), "node_conversation_turns", ["learning_session_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_node_conversation_turns_learning_session_id"), table_name="node_conversation_turns")
    op.drop_index(op.f("ix_node_conversation_turns_learning_path_node_id"), table_name="node_conversation_turns")
    op.drop_index(op.f("ix_node_conversation_turns_conversation_id"), table_name="node_conversation_turns")
    op.drop_index("ix_node_conversation_turns_conversation_status", table_name="node_conversation_turns")
    op.drop_table("node_conversation_turns")
