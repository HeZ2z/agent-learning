"""Resource Studio ORM models — node-level auxiliary resource versions."""

from __future__ import annotations

import enum
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.runtime import Base, UUIDPrimaryKeyMixin


class ResourceStudioItemType(str, enum.Enum):
    """枚举：资源生成工作台辅助资源项类型"""
    MISTAKE_ANALYSIS = "mistake_analysis"
    REVIEW_OUTLINE = "review_outline"
    FLASH_CARDS = "flash_cards"
    WEAKNESS_LIST = "weakness_list"
    KNOWLEDGE_STRUCTURE = "knowledge_structure"
    CONCEPT_EXPLANATION = "concept_explanation"


class ResourceStudioGenerationSource(str, enum.Enum):
    """枚举：辅助资源生成来源"""
    DETERMINISTIC = "deterministic"
    LLM = "llm"
    AGENT_RUNTIME = "agent_runtime"
    CODE_EVIDENCE = "code_evidence"


class ResourceStudioVersion(Base, UUIDPrimaryKeyMixin):
    """节点级辅助资源版本表"""
    __tablename__ = "resource_studio_versions"

    agent_run_id: Mapped[UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="关联的 AgentRun ID（异步生成时设置，同步生成为 None）",
    )
    learning_session_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="学习会话 ID",
    )
    learning_path_node_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="学习路径节点 ID",
    )
    resource_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        comment="资源类型: mistake_analysis, review_outline, flash_cards, weakness_list, knowledge_structure, concept_explanation",
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        comment="版本号，同节点同类型递增",
    )
    generation_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="generating",
        comment="生成状态: generating, ready, failed, deleted",
    )
    governance_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="draft",
        comment="治理状态: draft, review_pending, revision_required, council_pending, active, critic_unavailable, governance_blocked",
    )
    parent_version_id: Mapped[UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("resource_studio_versions.id", ondelete="SET NULL"),
        nullable=True,
        comment="父版本 ID，用于版本血缘追溯",
    )
    content_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True,
        comment="规范化 resource_type + content + citations 的 SHA-256 哈希",
    )
    review_input_snapshot: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True,
        comment="生成时的完整审阅输入快照",
    )
    review_input_snapshot_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True,
        comment="review_input_snapshot 的 SHA-256 哈希",
    )
    governance_review_id: Mapped[UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("governance_reviews.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
        comment="最新完成或当前关联的 GovernanceReview 的 ID",
    )
    revision_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0,
        comment="治理修订次数，从 0 开始",
    )
    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="版本标题",
    )
    content: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="资源类型对应的结构化内容",
    )
    citations: Mapped[list | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="强类型 citation 列表",
    )
    generation_source: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        comment="生成来源: deterministic, llm, code_evidence",
    )
    generation_input: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="生成输入摘要（不保存完整 prompt 或原始响应）",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        comment="创建时间",
    )

    __table_args__ = (
        UniqueConstraint(
            "learning_session_id",
            "learning_path_node_id",
            "resource_type",
            "version",
            name="uq_studio_version_unique",
        ),
        CheckConstraint(
            "resource_type IN ('mistake_analysis', 'review_outline', 'flash_cards', 'weakness_list', 'knowledge_structure', 'concept_explanation')",
            name="ck_studio_resource_type_valid",
        ),
        CheckConstraint(
            "generation_status IN ('generating', 'ready', 'failed', 'deleted')",
            name="ck_studio_generation_status_valid",
        ),
        CheckConstraint(
            "governance_status IN ('draft', 'review_pending', 'revision_required', 'council_pending', 'active', 'critic_unavailable', 'governance_blocked')",
            name="ck_studio_governance_status_valid",
        ),
    )


class GovernanceReview(Base, UUIDPrimaryKeyMixin):
    """资源版本的一次治理审阅轮次。"""
    __tablename__ = "governance_reviews"

    resource_version_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("resource_studio_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="被审阅的资源版本 ID",
    )
    agent_run_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属 AgentRun ID",
    )
    council_task_id: Mapped[UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_tasks.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
        comment="CouncilTask ID（仅触发 Council 时设置）",
    )
    attempt: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1,
        comment="治理修订轮次，从 1 开始",
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending",
        comment="审阅状态: pending, evaluating, passed, revision_required, council_pending, blocked, unavailable",
    )
    failure_level: Mapped[str | None] = mapped_column(
        String(32), nullable=True,
        comment="失败等级: null, minor, moderate, critical",
    )
    findings: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True,
        comment="两个 Critic 的结构化结果、问题列表、证据和置信度",
    )
    revision_decision: Mapped[str | None] = mapped_column(
        String(32), nullable=True,
        comment="修订决策: pass, owner_revision, partial_regenerate, needs_council, block",
    )
    council_decision: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True,
        comment="Council 裁决结果（仅触发 Council 时设置）",
    )
    reviewed_content_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True,
        comment="审阅时资源快照的 SHA-256 哈希",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "resource_version_id", "attempt",
            name="uq_governance_review_version_attempt",
        ),
        CheckConstraint(
            "status IN ('pending', 'evaluating', 'passed', 'revision_required', 'council_pending', 'blocked', 'unavailable', 'critic_unavailable')",
            name="ck_governance_review_status_valid",
        ),
        CheckConstraint(
            "failure_level IN (NULL, 'minor', 'moderate', 'critical')",
            name="ck_governance_review_failure_level_valid",
        ),
        CheckConstraint(
            "revision_decision IN (NULL, 'pass', 'owner_revision', 'partial_regenerate', 'needs_council', 'block')",
            name="ck_governance_review_decision_valid",
        ),
    )


class GovernanceReviewTask(Base):
    """GovernanceReview 与 Critic AgentTask 的关联表。"""

    __tablename__ = "governance_review_tasks"

    review_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("governance_reviews.id", ondelete="CASCADE"),
        primary_key=True,
    )
    task_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_tasks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role: Mapped[str] = mapped_column(
        String(32), nullable=False, default="critic",
        comment="第一版为 critic",
    )
    perspective: Mapped[str] = mapped_column(
        String(32), nullable=False,
        comment="审阅视角: fact_consistency, resource_usability",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        UniqueConstraint(
            "review_id", "perspective",
            name="uq_governance_review_task_perspective",
        ),
        CheckConstraint(
            "perspective IN ('fact_consistency', 'resource_usability')",
            name="ck_governance_review_task_perspective_valid",
        ),
    )


class ResourceStudioVersionFeedback(Base, UUIDPrimaryKeyMixin):
    """学生对资源生成工作台辅助资源版本的质量反馈。"""

    __tablename__ = "resource_studio_version_feedback"

    learning_session_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_path_node_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_studio_version_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("resource_studio_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    helpfulness: Mapped[str | None] = mapped_column(String(32), nullable=True)
    perceived_difficulty: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quality_issues: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        UniqueConstraint(
            "learning_session_id",
            "resource_studio_version_id",
            name="uq_studio_version_feedback_session_version",
        ),
        CheckConstraint(
            "resource_type IN ('mistake_analysis', 'review_outline', 'flash_cards', 'weakness_list', 'knowledge_structure', 'concept_explanation')",
            name="ck_studio_feedback_resource_type_valid",
        ),
    )
