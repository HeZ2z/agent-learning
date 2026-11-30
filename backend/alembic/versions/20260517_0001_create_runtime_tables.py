"""create runtime tables

Revision ID: 20260517_0001
Revises:
Create Date: 2026-05-17 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# 迁移标识
revision: str = "20260517_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# ── PostgreSQL 枚举类型定义（create_type=False 由本迁移手动管理） ──

learning_session_state = postgresql.ENUM(
    "IDLE",
    "PROFILING",
    "DIAGNOSING",
    "PATH_PLANNING",
    "RESOURCE_GENERATING",
    "AWAITING_FEEDBACK",
    "UPDATING_PROFILE",
    name="learning_session_state",
    create_type=False,
)
learning_pack_status = postgresql.ENUM(
    "generating",
    "ready",
    "viewed",
    "completed",
    name="learning_pack_status",
    create_type=False,
)
resource_type = postgresql.ENUM(
    "personalized_note",
    "knowledge_card",
    "practice_quiz",
    "mistake_analysis",
    "code_lab",
    "extra",
    name="resource_type",
    create_type=False,
)
task_kind = postgresql.ENUM(
    "learning_pack_generation",
    "code_lab_submission",
    name="task_kind",
    create_type=False,
)
task_status = postgresql.ENUM(
    "queued",
    "running",
    "completed",
    "failed",
    name="task_status",
    create_type=False,
)
code_submission_status = postgresql.ENUM(
    "queued",
    "running",
    "completed",
    "failed",
    name="code_submission_status",
    create_type=False,
)


def upgrade() -> None:
    """创建所有运行时表及枚举类型。"""
    # 先创建枚举类型（如果不存在）
    bind = op.get_bind()
    learning_session_state.create(bind, checkfirst=True)
    learning_pack_status.create(bind, checkfirst=True)
    resource_type.create(bind, checkfirst=True)
    task_kind.create(bind, checkfirst=True)
    task_status.create(bind, checkfirst=True)
    code_submission_status.create(bind, checkfirst=True)

    op.create_table(
        "learning_sessions",
        sa.Column("student_id", sa.String(length=128), nullable=False),
        sa.Column("state", learning_session_state, nullable=False),
        sa.Column("current_profile_id", sa.UUID(), nullable=True),
        sa.Column("current_learning_path_id", sa.UUID(), nullable=True),
        sa.Column("current_learning_pack_id", sa.UUID(), nullable=True),
        sa.Column("profiling_context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("diagnosis_context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "material_reflection_context",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "orchestrator_context",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_learning_sessions")),
    )
    op.create_index(
        op.f("ix_learning_sessions_student_id"),
        "learning_sessions",
        ["student_id"],
        unique=False,
    )

    op.create_table(
        "async_tasks",
        sa.Column("learning_session_id", sa.UUID(), nullable=True),
        sa.Column("kind", task_kind, nullable=False),
        sa.Column("status", task_status, nullable=False),
        sa.Column("stage", sa.String(length=128), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(result IS NULL) OR (status = 'completed')",
            name=op.f("ck_async_tasks_result_only_when_completed"),
        ),
        sa.ForeignKeyConstraint(
            ["learning_session_id"],
            ["learning_sessions.id"],
            name=op.f("fk_async_tasks_learning_session_id_learning_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_async_tasks")),
    )
    op.create_index(
        "ix_async_tasks_kind_status",
        "async_tasks",
        ["kind", "status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_async_tasks_learning_session_id"),
        "async_tasks",
        ["learning_session_id"],
        unique=False,
    )

    op.create_table(
        "student_profiles",
        sa.Column("student_id", sa.String(length=128), nullable=False),
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("goals", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "resource_preferences",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("weak_modules", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "stuck_point_types",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "knowledge_point_mastery",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "error_mode_stats",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("code_ability", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "path_planning_hints",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["learning_session_id"],
            ["learning_sessions.id"],
            name=op.f("fk_student_profiles_learning_session_id_learning_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_student_profiles")),
        sa.UniqueConstraint(
            "learning_session_id",
            "version",
            name="uq_student_profiles_session_version",
        ),
    )
    op.create_index(
        op.f("ix_student_profiles_learning_session_id"),
        "student_profiles",
        ["learning_session_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_student_profiles_student_id"),
        "student_profiles",
        ["student_id"],
        unique=False,
    )

    op.create_table(
        "diagnostic_reports",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("profile_id", sa.UUID(), nullable=True),
        sa.Column(
            "selected_question_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("answers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "weak_module_signals",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "stuck_point_signals",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("error_mode_tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["learning_session_id"],
            ["learning_sessions.id"],
            name=op.f("fk_diagnostic_reports_learning_session_id_learning_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["student_profiles.id"],
            name=op.f("fk_diagnostic_reports_profile_id_student_profiles"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_diagnostic_reports")),
    )
    op.create_index(
        op.f("ix_diagnostic_reports_learning_session_id"),
        "diagnostic_reports",
        ["learning_session_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_diagnostic_reports_profile_id"),
        "diagnostic_reports",
        ["profile_id"],
        unique=False,
    )

    op.create_table(
        "learning_paths",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("profile_id", sa.UUID(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("planning_context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["learning_session_id"],
            ["learning_sessions.id"],
            name=op.f("fk_learning_paths_learning_session_id_learning_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["student_profiles.id"],
            name=op.f("fk_learning_paths_profile_id_student_profiles"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_learning_paths")),
        sa.UniqueConstraint(
            "learning_session_id",
            "version",
            name="uq_learning_paths_session_version",
        ),
    )
    op.create_index(
        op.f("ix_learning_paths_learning_session_id"),
        "learning_paths",
        ["learning_session_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_learning_paths_profile_id"),
        "learning_paths",
        ["profile_id"],
        unique=False,
    )

    op.create_table(
        "learning_path_nodes",
        sa.Column("learning_path_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("node_type", sa.String(length=64), nullable=False),
        sa.Column("module", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column(
            "knowledge_node_refs",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["learning_path_id"],
            ["learning_paths.id"],
            name=op.f("fk_learning_path_nodes_learning_path_id_learning_paths"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_learning_path_nodes")),
        sa.UniqueConstraint(
            "learning_path_id",
            "position",
            name="uq_learning_path_nodes_path_position",
        ),
    )
    op.create_index(
        op.f("ix_learning_path_nodes_learning_path_id"),
        "learning_path_nodes",
        ["learning_path_id"],
        unique=False,
    )

    op.create_table(
        "learning_packs",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("learning_path_node_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", learning_pack_status, nullable=False),
        sa.Column("generation_context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["learning_path_node_id"],
            ["learning_path_nodes.id"],
            name=op.f("fk_learning_packs_learning_path_node_id_learning_path_nodes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["learning_session_id"],
            ["learning_sessions.id"],
            name=op.f("fk_learning_packs_learning_session_id_learning_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_learning_packs")),
        sa.UniqueConstraint(
            "learning_path_node_id",
            "version",
            name="uq_learning_packs_node_version",
        ),
    )
    op.create_index(
        op.f("ix_learning_packs_learning_path_node_id"),
        "learning_packs",
        ["learning_path_node_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_learning_packs_learning_session_id"),
        "learning_packs",
        ["learning_session_id"],
        unique=False,
    )

    op.create_table(
        "node_feedback",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("learning_path_node_id", sa.UUID(), nullable=False),
        sa.Column(
            "practice_performance",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("self_assessed_mastery", sa.String(length=64), nullable=True),
        sa.Column("help_request", sa.String(length=255), nullable=True),
        sa.Column(
            "resource_completion",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("time_spent_seconds", sa.Integer(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["learning_path_node_id"],
            ["learning_path_nodes.id"],
            name=op.f("fk_node_feedback_learning_path_node_id_learning_path_nodes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["learning_session_id"],
            ["learning_sessions.id"],
            name=op.f("fk_node_feedback_learning_session_id_learning_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_node_feedback")),
    )
    op.create_index(
        op.f("ix_node_feedback_learning_path_node_id"),
        "node_feedback",
        ["learning_path_node_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_node_feedback_learning_session_id"),
        "node_feedback",
        ["learning_session_id"],
        unique=False,
    )

    op.create_table(
        "resource_items",
        sa.Column("learning_pack_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("type", resource_type, nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("personalization_reason", sa.Text(), nullable=False),
        sa.Column("completion_status", sa.String(length=64), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["learning_pack_id"],
            ["learning_packs.id"],
            name=op.f("fk_resource_items_learning_pack_id_learning_packs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resource_items")),
        sa.UniqueConstraint(
            "learning_pack_id",
            "position",
            name="uq_resource_items_pack_position",
        ),
    )
    op.create_index(
        op.f("ix_resource_items_learning_pack_id"),
        "resource_items",
        ["learning_pack_id"],
        unique=False,
    )

    op.create_table(
        "code_lab_submissions",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("resource_item_id", sa.UUID(), nullable=True),
        sa.Column("async_task_id", sa.UUID(), nullable=True),
        sa.Column("status", code_submission_status, nullable=False),
        sa.Column("language", sa.String(length=64), nullable=False),
        sa.Column("raw_code", sa.Text(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("failed_cases", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error_mode_tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("judge_output", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("judge_error", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["async_task_id"],
            ["async_tasks.id"],
            name=op.f("fk_code_lab_submissions_async_task_id_async_tasks"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["learning_session_id"],
            ["learning_sessions.id"],
            name=op.f("fk_code_lab_submissions_learning_session_id_learning_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resource_item_id"],
            ["resource_items.id"],
            name=op.f("fk_code_lab_submissions_resource_item_id_resource_items"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_lab_submissions")),
    )
    op.create_index(
        op.f("ix_code_lab_submissions_async_task_id"),
        "code_lab_submissions",
        ["async_task_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_code_lab_submissions_learning_session_id"),
        "code_lab_submissions",
        ["learning_session_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_code_lab_submissions_resource_item_id"),
        "code_lab_submissions",
        ["resource_item_id"],
        unique=False,
    )

    op.create_table(
        "resource_feedback",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("resource_item_id", sa.UUID(), nullable=False),
        sa.Column("usefulness", sa.String(length=64), nullable=True),
        sa.Column("perceived_difficulty", sa.String(length=64), nullable=True),
        sa.Column("quality_issues", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["learning_session_id"],
            ["learning_sessions.id"],
            name=op.f("fk_resource_feedback_learning_session_id_learning_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resource_item_id"],
            ["resource_items.id"],
            name=op.f("fk_resource_feedback_resource_item_id_resource_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resource_feedback")),
    )
    op.create_index(
        op.f("ix_resource_feedback_learning_session_id"),
        "resource_feedback",
        ["learning_session_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_resource_feedback_resource_item_id"),
        "resource_feedback",
        ["resource_item_id"],
        unique=False,
    )


def downgrade() -> None:
    """回滚所有运行时表及枚举类型（按外键顺序逆序删除）。"""
    op.drop_index(op.f("ix_resource_feedback_resource_item_id"), table_name="resource_feedback")
    op.drop_index(op.f("ix_resource_feedback_learning_session_id"), table_name="resource_feedback")
    op.drop_table("resource_feedback")
    op.drop_index(op.f("ix_code_lab_submissions_resource_item_id"), table_name="code_lab_submissions")
    op.drop_index(op.f("ix_code_lab_submissions_learning_session_id"), table_name="code_lab_submissions")
    op.drop_index(op.f("ix_code_lab_submissions_async_task_id"), table_name="code_lab_submissions")
    op.drop_table("code_lab_submissions")
    op.drop_index(op.f("ix_resource_items_learning_pack_id"), table_name="resource_items")
    op.drop_table("resource_items")
    op.drop_index(op.f("ix_node_feedback_learning_session_id"), table_name="node_feedback")
    op.drop_index(op.f("ix_node_feedback_learning_path_node_id"), table_name="node_feedback")
    op.drop_table("node_feedback")
    op.drop_index(op.f("ix_learning_packs_learning_session_id"), table_name="learning_packs")
    op.drop_index(op.f("ix_learning_packs_learning_path_node_id"), table_name="learning_packs")
    op.drop_table("learning_packs")
    op.drop_index(op.f("ix_learning_path_nodes_learning_path_id"), table_name="learning_path_nodes")
    op.drop_table("learning_path_nodes")
    op.drop_index(op.f("ix_learning_paths_profile_id"), table_name="learning_paths")
    op.drop_index(op.f("ix_learning_paths_learning_session_id"), table_name="learning_paths")
    op.drop_table("learning_paths")
    op.drop_index(op.f("ix_diagnostic_reports_profile_id"), table_name="diagnostic_reports")
    op.drop_index(op.f("ix_diagnostic_reports_learning_session_id"), table_name="diagnostic_reports")
    op.drop_table("diagnostic_reports")
    op.drop_index(op.f("ix_student_profiles_student_id"), table_name="student_profiles")
    op.drop_index(op.f("ix_student_profiles_learning_session_id"), table_name="student_profiles")
    op.drop_table("student_profiles")
    op.drop_index(op.f("ix_async_tasks_learning_session_id"), table_name="async_tasks")
    op.drop_index("ix_async_tasks_kind_status", table_name="async_tasks")
    op.drop_table("async_tasks")
    op.drop_index(op.f("ix_learning_sessions_student_id"), table_name="learning_sessions")
    op.drop_table("learning_sessions")

    bind = op.get_bind()
    code_submission_status.drop(bind, checkfirst=True)
    task_status.drop(bind, checkfirst=True)
    task_kind.drop(bind, checkfirst=True)
    resource_type.drop(bind, checkfirst=True)
    learning_pack_status.drop(bind, checkfirst=True)
    learning_session_state.drop(bind, checkfirst=True)
