"""Agent collaboration & upload batch API schemas and enums.

Defines the typed OpenAPI schemas for:
- Top-level professional Agent team projection
- Resource sub-agent collaboration plan projection
- Critic failure levels, visibility, Council trigger codes, governance degradation
- Upload batch/file-item statuses for 资料研读富上传
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


# ──────────────────────────── Enums ────────────────────────────


class ResourceSubAgentType(str, enum.Enum):
    """资源子 Agent 类型 — 资源生成 Agent 内部的产出型协作 Agent。"""
    EXPLANATION_DOC = "explanation_doc"           # 讲解文档 Agent
    PRACTICE_QUIZ = "practice_quiz"               # 题库 Agent
    MIND_MAP = "mind_map"                         # 思维导图 Agent
    EXTENDED_READING = "extended_reading"         # 拓展阅读 Agent
    CODE_CASE = "code_case"                       # 实操案例 Agent


class TopLevelAgentType(str, enum.Enum):
    """顶层专业 Agent 类型。"""
    PROFILE_ANALYSIS = "profile_analysis"         # 画像分析 Agent
    DIAGNOSTIC_ASSESSMENT = "diagnostic_assessment"  # 诊断评测 Agent
    PATH_PLANNING = "path_planning"               # 路径规划 Agent
    RESOURCE_GENERATION = "resource_generation"   # 资源生成 Agent
    MATERIAL_STUDY = "material_study"             # 资料研读 Agent


class AgentCollaborationVisibility(str, enum.Enum):
    """Agent 协作痕迹可见性层级。"""
    TASK_PROGRESS = "task_progress"              # 默认任务进度层
    AGENT_SUMMARY = "agent_summary"              # Agent 协作摘要层
    TEACHER_REVIEW = "teacher_review"            # 教师/管理审阅层


class CriticFailureLevel(str, enum.Enum):
    """Critic 审阅失败等级。"""
    MINOR = "minor"           # 轻微失败：表述不清、缺少例子、解析不完整、格式不统一
    MODERATE = "moderate"     # 中等失败：难度不匹配、知识点覆盖不足、题型不均衡
    CRITICAL = "critical"     # 严重失败：知识错误、路径顺序不合理、与学生目标冲突


class CouncilTriggerCode(str, enum.Enum):
    """Council 触发码 — Council 启动原因的结构化机器值。"""
    CRITIC_REPEATED_FAILURE = "critic_repeated_failure"
    RESOURCE_STRATEGY_CONFLICT = "resource_strategy_conflict"
    PATH_MUTATION_HIGH_IMPACT = "path_mutation_high_impact"
    EVALUATION_LOW_CONFIDENCE = "evaluation_low_confidence"
    GENERATION_COST_TRADEOFF = "generation_cost_tradeoff"
    OWNER_AGENT_DISAGREEMENT = "owner_agent_disagreement"


class WorkUnitKind(str, enum.Enum):
    """工作单元种类 — 区分主 Agent、资源子 Agent、Critic 和 Council。"""
    MAIN_AGENT = "main_agent"               # 主 Agent 工作单元（如 resource_generation_agent）
    RESOURCE_SUB_AGENT = "resource_sub_agent"  # 资源子 Agent
    CRITIC = "critic"                       # ⚠️ 尚未实现 — Critic 审阅
    COUNCIL = "council"                     # ⚠️ 尚未实现 — Council 协商
    UNKNOWN = "unknown"                     # 未知运行时 agent_type，非预期值


class GovernanceDegradationStatus(str, enum.Enum):
    """治理降级状态 — 超过治理审阅重试上限后的状态。"""
    ACTIVE = "active"         # 正常，未降级
    DEGRADED = "degraded"     # 已降级：资源可保存为草稿，不进入正式学习包
    BLOCKED = "blocked"       # 已阻断：严重失败阻断发布


class UploadBatchStatus(str, enum.Enum):
    """资料研读上传批次状态。"""
    UPLOADED = "uploaded"            # 批次已创建，文件项已登记
    PROCESSING = "processing"        # 至少一个文件项仍在解析
    COMPLETED = "completed"          # 所有文件项均已解析成功
    PARTIAL_FAILED = "partial_failed"  # 至少一个成功，至少一个失败或拒绝
    FAILED = "failed"                # 所有文件项均失败或拒绝


class UploadFileItemStatus(str, enum.Enum):
    """资料研读上传文件项状态。"""
    UPLOADED = "uploaded"     # 文件项已受理，尚未开始解析
    PARSING = "parsing"       # 正在抽取文本或 OCR
    PARSED = "parsed"         # 已解析成功，并创建资料研读材料
    REJECTED = "rejected"     # 输入不满足结构层门槛，未创建材料
    FAILED = "failed"         # 解析/OCR 失败，未创建材料


# ──────────────────────────── Agent Team Schemas ────────────────────────────


class TopLevelAgentView(BaseModel):
    """顶层专业 Agent 投影。"""
    agent_type: str = Field(alias="agentType")
    name: str
    role: str
    participating: bool
    latest_output: str | None = Field(alias="latestOutput", default=None)
    status: str = "idle"  # idle | active | completed | degraded
    model_config = ConfigDict(populate_by_name=True)


class AgentTeamProjection(BaseModel):
    """Agent Team 展示口径 — 五个顶层专业 Agent 列表。"""
    agents: list[TopLevelAgentView]
    model_config = ConfigDict(populate_by_name=True)


# ──────────────────────────── Collaboration Plan Schemas ────────────────────


class SubAgentCollaborationPlan(BaseModel):
    """资源子 Agent 协作计划投影。

    包含 run 内一个工作单元的完整可见状态。
    ``owner_agent`` 使用自由字符串以兼容运行时实际的 agent_type 值
    （例如 ``resource_generation_agent``），前端按业务知识进行展示。
    ``runtime_agent_type`` 额外保留原始 agent_type，便于前端排查。
    语义治理失败（Critic 审阅）通过 ``failure_level`` 表达；
    执行层技术失败通过 ``technical_failure_type`` 表达。
    ``work_unit_kind`` 区分主 Agent 与子 Agent，避免将主任务误显示为资源子 Agent 数。
    """
    run_id: str = Field(alias="runId")
    work_unit_id: str = Field(alias="workUnitId")
    parent_work_unit_id: str | None = Field(alias="parentWorkUnitId", default=None)
    work_unit_kind: WorkUnitKind = Field(alias="workUnitKind", default=WorkUnitKind.RESOURCE_SUB_AGENT)
    """工作单元种类: main_agent | resource_sub_agent | critic | council。"""
    owner_agent: str = Field(alias="ownerAgent")
    runtime_agent_type: str = Field(alias="runtimeAgentType")
    """运行时原始 agent_type 值，用于排查，不由前端做展示决策。"""
    parent_agent: str = Field(alias="parentAgent")
    agent_role: str = Field(alias="agentRole")
    resource_type: str | None = Field(alias="resourceType", default=None)
    status: str                                    # AgentTaskStatus value
    attempt: int = 0
    failure_level: CriticFailureLevel | None = Field(alias="failureLevel", default=None)
    """Critic 语义治理失败等级，None 表示无治理失败。"""
    technical_failure_type: str | None = Field(alias="technicalFailureType", default=None)
    """执行层技术失败类型，None 表示无技术失败。"""
    result_ref: str | None = Field(alias="resultRef", default=None)
    started_at: datetime | None = Field(alias="startedAt", default=None)
    completed_at: datetime | None = Field(alias="completedAt", default=None)
    summary: str | None = None
    visibility: str = Field(default="task_progress")
    model_config = ConfigDict(populate_by_name=True)


class CollaborationPlanList(BaseModel):
    """资源子 Agent 协作计划列表。"""
    run_id: str = Field(alias="runId")
    items: list[SubAgentCollaborationPlan]
    model_config = ConfigDict(populate_by_name=True)


# ──────────────────────────── Critic & Council Schemas ──────────────────────


class CriticReviewRead(BaseModel):
    """Critic Agent 审阅结果投影。

    ⚠️ 尚未实现。本 schema 仅定义未来 Critic 审阅记录的投影契约，
    当前无任何路由使用此模型。实际审阅记录在 Critic 实施后从
    AgentTrace 或独立审阅表中读取。
    """
    review_id: str = Field(alias="reviewId")
    target_work_unit_id: str = Field(alias="targetWorkUnitId")
    failure_level: str = Field(alias="failureLevel")
    summary: str
    review_attempt: int = Field(alias="reviewAttempt")
    revision_suggestions: list[str] = Field(alias="revisionSuggestions", default_factory=list)
    created_at: datetime = Field(alias="createdAt")
    model_config = ConfigDict(populate_by_name=True)


class CouncilTriggerEvent(BaseModel):
    """Council 触发事件投影。

    ⚠️ 尚未实现。本 schema 仅定义未来 Council 协商事件的投影契约，
    当前无任何路由使用此模型。Council 触发条件码已在枚举中定义
    但尚无持久化记录或路由投射。
    """
    event_id: str = Field(alias="eventId")
    trigger_code: str = Field(alias="triggerCode")
    trigger_reason: str = Field(alias="triggerReason")
    summary: str
    outcome: str | None = None
    created_at: datetime = Field(alias="createdAt")
    model_config = ConfigDict(populate_by_name=True)


class GovernanceStatusRead(BaseModel):
    """治理降级状态投影。

    根据 AgentTask 的实际状态和失败类型推导治理状况：
    - 已完成/运行中 → active（无治理问题）
    - 带有 semantic 以外 failure_type 的技术失败 → active（不消耗治理次数）
    - 带有 semantic failure_type → degraded（消耗治理次数）
    - 严重语义失败 → blocked

    ⚠️ Critic 审阅闭环 / Council 协商尚未实现。当前仅根据单次
    failure_type 推导降级状态，不包含真实的多轮审阅或 Council 触发。
    """
    work_unit_id: str = Field(alias="workUnitId")
    degradation_status: GovernanceDegradationStatus = Field(alias="degradationStatus")
    review_attempts_used: int = Field(alias="reviewAttemptsUsed")
    max_review_attempts: int = Field(alias="maxReviewAttempts", default=2)
    reason: str | None = None
    model_config = ConfigDict(populate_by_name=True)


# ──────────────────────────── Upload Batch Schemas ──────────────────────────


class UploadFileItemCreate(BaseModel):
    """上传文件项创建请求。"""
    file_name: str = Field(alias="fileName", max_length=255)
    file_size_bytes: int | None = Field(alias="fileSizeBytes", default=None)
    mime_type: str | None = Field(alias="mimeType", default=None)
    model_config = ConfigDict(populate_by_name=True)


class UploadFileItemUpdate(BaseModel):
    """上传文件项状态更新请求。

    动作驱动语义：
    - ``parsed``: 已解析成功，需提供 ``materialId``（UUID）
    - ``failed``: 解析/OCR 失败，需提供 ``errorMessage``
    - ``rejected``: 输入不满足结构层门槛，需提供 ``errorMessage``
    """
    status: str
    material_id: UUID | None = Field(alias="materialId", default=None)
    error_message: str | None = Field(alias="errorMessage", default=None)
    model_config = ConfigDict(populate_by_name=True)


class UploadBatchCreate(BaseModel):
    """资料研读上传批次创建请求。"""
    title: str | None = Field(default=None, max_length=255)
    files: list[UploadFileItemCreate] = Field(default_factory=list)
    model_config = ConfigDict(populate_by_name=True)


class UploadFileItemRead(BaseModel):
    """资料研读上传文件项投影。"""
    file_item_id: str = Field(alias="fileItemId")
    file_name: str = Field(alias="fileName")
    file_size_bytes: int | None = Field(alias="fileSizeBytes", default=None)
    mime_type: str | None = Field(alias="mimeType", default=None)
    status: str
    error_message: str | None = Field(alias="errorMessage", default=None)
    material_id: str | None = Field(alias="materialId", default=None)
    created_at: datetime = Field(alias="createdAt")
    model_config = ConfigDict(populate_by_name=True)


class UploadBatchRead(BaseModel):
    """资料研读上传批次投影。"""
    batch_id: str = Field(alias="batchId")
    title: str | None = None
    status: str
    file_items: list[UploadFileItemRead] = Field(alias="fileItems", default_factory=list)
    total_count: int = Field(alias="totalCount", default=0)
    parsed_count: int = Field(alias="parsedCount", default=0)
    failed_count: int = Field(alias="failedCount", default=0)
    created_at: datetime = Field(alias="createdAt")
    completed_at: datetime | None = Field(alias="completedAt", default=None)
    model_config = ConfigDict(populate_by_name=True)


class UploadBatchCreateResponse(BaseModel):
    """资料研读上传批次创建响应。"""
    batch_id: str = Field(alias="batchId")
    status: str
    file_items: list[UploadFileItemRead] = Field(alias="fileItems", default_factory=list)
    total_count: int = Field(alias="totalCount", default=0)
    parsed_count: int = Field(alias="parsedCount", default=0)
    failed_count: int = Field(alias="failedCount", default=0)
    model_config = ConfigDict(populate_by_name=True)
