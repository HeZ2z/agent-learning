"""408 自适应学习循环的 ORM 模型定义。

核心实体：
- LearningSession：学习会话状态机
- StudentProfile：学生画像（版本化）
- DiagnosticReport：诊断报告
- LearningPath / LearningPathNode：学习路径及其节点
- LearningPack / ResourceItem：学习包及资源项
- AsyncTask：异步任务（生成资源、代码判题等）
- CodeLabSubmission：代码提交记录
- NodeFeedback / ResourceFeedback：反馈闭环
"""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import UserDefinedType

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw) -> str:  # type: ignore[no-untyped-def]
    """Render PostgreSQL JSONB columns as SQLite JSON in lightweight tests."""
    return "JSON"


# ──────────────────────────── 枚举类型 ────────────────────────────


class LearningSessionState(StrEnum):
    """学习会话生命周期状态。"""
    IDLE = "IDLE"
    PROFILING = "PROFILING"
    DIAGNOSING = "DIAGNOSING"
    PATH_PLANNING = "PATH_PLANNING"
    RESOURCE_GENERATING = "RESOURCE_GENERATING"
    AWAITING_FEEDBACK = "AWAITING_FEEDBACK"
    UPDATING_PROFILE = "UPDATING_PROFILE"


class LearningPackStatus(StrEnum):
    """学习包流转状态。"""
    GENERATING = "generating"
    READY = "ready"
    VIEWED = "viewed"
    COMPLETED = "completed"


class ResourceType(StrEnum):
    """学习资源类型。"""
    PERSONALIZED_NOTE = "personalized_note"
    KNOWLEDGE_CARD = "knowledge_card"
    PRACTICE_QUIZ = "practice_quiz"
    MISTAKE_ANALYSIS = "mistake_analysis"
    CODE_LAB = "code_lab"
    CODE_CASE = "code_case"
    EXTRA = "extra"


class TaskKind(StrEnum):
    """异步任务类型。"""
    LEARNING_PACK_GENERATION = "learning_pack_generation"
    CODE_LAB_SUBMISSION = "code_lab_submission"
    AGENT_TASK = "agent_task"


class TaskStatus(StrEnum):
    """异步任务执行状态。"""
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class NodeConversationMessageRole(StrEnum):
    """节点级学习页对话消息角色。"""

    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class NodeConversationMessageStatus(StrEnum):
    """节点级学习页对话消息状态。"""

    CREATED = "created"
    STREAMING = "streaming"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


class AgentRunTriggerType(StrEnum):
    """Agent 编排运行触发源。"""

    CONVERSATION_TURN = "conversation_turn"
    SYSTEM_ACTION = "system_action"


class AgentRunIntent(StrEnum):
    """Agent 编排运行意图。"""

    ANSWER_ONLY = "answer_only"
    PRODUCE_ARTIFACT = "produce_artifact"
    PROPOSE_CHANGE = "propose_change"
    APPLY_CHANGE = "apply_change"


class AgentRunMutationScope(StrEnum):
    """Agent 编排运行影响范围。"""

    NONE = "none"
    PROFILE = "profile"
    PATH = "path"
    LEARNING_PACK = "learning_pack"
    RESOURCE_STUDIO = "resource_studio"
    MATERIAL = "material"
    BACKFLOW_SIGNAL = "backflow_signal"


class AgentRunStatus(StrEnum):
    """Agent 编排运行生命周期状态。"""

    CREATED = "created"
    PLANNING = "planning"
    RUNNING = "running"
    WAITING_FOR_USER = "waiting_for_user"
    WAITING_FOR_GOVERNANCE = "waiting_for_governance"
    GOVERNING = "governing"
    COMPLETED = "completed"
    PARTIAL_FAILED = "partial_failed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class AgentTaskStatus(StrEnum):
    """Agent 工作单元生命周期状态。"""

    PENDING_DEPENDENCIES = "pending_dependencies"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class AgentTaskDependencyPolicy(StrEnum):
    """Agent 工作单元依赖完成策略。"""

    ALL_SUCCESS = "all_success"
    ALLOW_PARTIAL = "allow_partial"


