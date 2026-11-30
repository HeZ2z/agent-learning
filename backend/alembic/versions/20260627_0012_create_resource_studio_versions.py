"""create resource_studio_versions table (Resource Studio Phases 1-2)

Revision ID: 20260627_0012
Revises: 20260613_2339
Create Date: 2026-06-27 00:00:00.000000

Adds the resource_studio_versions table for node-level auxiliary resource
versioning, including:
- FK to learning_sessions and learning_path_nodes
- Resource type, version number, status, title
- JSONB content, citations, generation metadata
- Unique constraint on (session, node, type, version)
- Check constraint on resource_type values
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260627_0012"
down_revision: str | Sequence[str] | None = "81146927e252"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "resource_studio_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "learning_session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("learning_sessions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "learning_path_node_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("resource_type", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("status", sa.String(32), nullable=False, server_default=sa.text("'ready'")),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("citations", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("generation_source", sa.String(32), nullable=True),
        sa.Column("generation_input", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "learning_session_id",
            "learning_path_node_id",
            "resource_type",
            "version",
            name="uq_studio_version_unique",
        ),
        sa.CheckConstraint(
            "resource_type IN ('mistake_analysis', 'review_outline', 'flash_cards', 'weakness_list', 'knowledge_structure')",
            name="ck_studio_resource_type_valid",
        ),
    )


def downgrade() -> None:
    op.drop_table("resource_studio_versions")
