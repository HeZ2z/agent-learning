"""add resource studio version feedback

Revision ID: 20260708_0017
Revises: 20260707_0016
Create Date: 2026-07-08
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260708_0017"
down_revision = "20260707_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "resource_studio_version_feedback",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("learning_path_node_id", sa.UUID(), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("resource_studio_version_id", sa.UUID(), nullable=False),
        sa.Column("helpfulness", sa.String(length=32), nullable=True),
        sa.Column("perceived_difficulty", sa.String(length=64), nullable=True),
        sa.Column("quality_issues", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "resource_type IN ('mistake_analysis', 'review_outline', 'flash_cards', 'weakness_list', 'knowledge_structure', 'concept_explanation')",
            name="ck_studio_feedback_resource_type_valid",
        ),
        sa.ForeignKeyConstraint(["learning_path_node_id"], ["learning_path_nodes.id"], name=op.f("fk_resource_studio_version_feedback_learning_path_node_id_learning_path_nodes"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["learning_session_id"], ["learning_sessions.id"], name=op.f("fk_resource_studio_version_feedback_learning_session_id_learning_sessions"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resource_studio_version_id"], ["resource_studio_versions.id"], name=op.f("fk_resource_studio_version_feedback_resource_studio_version_id_resource_studio_versions"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resource_studio_version_feedback")),
        sa.UniqueConstraint("learning_session_id", "resource_studio_version_id", name="uq_studio_version_feedback_session_version"),
    )
    op.create_index(op.f("ix_resource_studio_version_feedback_learning_path_node_id"), "resource_studio_version_feedback", ["learning_path_node_id"])
    op.create_index(op.f("ix_resource_studio_version_feedback_learning_session_id"), "resource_studio_version_feedback", ["learning_session_id"])
    op.create_index(op.f("ix_resource_studio_version_feedback_resource_studio_version_id"), "resource_studio_version_feedback", ["resource_studio_version_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_resource_studio_version_feedback_resource_studio_version_id"), table_name="resource_studio_version_feedback")
    op.drop_index(op.f("ix_resource_studio_version_feedback_learning_session_id"), table_name="resource_studio_version_feedback")
    op.drop_index(op.f("ix_resource_studio_version_feedback_learning_path_node_id"), table_name="resource_studio_version_feedback")
    op.drop_table("resource_studio_version_feedback")