class CodeSubmissionStatus(StrEnum):
    """代码提交判题状态。"""
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class CodeSubmissionInputMode(StrEnum):
    """代码补全提交形态。"""
    FUNCTION_DEFINITION = "function_definition"
    FUNCTION_BODY = "function_body"
    UNKNOWN = "unknown"


class CodeSubmissionAttemptStatus(StrEnum):
    """代码提交尝试处理结果。"""
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class CodeSubmissionRejectionCode(StrEnum):
    """代码提交尝试的稳定拒绝原因。"""
    INVALID_SYNTAX = "invalid_syntax"
    WRONG_FUNCTION_NAME = "wrong_function_name"
    WRONG_PARAMETER_LIST = "wrong_parameter_list"
    UNSUPPORTED_TOP_LEVEL_CONSTRUCT = "unsupported_top_level_construct"
    DISALLOWED_IMPORT = "disallowed_import"
    DISALLOWED_CALL = "disallowed_call"
    DISALLOWED_NAME = "disallowed_name"
    NORMALIZATION_FAILED = "normalization_failed"
    STATIC_VALIDATION_FAILED = "static_validation_failed"


class LearningPathNodeStatus(StrEnum):
    """学习路径节点生命周期状态。"""

    LOCKED = "locked"
    AVAILABLE = "available"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"


class LearningPathNodeCompletionMode(StrEnum):
    """节点完成副作用模式，供后端内部消费。"""

    MAINLINE = "mainline"
    REVIEW_BACKFILL = "review_backfill"


class LearningPathNodeTrack(StrEnum):
    """节点展示轨道，供前端路径地图消费。"""

    MAINLINE = "mainline"
    REVIEW_BACKFILL = "review_backfill"


class PracticeSubmissionStatus(StrEnum):
    """练习提交生命周期状态。"""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# ──────────────────────────── 常量和工具函数 ────────────────────────────

# 预定义的错误模式诊断标签
ERROR_MODE_TAGS = (
    "BASE_CASE_MISSING",
    "RECURSION_ORDER_WRONG",
    "OFF_BY_ONE",
    "COMPLEXITY_WRONG",
    "NULL_SAFETY",
)

STYLE_HINT_TAGS = ("ITERATIVE_NOT_EXPECTED",)


def enum_values(enum_type: type[StrEnum]) -> list[str]:
    """获取枚举的所有原始值，供 SQLAlchemy Enum 的 values_callable 使用。"""
    return [item.value for item in enum_type]


def default_error_mode_stats() -> dict[str, int]:
    """创建空白的错误模式统计字典，初始计数均为 0。"""
    return {tag: 0 for tag in ERROR_MODE_TAGS}


def default_style_hint_stats() -> dict[str, int]:
    """创建空白的风格提示统计字典，初始计数均为 0。"""
    return {tag: 0 for tag in STYLE_HINT_TAGS}


def empty_dict() -> dict[str, Any]:
    """JSONB 字段的默认空字典工厂。"""
    return {}


def empty_list() -> list[Any]:
    """JSONB 字段的默认空列表工厂。"""
    return []


class PgVector(UserDefinedType):
    """Minimal pgvector column type for SQLAlchemy DDL compilation."""

    cache_ok = True

    def __init__(self, dimensions: int | None = None) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **_kw: Any) -> str:
        if self.dimensions is None:
            return "vector"
        return f"vector({self.dimensions})"

    def bind_processor(self, dialect: Any) -> Any:
        def process(value: list[float] | None) -> str | None:
            if value is None:
                return None
            if self.dimensions is not None and len(value) != self.dimensions:
                raise ValueError(
                    f"pgvector value must have {self.dimensions} dimensions"
                )
            return "[" + ",".join(str(float(item)) for item in value) + "]"

        return process


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """账号层用户入口。

    v1.0 中 User 与 Student 共享同一个公开 ID。身份恢复、PIN 管理和
    用户页都面向这个实体；学习路径、画像和资料库继续挂在 Student 维度。
    """

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("name", name="uq_users_name"),
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    pin_digest: Mapped[str | None] = mapped_column(String(128), nullable=True, default="")

    student: Mapped["Student"] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )


