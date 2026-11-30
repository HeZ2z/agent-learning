"""add agent_run_id to resource_studio_versions

Revision ID: 20260708_0019
Revises: 20260708_0018
Create Date: 2026-07-08
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260708_0019"
down_revision: str | Sequence[str] | None = "20260708_0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "resource_studio_versions",
        sa.Column(
            "agent_run_id",
            postgresql.UUID(),
            sa.ForeignKey("agent_runs.id", ondelete="SET NULL"),
            nullable=True,
            comment="关联的 AgentRun ID（异步生成时设置，同步生成为 None）",
        ),
    )
    op.create_index(
        op.f("ix_resource_studio_versions_agent_run_id"),
        "resource_studio_versions",
        ["agent_run_id"],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_resource_studio_versions_agent_run_id"),
        table_name="resource_studio_versions",
    )
    op.drop_column("resource_studio_versions", "agent_run_id")
