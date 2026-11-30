"""add governance tables and resource_studio_version governance fields

Revision ID: 20260717_0020
Revises: 20260708_0019
Create Date: 2026-07-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260717_0020"
down_revision: str | Sequence[str] | None = "20260708_0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── ResourceStudioVersion governance fields ──
    # Rename status -> generation_status
    op.alter_column(
        "resource_studio_versions",
        "status",
        new_column_name="generation_status",
        existing_type=sa.String(32),
        existing_nullable=False,
        existing_server_default=sa.text("'ready'::character varying"),
    )
    # Change default for new column
    op.alter_column(
        "resource_studio_versions",
        "generation_status",
        server_default=sa.text("'generating'::character varying"),
    )

    # Add governance_status
    op.add_column(
        "resource_studio_versions",
        sa.Column(
            "governance_status",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'draft'::character varying"),
            comment="治理状态: draft, review_pending, revision_required, council_pending, active, critic_unavailable, governance_blocked",
        ),
    )

    # Add parent_version_id (self-referencing FK)
    op.add_column(
        "resource_studio_versions",
        sa.Column(
            "parent_version_id",
            postgresql.UUID(),
            sa.ForeignKey("resource_studio_versions.id", ondelete="SET NULL"),
            nullable=True,
            comment="父版本 ID，用于版本血缘追溯",
        ),
    )

    # Add content_hash
    op.add_column(
        "resource_studio_versions",
        sa.Column(
            "content_hash",
            sa.String(64),
            nullable=True,
            comment="规范化 resource_type + content + citations 的 SHA-256 哈希",
        ),
    )

    # Add review_input_snapshot
    op.add_column(
        "resource_studio_versions",
        sa.Column(
            "review_input_snapshot",
            postgresql.JSONB(),
            nullable=True,
            comment="生成时的完整审阅输入快照",
        ),
    )

    # Add review_input_snapshot_hash
    op.add_column(
        "resource_studio_versions",
        sa.Column(
            "review_input_snapshot_hash",
            sa.String(64),
            nullable=True,
            comment="review_input_snapshot 的 SHA-256 哈希",
        ),
    )

    # Add governance_review_id (FK to governance_reviews, created below)
    op.add_column(
        "resource_studio_versions",
        sa.Column(
            "governance_review_id",
            postgresql.UUID(),
            nullable=True,
            comment="最新完成或当前关联的 GovernanceReview 的 ID",
        ),
    )

    # Add revision_number
    op.add_column(
        "resource_studio_versions",
        sa.Column(
            "revision_number",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="治理修订次数，从 0 开始",
        ),
    )

    # Add check constraints
    op.create_check_constraint(
        "ck_studio_generation_status_valid",
        "resource_studio_versions",
        "generation_status IN ('generating', 'ready', 'failed', 'deleted')",
    )
    op.create_check_constraint(
        "ck_studio_governance_status_valid",
        "resource_studio_versions",
        "governance_status IN ('draft', 'review_pending', 'revision_required', 'council_pending', 'active', 'critic_unavailable', 'governance_blocked')",
    )

    # ── AgentRun status check constraint update ──
    # We'll add the new status values via an ALTER TYPE approach
    # PostgreSQL: drop and recreate the enum check or use ALTER TYPE
    # Since the column uses a SQLAlchemy Enum type, we need to add the new values
    op.execute("ALTER TYPE agent_run_status ADD VALUE IF NOT EXISTS 'waiting_for_governance'")
    op.execute("ALTER TYPE agent_run_status ADD VALUE IF NOT EXISTS 'governing'")

    # ── AgentTask idempotency_key ──
    op.add_column(
        "agent_tasks",
        sa.Column(
            "idempotency_key",
            sa.String(255),
            nullable=True,
            unique=True,
            comment="唯一幂等键，格式: {run_id}:{resource_version_id}:{stage}:{attempt}:{perspective}",
        ),
    )
    op.create_index(
        op.f("ix_agent_tasks_idempotency_key"),
        "agent_tasks",
        ["idempotency_key"],
        unique=True,
    )

    # ── GovernanceReview table ──
    op.create_table(
        "governance_reviews",
        sa.Column("id", postgresql.UUID(), nullable=False),
        sa.Column(
            "resource_version_id",
            postgresql.UUID(),
            sa.ForeignKey("resource_studio_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "agent_run_id",
            postgresql.UUID(),
            sa.ForeignKey("agent_runs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "council_task_id",
            postgresql.UUID(),
            sa.ForeignKey("agent_tasks.id", ondelete="SET NULL"),
            nullable=True,
            unique=True,
        ),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "status",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'pending'::character varying"),
        ),
        sa.Column("failure_level", sa.String(32), nullable=True),
        sa.Column("findings", postgresql.JSONB(), nullable=True),
        sa.Column("revision_decision", sa.String(32), nullable=True),
        sa.Column("council_decision", postgresql.JSONB(), nullable=True),
        sa.Column("reviewed_content_hash", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "resource_version_id", "attempt",
            name="uq_governance_review_version_attempt",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'evaluating', 'passed', 'revision_required', 'council_pending', 'blocked', 'unavailable')",
            name="ck_governance_review_status_valid",
        ),
        sa.CheckConstraint(
            "failure_level IN (NULL, 'minor', 'moderate', 'critical')",
            name="ck_governance_review_failure_level_valid",
        ),
        sa.CheckConstraint(
            "revision_decision IN (NULL, 'pass', 'owner_revision', 'partial_regenerate', 'needs_council', 'block')",
            name="ck_governance_review_decision_valid",
        ),
    )

    # ── GovernanceReviewTask table ──
    op.create_table(
        "governance_review_tasks",
        sa.Column(
            "review_id",
            postgresql.UUID(),
            sa.ForeignKey("governance_reviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            postgresql.UUID(),
            sa.ForeignKey("agent_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "role",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'critic'::character varying"),
        ),
        sa.Column("perspective", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("review_id", "task_id"),
        sa.UniqueConstraint(
            "review_id", "perspective",
            name="uq_governance_review_task_perspective",
        ),
        sa.CheckConstraint(
            "perspective IN ('fact_consistency', 'resource_usability')",
            name="ck_governance_review_task_perspective_valid",
        ),
    )

    # ── Add FK for governance_review_id after governance_reviews table exists ──
    op.create_foreign_key(
        "fk_resource_studio_versions_governance_review_id",
        "resource_studio_versions",
        "governance_reviews",
        ["governance_review_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # ── Migrate existing ready versions to active governance_status ──
    op.execute(
        "UPDATE resource_studio_versions "
        "SET governance_status = 'active' "
        "WHERE generation_status = 'ready'"
    )


def downgrade() -> None:
    # Remove FK first
    op.drop_constraint(
        "fk_resource_studio_versions_governance_review_id",
        "resource_studio_versions",
        type_="foreignkey",
    )

    # Drop tables
    op.drop_table("governance_review_tasks")
    op.drop_table("governance_reviews")

    # Drop indices and columns for agent_tasks
    op.drop_index(
        op.f("ix_agent_tasks_idempotency_key"),
        table_name="agent_tasks",
    )
    op.drop_column("agent_tasks", "idempotency_key")

    # Drop governance columns from resource_studio_versions
    op.drop_column("resource_studio_versions", "revision_number")
    op.drop_column("resource_studio_versions", "governance_review_id")
    op.drop_column("resource_studio_versions", "review_input_snapshot_hash")
    op.drop_column("resource_studio_versions", "review_input_snapshot")
    op.drop_column("resource_studio_versions", "content_hash")
    op.drop_column("resource_studio_versions", "parent_version_id")
    op.drop_column("resource_studio_versions", "governance_status")

    # Rename generation_status back to status
    op.alter_column(
        "resource_studio_versions",
        "generation_status",
        new_column_name="status",
        existing_type=sa.String(32),
        existing_nullable=False,
        existing_server_default=sa.text("'generating'::character varying"),
    )
    op.alter_column(
        "resource_studio_versions",
        "status",
        server_default=sa.text("'ready'::character varying"),
    )