class Student(TimestampMixin, Base):
    """学习层容器，与账号层 User 共享主键。"""

    __tablename__ = "students"

    id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )

    user: Mapped[User] = relationship(back_populates="student")


class LearningSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """学习会话：408 循环的状态机根实体。

    记录学生在一次学习会话中的完整上下文，包括：
    - 当前状态（IDLE → PROFILING → ... → UPDATING_PROFILE）
    - 各阶段上下文（profiling_context、diagnosis_context 等）
    - 关联的学生画像、诊断报告、学习路径和资源包
    """
    __tablename__ = "learning_sessions"

    student_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    state: Mapped[LearningSessionState] = mapped_column(
        Enum(
            LearningSessionState,
            name="learning_session_state",
            values_callable=enum_values,
        ),
        default=LearningSessionState.IDLE,
        nullable=False,
    )
    current_profile_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=True,
    )
    current_learning_path_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=True,
    )
    current_learning_pack_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=True,
    )
    profiling_context: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    diagnosis_context: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    material_reflection_context: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    orchestrator_context: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    conversation_context: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    active_material_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=True,
    )
    pending_signals: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    material_session_context: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )

    profiles: Mapped[list["StudentProfile"]] = relationship(
        back_populates="learning_session",
        cascade="all, delete-orphan",
        foreign_keys="StudentProfile.learning_session_id",
    )
    diagnostic_reports: Mapped[list["DiagnosticReport"]] = relationship(
        back_populates="learning_session",
        cascade="all, delete-orphan",
    )
    learning_paths: Mapped[list["LearningPath"]] = relationship(
        back_populates="learning_session",
        cascade="all, delete-orphan",
        foreign_keys="LearningPath.learning_session_id",
    )
    learning_packs: Mapped[list["LearningPack"]] = relationship(
        back_populates="learning_session",
        cascade="all, delete-orphan",
        foreign_keys="LearningPack.learning_session_id",
    )


class StudentProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """学生画像：由画像阶段生成并版本化保存。

    记录学生的知识薄弱点、错误模式、代码能力等，供学习路径规划使用。
    同一会话可产生多个版本（version），由唯一约束保证不重复。
    """
    __tablename__ = "student_profiles"
    __table_args__ = (
        UniqueConstraint(
            "learning_session_id",
            "version",
            name="uq_student_profiles_session_version",
        ),
        CheckConstraint(
            "analysis_provider IN ('rule_based', 'llm', 'llm_fallback_rule_based')",
            name="ck_analysis_provider",
        ),
    )

    student_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    goals: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    resource_preferences: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    weak_modules: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)
    stuck_point_types: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    knowledge_point_mastery: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    error_mode_stats: Mapped[dict[str, int]] = mapped_column(
        JSONB,
        default=default_error_mode_stats,
        nullable=False,
    )
    style_hint_stats: Mapped[dict[str, int]] = mapped_column(
        JSONB,
        default=default_style_hint_stats,
        nullable=False,
    )
    code_ability: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=lambda: {"status": "not_measured", "evidenceCount": 0},
        nullable=False,
    )
    path_planning_hints: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    evidence_refs: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    analysis_provider: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )
    signal_decisions: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )

    learning_session: Mapped[LearningSession] = relationship(
        back_populates="profiles",
        foreign_keys=[learning_session_id],
    )


class DiagnosticReport(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """诊断报告：记录一次诊断评测的问题、答案和分析结果。

    包含弱模块信号、卡点类型、错误模式标签等可解释字段。
    """
    __tablename__ = "diagnostic_reports"

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    profile_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    selected_question_ids: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    weak_module_signals: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    stuck_point_signals: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    error_mode_tags: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    source_refs: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)

    learning_session: Mapped[LearningSession] = relationship(
        back_populates="diagnostic_reports",
    )


