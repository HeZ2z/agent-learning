"""add upload batch and file item tables

Revision ID: 20260708_0018
Revises: 20260708_0017
Create Date: 2026-07-08
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260708_0018"
down_revision: str | Sequence[str] | None = "20260708_0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "upload_batches",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="uploaded"),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["learning_session_id"], ["learning_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_upload_batches_session_status",
        "upload_batches",
        ["learning_session_id", "status"],
    )
    op.create_index(
        op.f("ix_upload_batches_learning_session_id"),
        "upload_batches",
        ["learning_session_id"],
    )

    op.create_table(
        "upload_file_items",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("batch_id", sa.UUID(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="uploaded"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("material_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["upload_batches.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["material_id"], ["materials.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_upload_file_items_batch_status",
        "upload_file_items",
        ["batch_id", "status"],
    )
    op.create_index(
        op.f("ix_upload_file_items_batch_id"),
        "upload_file_items",
        ["batch_id"],
    )
    op.create_index(
        op.f("ix_upload_file_items_material_id"),
        "upload_file_items",
        ["material_id"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_upload_file_items_material_id"), table_name="upload_file_items")
    op.drop_index(op.f("ix_upload_file_items_batch_id"), table_name="upload_file_items")
    op.drop_index("ix_upload_file_items_batch_status", table_name="upload_file_items")
    op.drop_table("upload_file_items")
    op.drop_index(op.f("ix_upload_batches_learning_session_id"), table_name="upload_batches")
    op.drop_index("ix_upload_batches_session_status", table_name="upload_batches")
    op.drop_table("upload_batches")
