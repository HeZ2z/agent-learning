"""add learning source vector index tables

Revision ID: 20260706_0013
Revises: 20260627_0012
Create Date: 2026-07-06 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20260706_0013"
down_revision: str | Sequence[str] | None = "20260627_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class Vector(sa.types.UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kw: object) -> str:
        return "vector(1536)"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "learning_source_segments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("source_kind", sa.String(length=64), nullable=False),
        sa.Column("source_id", sa.String(length=255), nullable=False),
        sa.Column("segment_id", sa.String(length=320), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("module", sa.String(length=128), nullable=True),
        sa.Column("knowledge_node_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.UniqueConstraint("segment_id", name="uq_learning_source_segments_segment_id"),
    )
    op.create_index(
        "ix_learning_source_segments_content_hash",
        "learning_source_segments",
        ["content_hash"],
    )
    op.create_index(
        "ix_learning_source_segments_kind_module",
        "learning_source_segments",
        ["source_kind", "module"],
    )
    op.create_index("ix_learning_source_segments_module", "learning_source_segments", ["module"])
    op.create_index("ix_learning_source_segments_source_id", "learning_source_segments", ["source_id"])
    op.create_index("ix_learning_source_segments_source_kind", "learning_source_segments", ["source_kind"])

    op.create_table(
        "learning_source_embeddings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column(
            "source_segment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("learning_source_segments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("embedding", Vector(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "source_segment_id",
            "provider",
            "model",
            name="uq_learning_source_embeddings_segment_provider_model",
        ),
    )
    op.create_index(
        "ix_learning_source_embeddings_source_segment_id",
        "learning_source_embeddings",
        ["source_segment_id"],
    )
    op.create_index("ix_learning_source_embeddings_status", "learning_source_embeddings", ["status"])


def downgrade() -> None:
    op.drop_index("ix_learning_source_embeddings_status", table_name="learning_source_embeddings")
    op.drop_index(
        "ix_learning_source_embeddings_source_segment_id",
        table_name="learning_source_embeddings",
    )
    op.drop_table("learning_source_embeddings")
    op.drop_index("ix_learning_source_segments_source_kind", table_name="learning_source_segments")
    op.drop_index("ix_learning_source_segments_source_id", table_name="learning_source_segments")
    op.drop_index("ix_learning_source_segments_module", table_name="learning_source_segments")
    op.drop_index("ix_learning_source_segments_kind_module", table_name="learning_source_segments")
    op.drop_index("ix_learning_source_segments_content_hash", table_name="learning_source_segments")
    op.drop_table("learning_source_segments")