class LearningPath(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """学习路径：由规划阶段生成，包含有序的学习节点列表。

    每个版本对应一次路径规划，关联到当时的学生画像。
    """
    __tablename__ = "learning_paths"
    __table_args__ = (
        UniqueConstraint(
            "learning_session_id",
            "version",
            name="uq_learning_paths_session_version",
        ),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    profile_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    planning_context: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )

    learning_session: Mapped[LearningSession] = relationship(
        back_populates="learning_paths",
        foreign_keys=[learning_session_id],
    )
    nodes: Mapped[list["LearningPathNode"]] = relationship(
        back_populates="learning_path",
        cascade="all, delete-orphan",
        order_by="LearningPathNode.position",
    )


class LearningPathNode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """学习路径节点：路径中的单个步骤，如补救或扩展节点。

    包含节点类型、所属模块、标题、知识点引用和完成状态。
    """
    __tablename__ = "learning_path_nodes"
    __table_args__ = (
        UniqueConstraint(
            "learning_path_id",
            "position",
            name="uq_learning_path_nodes_path_position",
        ),
        CheckConstraint(
            "status IN ('locked', 'available', 'in_progress', 'completed', 'skipped')",
            name="ck_learning_path_nodes_status",
        ),
        CheckConstraint(
            "completion_mode IN ('mainline', 'review_backfill')",
            name="ck_learning_path_nodes_completion_mode",
        ),
        CheckConstraint(
            "track IN ('mainline', 'review_backfill')",
            name="ck_learning_path_nodes_track",
        ),
    )

    learning_path_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_paths.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    node_type: Mapped[str] = mapped_column(String(64), nullable=False)
    module: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(64),
        default=LearningPathNodeStatus.AVAILABLE.value,
        nullable=False,
    )
    completion_mode: Mapped[str] = mapped_column(
        String(32),
        default=LearningPathNodeCompletionMode.MAINLINE.value,
        nullable=False,
    )
    track: Mapped[str] = mapped_column(
        String(32),
        default=LearningPathNodeTrack.MAINLINE.value,
        nullable=False,
        comment="DEPRECATED: use completion_mode instead",
    )
    best_score: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    knowledge_node_refs: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    course_fact_node_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None,
        comment="Stable reference to the CourseFactNode.node_id for typed-anchor lookup",
    )

    learning_path: Mapped[LearningPath] = relationship(back_populates="nodes")


class LearningPack(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """学习包：围绕一个学习路径节点生成的资源集合。

    每个版本对应一次资源生成，包含生成上下文和状态。
    """
    __tablename__ = "learning_packs"
    __table_args__ = (
        UniqueConstraint(
            "learning_path_node_id",
            "version",
            name="uq_learning_packs_node_version",
        ),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_path_node_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[LearningPackStatus] = mapped_column(
        Enum(
            LearningPackStatus,
            name="learning_pack_status",
            values_callable=enum_values,
        ),
        default=LearningPackStatus.GENERATING,
        nullable=False,
    )
    generation_context: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    generation_source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="static",
    )
    fallback_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    learning_session: Mapped[LearningSession] = relationship(
        back_populates="learning_packs",
        foreign_keys=[learning_session_id],
    )
    resources: Mapped[list["ResourceItem"]] = relationship(
        back_populates="learning_pack",
        cascade="all, delete-orphan",
        order_by="ResourceItem.position",
    )


class ResourceItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """学习资源项：学习包中的单个资源（笔记、卡片、测验、代码实验等）。

    包含资源类型、标题、内容、个性化理由和完成状态。
    """
    __tablename__ = "resource_items"
    __table_args__ = (
        UniqueConstraint(
            "learning_pack_id",
            "position",
            name="uq_resource_items_pack_position",
        ),
    )

    learning_pack_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_packs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[ResourceType] = mapped_column(
        Enum(ResourceType, name="resource_type", values_callable=enum_values),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    source_refs: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)
    personalization_reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    completion_status: Mapped[str] = mapped_column(
        String(64),
        default="not_started",
        nullable=False,
    )

    learning_pack: Mapped[LearningPack] = relationship(back_populates="resources")
    resource_feedback: Mapped[list["ResourceFeedback"]] = relationship(
        back_populates="resource_item",
        cascade="all, delete-orphan",
    )
    code_submissions: Mapped[list["CodeLabSubmission"]] = relationship(
        back_populates="resource_item",
    )
    code_submission_attempts: Mapped[list["CodeLabSubmissionAttempt"]] = relationship(
        back_populates="resource_item",
    )


class ResourceFeedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """资源反馈：学生对资源项的有用程度、难度感知和质量问题评价。"""
    __tablename__ = "resource_feedback"

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resource_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("resource_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    usefulness: Mapped[str | None] = mapped_column(String(64), nullable=True)
    perceived_difficulty: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quality_issues: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)

    resource_item: Mapped[ResourceItem] = relationship(back_populates="resource_feedback")


class NodeFeedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """节点反馈：学生对某个学习路径节点的综合反馈。

    包含练习成绩、自我评估、求助请求、资源完成情况和耗时。
    """
    __tablename__ = "node_feedback"

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_path_node_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    practice_performance: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    self_assessed_mastery: Mapped[str | None] = mapped_column(String(64), nullable=True)
    help_request: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resource_completion: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    time_spent_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)


