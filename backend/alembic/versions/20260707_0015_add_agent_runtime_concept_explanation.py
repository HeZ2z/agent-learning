"""add agent runtime and concept explanation

Revision ID: 20260707_0015
Revises: 20260707_0014
Create Date: 2026-07-07 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20260707_0015"
down_revision: str | Sequence[str] | None = "20260707_0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


node_conversation_message_role = postgresql.ENUM(
    "user",
    "assistant",
    "system",
    name="node_conversation_message_role",
    create_type=False,
)
node_conversation_message_status = postgresql.ENUM(
    "created",
    "streaming",
    "completed",
    "stopped",
    "failed",
    name="node_conversation_message_status",
    create_type=False,
)
agent_run_trigger_type = postgresql.ENUM(
    "conversation_turn",
    "system_action",
    name="agent_run_trigger_type",
    create_type=False,
)
agent_run_intent = postgresql.ENUM(
    "answer_only",
    "produce_artifact",
    "propose_change",
    "apply_change",
    name="agent_run_intent",
    create_type=False,
)
agent_run_mutation_scope = postgresql.ENUM(
    "none",
    "profile",
    "path",
    "learning_pack",
    "resource_studio",
    "material",
    "backflow_signal",
    name="agent_run_mutation_scope",
    create_type=False,
)
agent_run_status = postgresql.ENUM(
    "created",
    "planning",
    "running",
    "waiting_for_user",
    "completed",
    "partial_failed",
    "failed",
    "cancelled",
    "expired",
    name="agent_run_status",
    create_type=False,
)
agent_task_status = postgresql.ENUM(
    "pending_dependencies",
    "queued",
    "running",
    "completed",
    "failed",
    "skipped",
    "cancelled",
    name="agent_task_status",
    create_type=False,
)
agent_task_dependency_policy = postgresql.ENUM(
    "all_success",
    "allow_partial",
    name="agent_task_dependency_policy",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    node_conversation_message_role.create(bind, checkfirst=True)
    node_conversation_message_status.create(bind, checkfirst=True)
    agent_run_trigger_type.create(bind, checkfirst=True)
    agent_run_intent.create(bind, checkfirst=True)
    agent_run_mutation_scope.create(bind, checkfirst=True)
    agent_run_status.create(bind, checkfirst=True)
    agent_task_status.create(bind, checkfirst=True)
    agent_task_dependency_policy.create(bind, checkfirst=True)

    op.execute("ALTER TYPE task_kind ADD VALUE IF NOT EXISTS 'agent_task'")
    op.execute("ALTER TYPE task_status ADD VALUE IF NOT EXISTS 'cancelled'")

    op.add_column("async_tasks", sa.Column("celery_task_id", sa.String(length=255), nullable=True))
    op.add_column("async_tasks", sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("async_tasks", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("async_tasks", sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"))
    op.add_column("async_tasks", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("async_tasks", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f("ix_async_tasks_celery_task_id"), "async_tasks", ["celery_task_id"])
    op.alter_column("async_tasks", "attempts", server_default=None)
    op.alter_column("async_tasks", "max_attempts", server_default=None)

    op.create_table(
        "node_conversations",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("learning_path_node_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["learning_path_node_id"], ["learning_path_nodes.id"], name=op.f("fk_node_conversations_learning_path_node_id_learning_path_nodes"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["learning_session_id"], ["learning_sessions.id"], name=op.f("fk_node_conversations_learning_session_id_learning_sessions"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_node_conversations")),
        sa.UniqueConstraint("learning_session_id", "learning_path_node_id", name="uq_node_conversations_session_node"),
    )
    op.create_index(op.f("ix_node_conversations_learning_path_node_id"), "node_conversations", ["learning_path_node_id"])
    op.create_index(op.f("ix_node_conversations_learning_session_id"), "node_conversations", ["learning_session_id"])

    op.create_table(
        "agent_runs",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("learning_path_node_id", sa.UUID(), nullable=True),
        sa.Column("trigger_type", agent_run_trigger_type, nullable=False),
        sa.Column("trigger_ref_type", sa.String(length=64), nullable=False),
        sa.Column("trigger_ref_id", sa.UUID(), nullable=False),
        sa.Column("action_type", sa.String(length=96), nullable=True),
        sa.Column("run_intent", agent_run_intent, nullable=False),
        sa.Column("mutation_scope", agent_run_mutation_scope, nullable=False),
        sa.Column("mutation_ref_type", sa.String(length=64), nullable=True),
        sa.Column("mutation_ref_id", sa.UUID(), nullable=True),
        sa.Column("capability_set", sa.String(length=64), nullable=False),
        sa.Column("status", agent_run_status, nullable=False),
        sa.Column("wait_reason", sa.String(length=64), nullable=True),
        sa.Column("outcome_type", sa.String(length=64), nullable=True),
        sa.Column("failure_type", sa.String(length=64), nullable=True),
        sa.Column("failure_summary", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["learning_path_node_id"], ["learning_path_nodes.id"], name=op.f("fk_agent_runs_learning_path_node_id_learning_path_nodes"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["learning_session_id"], ["learning_sessions.id"], name=op.f("fk_agent_runs_learning_session_id_learning_sessions"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_runs")),
    )
    op.create_index("ix_agent_runs_mutation_scope", "agent_runs", ["learning_session_id", "mutation_scope", "mutation_ref_type", "mutation_ref_id"])
    op.create_index("ix_agent_runs_session_status", "agent_runs", ["learning_session_id", "status"])
    op.create_index(op.f("ix_agent_runs_learning_path_node_id"), "agent_runs", ["learning_path_node_id"])
    op.create_index(op.f("ix_agent_runs_learning_session_id"), "agent_runs", ["learning_session_id"])

    op.create_table(
        "agent_tasks",
        sa.Column("agent_run_id", sa.UUID(), nullable=False),
        sa.Column("async_task_id", sa.UUID(), nullable=True),
        sa.Column("parent_task_id", sa.UUID(), nullable=True),
        sa.Column("agent_type", sa.String(length=64), nullable=False),
        sa.Column("task_name", sa.String(length=96), nullable=False),
        sa.Column("status", agent_task_status, nullable=False),
        sa.Column("capability_set", sa.String(length=64), nullable=False),
        sa.Column("input", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("output", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("failure_type", sa.String(length=64), nullable=True),
        sa.Column("retry_policy", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"], name=op.f("fk_agent_tasks_agent_run_id_agent_runs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["async_task_id"], ["async_tasks.id"], name=op.f("fk_agent_tasks_async_task_id_async_tasks"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["parent_task_id"], ["agent_tasks.id"], name=op.f("fk_agent_tasks_parent_task_id_agent_tasks"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_tasks")),
    )
    op.create_index("ix_agent_tasks_run_status", "agent_tasks", ["agent_run_id", "status"])
    op.create_index(op.f("ix_agent_tasks_agent_run_id"), "agent_tasks", ["agent_run_id"])
    op.create_index(op.f("ix_agent_tasks_async_task_id"), "agent_tasks", ["async_task_id"])
    op.create_index(op.f("ix_agent_tasks_parent_task_id"), "agent_tasks", ["parent_task_id"])

    op.create_table(
        "node_conversation_messages",
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("learning_path_node_id", sa.UUID(), nullable=False),
        sa.Column("role", node_conversation_message_role, nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", node_conversation_message_status, nullable=False),
        sa.Column("finish_reason", sa.String(length=64), nullable=True),
        sa.Column("agent_run_id", sa.UUID(), nullable=True),
        sa.Column("source_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"], name=op.f("fk_node_conversation_messages_agent_run_id_agent_runs"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["conversation_id"], ["node_conversations.id"], name=op.f("fk_node_conversation_messages_conversation_id_node_conversations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["learning_path_node_id"], ["learning_path_nodes.id"], name=op.f("fk_node_conversation_messages_learning_path_node_id_learning_path_nodes"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["learning_session_id"], ["learning_sessions.id"], name=op.f("fk_node_conversation_messages_learning_session_id_learning_sessions"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_node_conversation_messages")),
    )
    op.create_index("ix_node_conversation_messages_conversation_created", "node_conversation_messages", ["conversation_id", "created_at"])
    op.create_index(op.f("ix_node_conversation_messages_agent_run_id"), "node_conversation_messages", ["agent_run_id"])
    op.create_index(op.f("ix_node_conversation_messages_conversation_id"), "node_conversation_messages", ["conversation_id"])
    op.create_index(op.f("ix_node_conversation_messages_learning_path_node_id"), "node_conversation_messages", ["learning_path_node_id"])
    op.create_index(op.f("ix_node_conversation_messages_learning_session_id"), "node_conversation_messages", ["learning_session_id"])

    op.create_table(
        "agent_task_dependencies",
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("depends_on_task_id", sa.UUID(), nullable=False),
        sa.Column("dependency_policy", agent_task_dependency_policy, nullable=False),
        sa.ForeignKeyConstraint(["depends_on_task_id"], ["agent_tasks.id"], name=op.f("fk_agent_task_dependencies_depends_on_task_id_agent_tasks"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["agent_tasks.id"], name=op.f("fk_agent_task_dependencies_task_id_agent_tasks"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("task_id", "depends_on_task_id", name=op.f("pk_agent_task_dependencies")),
    )

    op.create_table(
        "agent_proposals",
        sa.Column("agent_run_id", sa.UUID(), nullable=False),
        sa.Column("proposal_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("target_ref_type", sa.String(length=64), nullable=True),
        sa.Column("target_ref_id", sa.UUID(), nullable=True),
        sa.Column("proposed_patch", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("evidence_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("risk_level", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"], name=op.f("fk_agent_proposals_agent_run_id_agent_runs"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_proposals")),
    )
    op.create_index("ix_agent_proposals_run_status", "agent_proposals", ["agent_run_id", "status"])
    op.create_index(op.f("ix_agent_proposals_agent_run_id"), "agent_proposals", ["agent_run_id"])

    op.drop_constraint("ck_studio_resource_type_valid", "resource_studio_versions", type_="check")
    op.create_check_constraint(
        "ck_studio_resource_type_valid",
        "resource_studio_versions",
        "resource_type IN ('mistake_analysis', 'review_outline', 'flash_cards', 'weakness_list', 'knowledge_structure', 'concept_explanation')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_studio_resource_type_valid", "resource_studio_versions", type_="check")
    op.create_check_constraint(
        "ck_studio_resource_type_valid",
        "resource_studio_versions",
        "resource_type IN ('mistake_analysis', 'review_outline', 'flash_cards', 'weakness_list', 'knowledge_structure')",
    )

    op.drop_index(op.f("ix_agent_proposals_agent_run_id"), table_name="agent_proposals")
    op.drop_index("ix_agent_proposals_run_status", table_name="agent_proposals")
    op.drop_table("agent_proposals")
    op.drop_table("agent_task_dependencies")
    op.drop_index(op.f("ix_node_conversation_messages_learning_session_id"), table_name="node_conversation_messages")
    op.drop_index(op.f("ix_node_conversation_messages_learning_path_node_id"), table_name="node_conversation_messages")
    op.drop_index(op.f("ix_node_conversation_messages_conversation_id"), table_name="node_conversation_messages")
    op.drop_index(op.f("ix_node_conversation_messages_agent_run_id"), table_name="node_conversation_messages")
    op.drop_index("ix_node_conversation_messages_conversation_created", table_name="node_conversation_messages")
    op.drop_table("node_conversation_messages")
    op.drop_index(op.f("ix_agent_tasks_parent_task_id"), table_name="agent_tasks")
    op.drop_index(op.f("ix_agent_tasks_async_task_id"), table_name="agent_tasks")
    op.drop_index(op.f("ix_agent_tasks_agent_run_id"), table_name="agent_tasks")
    op.drop_index("ix_agent_tasks_run_status", table_name="agent_tasks")
    op.drop_table("agent_tasks")
    op.drop_index(op.f("ix_agent_runs_learning_session_id"), table_name="agent_runs")
    op.drop_index(op.f("ix_agent_runs_learning_path_node_id"), table_name="agent_runs")
    op.drop_index("ix_agent_runs_session_status", table_name="agent_runs")
    op.drop_index("ix_agent_runs_mutation_scope", table_name="agent_runs")
    op.drop_table("agent_runs")
    op.drop_index(op.f("ix_node_conversations_learning_session_id"), table_name="node_conversations")
    op.drop_index(op.f("ix_node_conversations_learning_path_node_id"), table_name="node_conversations")
    op.drop_table("node_conversations")

    op.drop_index(op.f("ix_async_tasks_celery_task_id"), table_name="async_tasks")
    op.drop_column("async_tasks", "completed_at")
    op.drop_column("async_tasks", "started_at")
    op.drop_column("async_tasks", "max_attempts")
    op.drop_column("async_tasks", "attempts")
    op.drop_column("async_tasks", "payload")
    op.drop_column("async_tasks", "celery_task_id")

    bind = op.get_bind()
    agent_task_dependency_policy.drop(bind, checkfirst=True)
    agent_task_status.drop(bind, checkfirst=True)
    agent_run_status.drop(bind, checkfirst=True)
    agent_run_mutation_scope.drop(bind, checkfirst=True)
    agent_run_intent.drop(bind, checkfirst=True)
    agent_run_trigger_type.drop(bind, checkfirst=True)
    node_conversation_message_status.drop(bind, checkfirst=True)
    node_conversation_message_role.drop(bind, checkfirst=True)