class CodeLabSubmissionAttempt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """代码提交尝试：记录进入 code_lab 提交入口但未必进入判题的审计事实。"""

    __tablename__ = "code_lab_submission_attempts"
    __table_args__ = (
        Index("ix_code_lab_submission_attempts_session_created", "learning_session_id", "created_at"),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resource_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("resource_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_code: Mapped[str] = mapped_column(Text, nullable=False)
    input_mode: Mapped[CodeSubmissionInputMode] = mapped_column(
        Enum(
            CodeSubmissionInputMode,
            name="code_submission_input_mode",
            values_callable=enum_values,
        ),
        default=CodeSubmissionInputMode.UNKNOWN,
        nullable=False,
    )
    normalizer_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[CodeSubmissionAttemptStatus] = mapped_column(
        Enum(
            CodeSubmissionAttemptStatus,
            name="code_submission_attempt_status",
            values_callable=enum_values,
        ),
        default=CodeSubmissionAttemptStatus.REJECTED,
        nullable=False,
    )
    rejection_code: Mapped[CodeSubmissionRejectionCode | None] = mapped_column(
        Enum(
            CodeSubmissionRejectionCode,
            name="code_submission_rejection_code",
            values_callable=enum_values,
        ),
        nullable=True,
    )
    violations: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)

    resource_item: Mapped[ResourceItem] = relationship(back_populates="code_submission_attempts")
    code_submission: Mapped["CodeLabSubmission | None"] = relationship(
        back_populates="attempt",
        uselist=False,
    )


class CodeLabSubmission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """代码提交：记录学生在代码实验中提交的代码及判题结果。

    包含原始代码、通过情况、失败用例、错误模式标签和判题输出。
    """
    __tablename__ = "code_lab_submissions"
    __table_args__ = (
        UniqueConstraint("attempt_id", name="uq_code_lab_submissions_attempt_id"),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("code_lab_submission_attempts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    resource_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("resource_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    async_task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("async_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[CodeSubmissionStatus] = mapped_column(
        Enum(
            CodeSubmissionStatus,
            name="code_submission_status",
            values_callable=enum_values,
        ),
        default=CodeSubmissionStatus.QUEUED,
        nullable=False,
    )
    language: Mapped[str] = mapped_column(String(64), default="python", nullable=False)
    raw_code: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_code: Mapped[str] = mapped_column(Text, nullable=False)
    input_mode: Mapped[CodeSubmissionInputMode] = mapped_column(
        Enum(
            CodeSubmissionInputMode,
            name="code_submission_input_mode",
            values_callable=enum_values,
        ),
        nullable=False,
    )
    normalizer_version: Mapped[str] = mapped_column(String(64), nullable=False)
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    failed_cases: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)
    error_mode_tags: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    style_hints: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    source_refs: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)
    judge_output: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    judge_error: Mapped[str] = mapped_column(Text, default="", nullable=False)

    resource_item: Mapped[ResourceItem | None] = relationship(back_populates="code_submissions")
    async_task: Mapped["AsyncTask | None"] = relationship(back_populates="code_submission")
    attempt: Mapped[CodeLabSubmissionAttempt] = relationship(back_populates="code_submission")


class AsyncTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """异步任务：记录资源生成或代码判题等长耗时任务的状态。

    约束：result 字段仅在任务状态为 completed 时才能有值。
    """
    __tablename__ = "async_tasks"
    __table_args__ = (
        CheckConstraint(
            "(result IS NULL) OR (status = 'completed')",
            name="result_only_when_completed",
        ),
        Index("ix_async_tasks_kind_status", "kind", "status"),
    )

    learning_session_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    kind: Mapped[TaskKind] = mapped_column(
        Enum(TaskKind, name="task_kind", values_callable=enum_values),
        nullable=False,
    )
    status: Mapped[TaskStatus] = mapped_column(
        Enum(TaskStatus, name="task_status", values_callable=enum_values),
        default=TaskStatus.QUEUED,
        nullable=False,
    )
    stage: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    celery_task_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    code_submission: Mapped[CodeLabSubmission | None] = relationship(
        back_populates="async_task",
        uselist=False,
    )


class ProfilingSubmission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """建档提交：学生在建档阶段提交的画像证据。

    每个学习会话最多一条初始建档提交；后续重规划使用独立动作。
    evidence 存储原始问卷 JSON，derived_profile_id 指向据此创建的 StudentProfile。
    """
    __tablename__ = "profiling_submissions"
    __table_args__ = (
        UniqueConstraint(
            "learning_session_id",
            name="uq_profiling_submissions_session",
        ),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    derived_profile_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )


# ──────────────────────────── 练习提交（Practice Submission）模型 ────────────────────────────


class PracticeSubmission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """练习提交：记录学生对某个学习路径节点的练习提交及评分结果。

    包含状态、总分、评分 breakdown、提交载荷快照和执行任务引用。
    """

    __tablename__ = "practice_submissions"

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_path_node_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        default=PracticeSubmissionStatus.RUNNING.value,
        nullable=False,
    )
    total_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    breakdown: Mapped[list[Any] | None] = mapped_column(JSONB, nullable=True)
    submitted_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=empty_dict,
        nullable=False,
    )
    completion_mode_at_submission: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("async_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )


# ──────────────────────────── 主模式 RAG 认证资料索引 ────────────────────────────


class LearningSourceSegment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """主学习闭环可检索的认证资料分段。

    这些段落来自仓库维护的课程事实源，不包含资料研读上传材料。
    """

    __tablename__ = "learning_source_segments"
    __table_args__ = (
        UniqueConstraint("segment_id", name="uq_learning_source_segments_segment_id"),
        Index("ix_learning_source_segments_kind_module", "source_kind", "module"),
    )

    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    segment_id: Mapped[str] = mapped_column(String(320), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    module: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    knowledge_node_refs: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=empty_list,
        nullable=False,
    )
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        default=empty_dict,
        nullable=False,
    )

    embeddings: Mapped[list["LearningSourceEmbedding"]] = relationship(
        back_populates="source_segment",
        cascade="all, delete-orphan",
    )


class LearningSourceEmbedding(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """认证资料分段的 embedding 记录。

    embedding 为空且 status != ready 时，表示该段尚未成功向量化。
    """

    __tablename__ = "learning_source_embeddings"
    __table_args__ = (
        UniqueConstraint(
            "source_segment_id",
            "provider",
            "model",
            name="uq_learning_source_embeddings_segment_provider_model",
        ),
        Index("ix_learning_source_embeddings_status", "status"),
    )

    source_segment_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_source_segments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(PgVector(), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)

    source_segment: Mapped[LearningSourceSegment] = relationship(
        back_populates="embeddings",
    )


class NodeConversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """学习页节点级对话线程。"""

    __tablename__ = "node_conversations"
    __table_args__ = (
        UniqueConstraint(
            "learning_session_id",
            "learning_path_node_id",
            name="uq_node_conversations_session_node",
        ),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_path_node_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)

    messages: Mapped[list["NodeConversationMessage"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="NodeConversationMessage.created_at",
    )
    turns: Mapped[list["NodeConversationTurn"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="NodeConversationTurn.created_at",
    )


class NodeConversationTurn(UUIDPrimaryKeyMixin, Base):
    """节点级对话流式 turn 运行态。"""

    __tablename__ = "node_conversation_turns"
    __table_args__ = (
        Index("ix_node_conversation_turns_conversation_status", "conversation_id", "status"),
    )

    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("node_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_path_node_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    user_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    assistant_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    answer_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    finish_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    persisted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    conversation: Mapped[NodeConversation] = relationship(back_populates="turns")


class NodeConversationMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """学习页节点级对话消息事实源。"""

    __tablename__ = "node_conversation_messages"
    __table_args__ = (
        Index("ix_node_conversation_messages_conversation_created", "conversation_id", "created_at"),
    )

    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("node_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_path_node_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[NodeConversationMessageRole] = mapped_column(
        Enum(NodeConversationMessageRole, name="node_conversation_message_role", values_callable=enum_values),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[NodeConversationMessageStatus] = mapped_column(
        Enum(NodeConversationMessageStatus, name="node_conversation_message_status", values_callable=enum_values),
        default=NodeConversationMessageStatus.CREATED,
        nullable=False,
    )
    finish_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_refs: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)
    message_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        default=empty_dict,
        nullable=False,
    )

    conversation: Mapped[NodeConversation] = relationship(back_populates="messages")


class AgentRun(UUIDPrimaryKeyMixin, Base):
    """一次学习向导 Leader/Orchestrator 编排运行。"""

    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_agent_runs_session_status", "learning_session_id", "status"),
        Index(
            "ix_agent_runs_mutation_scope",
            "learning_session_id",
            "mutation_scope",
            "mutation_ref_type",
            "mutation_ref_id",
        ),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    learning_path_node_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("learning_path_nodes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    trigger_type: Mapped[AgentRunTriggerType] = mapped_column(
        Enum(AgentRunTriggerType, name="agent_run_trigger_type", values_callable=enum_values),
        nullable=False,
    )
    trigger_ref_type: Mapped[str] = mapped_column(String(64), nullable=False)
    trigger_ref_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    action_type: Mapped[str | None] = mapped_column(String(96), nullable=True)
    run_intent: Mapped[AgentRunIntent] = mapped_column(
        Enum(AgentRunIntent, name="agent_run_intent", values_callable=enum_values),
        nullable=False,
    )
    mutation_scope: Mapped[AgentRunMutationScope] = mapped_column(
        Enum(AgentRunMutationScope, name="agent_run_mutation_scope", values_callable=enum_values),
        default=AgentRunMutationScope.NONE,
        nullable=False,
    )
    mutation_ref_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mutation_ref_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=True)
    capability_set: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[AgentRunStatus] = mapped_column(
        Enum(AgentRunStatus, name="agent_run_status", values_callable=enum_values),
        default=AgentRunStatus.CREATED,
        nullable=False,
    )
    wait_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outcome_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    tasks: Mapped[list["AgentTask"]] = relationship(
        back_populates="agent_run",
        cascade="all, delete-orphan",
        order_by="AgentTask.created_at",
    )


class AgentRunEvent(UUIDPrimaryKeyMixin, Base):
    """Agent run 的持久化事件日志（前端 SSE 的事实源）。

    ``seq`` 在单个 run 内单调递增，``(agent_run_id, seq)`` 唯一。
    事件只追加、不更新；``payload`` 保存与该事件相关的结构化上下文。
    """

    __tablename__ = "agent_run_events"
    __table_args__ = (
        UniqueConstraint(
            "agent_run_id",
            "seq",
            name="uq_agent_run_events_run_seq",
        ),
        Index("ix_agent_run_events_run_seq", "agent_run_id", "seq"),
    )

    agent_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    visibility: Mapped[str] = mapped_column(String(16), default="student", nullable=False)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class AgentTask(UUIDPrimaryKeyMixin, Base):
    """Leader 派发给专业 Agent 的工作单元。"""

    __tablename__ = "agent_tasks"
    __table_args__ = (
        Index("ix_agent_tasks_run_status", "agent_run_id", "status"),
        Index("ix_agent_tasks_idempotency_key", "idempotency_key", unique=True),
    )

    agent_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    async_task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("async_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    parent_task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None,
        comment="唯一幂等键，格式: {run_id}:{resource_version_id}:{stage}:{attempt}:{perspective}",
    )
    agent_type: Mapped[str] = mapped_column(String(64), nullable=False)
    task_name: Mapped[str] = mapped_column(String(96), nullable=False)
    status: Mapped[AgentTaskStatus] = mapped_column(
        Enum(AgentTaskStatus, name="agent_task_status", values_callable=enum_values),
        default=AgentTaskStatus.QUEUED,
        nullable=False,
    )
    capability_set: Mapped[str] = mapped_column(String(64), nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    output: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    error: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    failure_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retry_policy: Mapped[str] = mapped_column(String(32), default="celery_auto", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    agent_run: Mapped[AgentRun] = relationship(back_populates="tasks")


class AgentTaskDependency(Base):
    """Agent 工作单元之间的最小 DAG 依赖关系。"""

    __tablename__ = "agent_task_dependencies"

    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    depends_on_task_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    dependency_policy: Mapped[AgentTaskDependencyPolicy] = mapped_column(
        Enum(AgentTaskDependencyPolicy, name="agent_task_dependency_policy", values_callable=enum_values),
        default=AgentTaskDependencyPolicy.ALL_SUCCESS,
        nullable=False,
    )


class AgentProposal(UUIDPrimaryKeyMixin, Base):
    """Agent 变更建议骨架；第一条纵切暂不使用。"""

    __tablename__ = "agent_proposals"
    __table_args__ = (
        Index("ix_agent_proposals_run_status", "agent_run_id", "status"),
    )

    agent_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    proposal_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    target_ref_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_ref_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=True)
    proposed_patch: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evidence_refs: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)
    risk_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ──────────────────────────── 资料研读（Material Study）模型 ────────────────────────────


class Material(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """资料研读材料：学生上传的持久化学习资料。

    存储文本元数据（标题、字符数、截断状态、分段数）和摘要状态。
    原文通过 MaterialSegment 表分段存储。
    """
    __tablename__ = "materials"

    student_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    segment_count: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    summary_status: Mapped[str] = mapped_column(String(32), default="not_generated", nullable=False)
    summary_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)


class MaterialSegment(UUIDPrimaryKeyMixin, Base):
    """资料研读分段：按结构层规则切分的文本段落。

    用于 QA 检索和 sourceRefs 引用。
    """
    __tablename__ = "material_segments"
    __table_args__ = (
        UniqueConstraint("material_id", "segment_index", name="uq_material_segments_mat_idx"),
    )

    material_id: Mapped[UUID] = mapped_column(
        ForeignKey("materials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)


class MaterialQuestionAnswer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """资料研读问答记录：基于材料分段的 Q&A 历史。

    记录问题、答案、状态、来源分段引用。
    """
    __tablename__ = "material_question_answers"

    material_id: Mapped[UUID] = mapped_column(
        ForeignKey("materials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    answer_status: Mapped[str] = mapped_column(String(32), nullable=False)
    answer_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_refs: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)


class AgentTrace(UUIDPrimaryKeyMixin, Base):
    """Agent 协作痕迹：记录关键 Agent 动作的公开时间线。

    用于向前端展示资料摘要、回流信号确认、画像更新等 Agent 决策。
    删除材料后需脱敏（清空 source_material_id、标记 deleted）。
    """
    __tablename__ = "agent_traces"
    __table_args__ = (
        Index("ix_agent_traces_session_created", "learning_session_id", "created_at"),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_summary: Mapped[str] = mapped_column(String(255), nullable=False)
    output_summary: Mapped[str] = mapped_column(String(255), nullable=False)
    adopted: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    source_material_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=True,
    )
    source_material_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class BackflowSignal(UUIDPrimaryKeyMixin, Base):
    """回流信号：经学生确认的可被主学习闭环参考的学习线索。

    信号经 confirm 确认后持久化写入，同时加入 pending_signals 等待消费。
    """
    __tablename__ = "backflow_signals"

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    material_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=True,
    )
    signal_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target: Mapped[str] = mapped_column(String(128), nullable=False)
    confidence: Mapped[float] = mapped_column(nullable=False)
    evidence_summary: Mapped[str] = mapped_column(String(255), nullable=False)
    source_refs: Mapped[list[Any]] = mapped_column(JSONB, default=empty_list, nullable=False)
    source_material_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
