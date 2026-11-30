"""Agent collaboration & upload batch API routes.

Provides read-oriented projections for:
- Agent Team (five top-level professional agents)
- Resource sub-agent collaboration plans (maps real AgentTask data safely)
- Governance degradation status (derived from task failure_type)
- Upload batch/file-item management for 资料研读富上传 (persisted)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.agent_collab_schemas import (
    AgentTeamProjection,
    CollaborationPlanList,
    CriticFailureLevel,
    GovernanceDegradationStatus,
    GovernanceStatusRead,
    SubAgentCollaborationPlan,
    TopLevelAgentView,
    UploadBatchCreate,
    UploadBatchCreateResponse,
    UploadBatchRead,
    UploadFileItemRead,
    UploadFileItemUpdate,
    WorkUnitKind,
)
from app.api.error_codes import ErrorCode
from app.db.session import get_db_session
from app.models.upload_batch import UploadBatch, UploadBatchStatusEnum, UploadFileItem, UploadFileItemStatusEnum

router = APIRouter(tags=["agent-collab"])

# ─────────────────────────────────────────────────────────────
#  Constants & safe mappings
# ─────────────────────────────────────────────────────────────

_SEMANTIC_FAILURE_TYPES = frozenset({"semantic"})
"""失败类型中属于 Critic 语义治理失败的值（消耗治理审阅次数）。"""

_TECHNICAL_FAILURE_TYPES = frozenset({"transient", "validation_failed", "timeout"})
"""执行层技术失败（不消耗治理审阅次数）。"""

_KNOWN_RESOURCE_SUB_AGENTS: dict[str, str] = {
    "explanation_doc": "讲解文档 Agent",
    "practice_quiz": "题库 Agent",
    "mind_map": "思维导图 Agent",
    "extended_reading": "拓展阅读 Agent",
    "code_case": "实操案例 Agent",
}
"""从 agent_type / resource_type 到中文角色的已知映射。"""

_KNOWN_TOP_LEVEL_AGENT_RUNTIME_TYPES: frozenset[str] = frozenset({
    "resource_generation_agent",
    "profile_analysis_agent",
    "diagnostic_assessment_agent",
    "path_planning_agent",
    "material_study_agent",
})
"""运行时顶层专业 Agent 的 agent_type 值集合（用于 workUnitKind 分类）。
不包含 Critic/Council — 它们由单独枚举值覆盖。"""

_TOP_LEVEL_AGENT_DEFS: list[dict[str, Any]] = [
    {
        "agentType": "profile_analysis",
        "name": "画像分析 Agent",
        "role": "分析学生备考目标、薄弱模块、卡点类型和学习偏好，生成结构化学生画像。",
    },
    {
        "agentType": "diagnostic_assessment",
        "name": "诊断评测 Agent",
        "role": "基于半固定题库进行快速诊断，识别薄弱模块和卡点倾向，产出结构化诊断报告。",
    },
    {
        "agentType": "path_planning",
        "name": "路径规划 Agent",
        "role": "基于学生画像和诊断结果，规划个性化学习路径和节点顺序。",
    },
    {
        "agentType": "resource_generation",
        "name": "资源生成 Agent",
        "role": "围绕学习节点生成个性化学习包，包含讲解文档、练习题、思维导图等辅助资源，调度内部五个资源子 Agent 完成具体产出。",
    },
    {
        "agentType": "material_study",
        "name": "资料研读 Agent",
        "role": "围绕学生上传资料进行总结、问答和局部资源生成，维护资料研读辅助空间。",
    },
]

_MUTATION_TO_AGENT_TYPE: dict[str, str | None] = {
    "profile": "profile_analysis",
    "path": "path_planning",
    "learning_pack": "resource_generation",
    "resource_studio": "resource_generation",
    "material": "material_study",
    "backflow_signal": "material_study",
    "none": None,  # not mappable
}
"""AgentRun.mutation_scope → TopLevelAgentType mapping for enrichment."""


def _map_failure_type(failure_type: str | None) -> tuple[str | None, str | None]:
    """Map a DB failure_type to (technical_failure_type, critic_failure_level).

    Returns (technicalFailureType, failureLevel) where failureLevel
    is only set for semantic governance failures.
    """
    if failure_type is None:
        return None, None
    if failure_type in _SEMANTIC_FAILURE_TYPES:
        # Semantic failure → this is a Critic-level issue; map to moderate by default
        return None, "moderate"
    if failure_type in _TECHNICAL_FAILURE_TYPES:
        return failure_type, None
    # Unknown failure type — treat as technical
    return failure_type, None


def _resolve_agent_role(agent_type: str) -> str:
    """Return a human-readable role label for an agent_type string."""
    return _KNOWN_RESOURCE_SUB_AGENTS.get(agent_type, agent_type)


# ─────────────────────────────────────────────────────────────
#  Agent Team
# ─────────────────────────────────────────────────────────────


@router.get(
    "/agent-team",
    response_model=AgentTeamProjection,
    summary="获取五个顶层专业 Agent 总览投影",
)
def get_agent_team(
    session_id: UUID | None = None,
    db: Session = Depends(get_db_session),
) -> AgentTeamProjection:
    """返回五个顶层专业 Agent 的职责分工和当前参与状态。

    未提供 ``session_id`` 时所有 Agent 默认 ``participating=false``。
    提供后根据本会话最近的 AgentRun 状态推导各 Agent 的活跃度。
    """
    # Start with participating=false; only enrich when session evidence exists
    agents = [
        TopLevelAgentView(
            agentType=defn["agentType"],
            name=defn["name"],
            role=defn["role"],
            participating=False,
            latestOutput=None,
            status="idle",
        )
        for defn in _TOP_LEVEL_AGENT_DEFS
    ]

    if session_id is not None:
        _enrich_from_session(db, session_id, agents)

    return AgentTeamProjection(agents=agents)


# ─────────────────────────────────────────────────────────────
#  Collaboration Plan
# ─────────────────────────────────────────────────────────────


@router.get(
    "/agent-team/collaboration-plans/{run_id}",
    response_model=CollaborationPlanList,
    summary="获取资源子 Agent 协作计划",
)
def get_collaboration_plan(
    run_id: UUID,
    db: Session = Depends(get_db_session),
) -> CollaborationPlanList:
    """返回指定编排运行中各 AgentTask 的协作计划投影。

    安全地将实时 AgentTask 数据（包括非资源类任务）映射为前端可展示计划项。
    失败类型被拆分为执行层技术失败（technicalFailureType）和
    语义治理失败（failureLevel），不会交叉混淆。
    """
    from app.models.runtime import AgentRun, AgentTask

    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "AGENT_RUN_NOT_FOUND",
                "message": f"Agent run {run_id} not found",
            },
        )

    tasks = (
        db.query(AgentTask)
        .filter(AgentTask.agent_run_id == run_id)
        .order_by(AgentTask.created_at)
        .all()
    )

    from app.models.runtime import AsyncTask

    # Batch-load related async tasks for attempt counts
    async_task_ids = [t.async_task_id for t in tasks if t.async_task_id is not None]
    async_tasks_map: dict[UUID, AsyncTask] = {}
    if async_task_ids:
        for at in db.query(AsyncTask).filter(AsyncTask.id.in_(async_task_ids)).all():
            async_tasks_map[at.id] = at

    plans = []
    for task in tasks:
        tech_failure, critic_level = _map_failure_type(task.failure_type)
        owner = task.agent_type

        # ── Work unit kind classification ──
        if owner in _KNOWN_TOP_LEVEL_AGENT_RUNTIME_TYPES:
            work_unit_kind = WorkUnitKind.MAIN_AGENT
        elif owner in _KNOWN_RESOURCE_SUB_AGENTS:
            work_unit_kind = WorkUnitKind.RESOURCE_SUB_AGENT
        else:
            work_unit_kind = WorkUnitKind.UNKNOWN

        # resourceType only meaningful for resource sub-agents
        resource_type = owner if work_unit_kind == WorkUnitKind.RESOURCE_SUB_AGENT else None
        parent = "resource_generation" if work_unit_kind == WorkUnitKind.RESOURCE_SUB_AGENT else "learning_guide_leader"
        role = _resolve_agent_role(owner)

        # ── Real attempt count from linked AsyncTask ──
        async_task = async_tasks_map.get(task.async_task_id) if task.async_task_id else None
        attempt_count = async_task.attempts if async_task is not None else 0

        # ── Real resultRef from AgentTask.output ──
        result_ref: str | None = task.output.get("resourceStudioVersionId") if isinstance(task.output, dict) else None

        # Map critic_level str to CriticFailureLevel enum if present
        failure_level_enum: CriticFailureLevel | None = None
        if critic_level is not None:
            try:
                failure_level_enum = CriticFailureLevel(critic_level)
            except ValueError:
                failure_level_enum = None

        plans.append(SubAgentCollaborationPlan(
            runId=str(run_id),
            workUnitId=str(task.id),
            parentWorkUnitId=str(task.parent_task_id) if task.parent_task_id else None,
            workUnitKind=work_unit_kind,
            ownerAgent=owner,
            runtimeAgentType=owner,
            parentAgent=parent,
            agentRole=role,
            resourceType=resource_type,
            status=task.status.value if hasattr(task.status, 'value') else str(task.status),
            attempt=attempt_count,
            failureLevel=failure_level_enum,
            technicalFailureType=tech_failure,
            resultRef=result_ref,
            startedAt=task.started_at,
            completedAt=task.completed_at,
            summary=task.task_name,
            visibility="task_progress",
        ))

    return CollaborationPlanList(runId=str(run_id), items=plans)


# ─────────────────────────────────────────────────────────────
#  Governance Status
# ─────────────────────────────────────────────────────────────


@router.get(
    "/agent-team/governance/{work_unit_id}",
    response_model=GovernanceStatusRead,
    summary="获取资源版本治理降级状态",
)
def get_governance_status(
    work_unit_id: UUID,
    db: Session = Depends(get_db_session),
) -> GovernanceStatusRead:
    """返回指定资源版本的治理降级状态投影。

    基于 ResourceStudioVersion 及其最新 GovernanceReview 的真实治理状态：
    - 版本不存在 → 404
    - 无关联 GovernanceReview 或 Review 已通过 → active, reviewAttemptsUsed=0
    - Review 状态 revision_required/council_pending → degraded
    - Review 状态 blocked/critic_unavailable → blocked
    - attempts_used 来自 review.attempt 或 revision_number
    """
    from app.models.resource_studio import GovernanceReview, ResourceStudioVersion
    from sqlalchemy import select

    version = db.get(ResourceStudioVersion, work_unit_id)
    if version is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "WORK_UNIT_NOT_FOUND",
                "message": f"Resource studio version {work_unit_id} not found",
            },
        )

    # Find the latest GovernanceReview for this version
    latest_review = db.scalar(
        select(GovernanceReview)
        .where(GovernanceReview.resource_version_id == version.id)
        .order_by(GovernanceReview.attempt.desc())
        .limit(1)
    )

    # Default: active (no governance issues or already passed)
    degradation = GovernanceDegradationStatus.ACTIVE
    attempts_used = version.revision_number or 0
    reason: str | None = None

    if latest_review is not None:
        # Map review status to governance degradation
        if latest_review.status == "revision_required":
            degradation = GovernanceDegradationStatus.DEGRADED
            reason = f"治理审阅需要修订 (第 {latest_review.attempt} 轮)"
        elif latest_review.status == "council_pending":
            degradation = GovernanceDegradationStatus.DEGRADED
            reason = "Council 协商中"
        elif latest_review.status == "blocked":
            degradation = GovernanceDegradationStatus.BLOCKED
            reason = "治理审阅阻断 — 硬约束失败或严重问题"
        elif latest_review.status in ("critic_unavailable", "unavailable"):
            degradation = GovernanceDegradationStatus.BLOCKED
            reason = "Critic 不可用 — 技术重试耗尽"
        elif latest_review.status == "passed":
            # Passed = active
            degradation = GovernanceDegradationStatus.ACTIVE
            reason = "治理审阅已通过"
        # 'pending' and 'evaluating' still in progress = active

    return GovernanceStatusRead(
        workUnitId=str(work_unit_id),
        degradationStatus=degradation,
        reviewAttemptsUsed=attempts_used,
        maxReviewAttempts=2,
        reason=reason,
    )


# ─────────────────────────────────────────────────────────────
#  Upload Batches (资料研读富上传)
# ─────────────────────────────────────────────────────────────


@router.post(
    "/learning-sessions/{session_id}/upload-batches",
    response_model=UploadBatchCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建资料研读上传批次",
)
def create_upload_batch(
    session_id: UUID,
    body: UploadBatchCreate,
    db: Session = Depends(get_db_session),
) -> UploadBatchCreateResponse:
    """创建新的资料研读上传批次，登记待解析的文件项。

    上传材料不会自动进入主模式 RAG、认证资料、课程事实源或主学习包来源引用。
    解析成功后，成功文件项创建独立资料研读材料；失败文件项不创建空壳材料。
    """
    from app.models.runtime import LearningSession

    session = db.get(LearningSession, session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": f"Learning session {session_id} not found",
            },
        )

    now = datetime.now(timezone.utc)
    batch = UploadBatch(
        id=uuid4(),
        learning_session_id=session_id,
        title=body.title,
        status=UploadBatchStatusEnum.UPLOADED.value,
    )
    db.add(batch)
    db.flush()

    file_items = []
    for f in body.files:
        item = UploadFileItem(
            id=uuid4(),
            batch_id=batch.id,
            file_name=f.file_name,
            file_size_bytes=f.file_size_bytes,
            mime_type=f.mime_type,
            status=UploadFileItemStatusEnum.UPLOADED.value,
            error_message=None,
            material_id=None,
        )
        db.add(item)
        file_items.append(item)

    db.commit()

    return UploadBatchCreateResponse(
        batchId=str(batch.id),
        status=batch.status,
        fileItems=[
            UploadFileItemRead(
                fileItemId=str(item.id),
                fileName=item.file_name,
                fileSizeBytes=item.file_size_bytes,
                mimeType=item.mime_type,
                status=item.status,
                errorMessage=item.error_message,
                materialId=str(item.material_id) if item.material_id else None,
                createdAt=item.created_at,
            )
            for item in file_items
        ],
        totalCount=len(file_items),
        parsedCount=0,
        failedCount=0,
    )


@router.get(
    "/learning-sessions/{session_id}/upload-batches/{batch_id}",
    response_model=UploadBatchRead,
    summary="获取资料研读上传批次状态",
)
def get_upload_batch(
    session_id: UUID,
    batch_id: UUID,
    db: Session = Depends(get_db_session),
) -> UploadBatchRead:
    """返回上传批次的当前状态及所有文件项的处理进度。

    部分失败语义：
    - 成功文件项创建材料和分段。
    - 失败文件项返回结构化失败项，material_id 为 None。
    - 失败文件项不能创建空壳材料。
    """
    from app.models.runtime import LearningSession

    session = db.get(LearningSession, session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": f"Learning session {session_id} not found",
            },
        )

    batch = db.get(UploadBatch, batch_id)
    if batch is None or batch.learning_session_id != session_id:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "UPLOAD_BATCH_NOT_FOUND",
                "message": f"Upload batch {batch_id} not found in session {session_id}",
            },
        )

    # Refresh to get latest file_items
    db.refresh(batch)

    file_item_reads = []
    parsed_count = 0
    failed_count = 0
    for item in batch.file_items:
        if item.status == UploadFileItemStatusEnum.PARSED.value:
            parsed_count += 1
        elif item.status in (
            UploadFileItemStatusEnum.FAILED.value,
            UploadFileItemStatusEnum.REJECTED.value,
        ):
            failed_count += 1

        file_item_reads.append(UploadFileItemRead(
            fileItemId=str(item.id),
            fileName=item.file_name,
            fileSizeBytes=item.file_size_bytes,
            mimeType=item.mime_type,
            status=item.status,
            errorMessage=item.error_message,
            materialId=str(item.material_id) if item.material_id else None,
            createdAt=item.created_at,
        ))

    return UploadBatchRead(
        batchId=str(batch.id),
        title=batch.title,
        status=batch.status,
        fileItems=file_item_reads,
        totalCount=len(file_item_reads),
        parsedCount=parsed_count,
        failedCount=failed_count,
        createdAt=batch.created_at,
        completedAt=batch.completed_at,
    )


@router.patch(
    "/learning-sessions/{session_id}/upload-batches/{batch_id}/file-items/{file_item_id}",
    response_model=UploadFileItemRead,
    summary="更新上传文件项状态（解析成功/失败/拒绝）",
)
def update_upload_file_item(
    session_id: UUID,
    batch_id: UUID,
    file_item_id: UUID,
    body: UploadFileItemUpdate,
    db: Session = Depends(get_db_session),
) -> UploadFileItemRead:
    """更新上传文件项的解析状态。

    动作驱动语义 — 支持三种状态转换：
    - ``parsed``: 已解析成功，并创建资料研读材料，需提供 ``materialId``
    - ``failed``: 解析/OCR 失败，需提供 ``errorMessage``
    - ``rejected``: 输入不满足结构层门槛，需提供 ``errorMessage``

    更新文件项后自动重新计算批次级状态和 ``completedAt``。
    """
    from app.models.runtime import LearningSession

    session = db.get(LearningSession, session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": f"Learning session {session_id} not found",
            },
        )

    batch = db.get(UploadBatch, batch_id)
    if batch is None or batch.learning_session_id != session_id:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "UPLOAD_BATCH_NOT_FOUND",
                "message": f"Upload batch {batch_id} not found in session {session_id}",
            },
        )

    item = db.get(UploadFileItem, file_item_id)
    if item is None or item.batch_id != batch_id:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "UPLOAD_FILE_ITEM_NOT_FOUND",
                "message": f"File item {file_item_id} not found in batch {batch_id}",
            },
        )

    # Validate and apply the transition
    new_status = body.status
    if new_status == UploadFileItemStatusEnum.PARSED.value:
        if not body.material_id:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "UPLOAD_FILE_ITEM_MISSING_MATERIAL",
                    "message": "materialId is required when marking file item as parsed",
                },
            )
        # Verify material exists and belongs to same student as the learning session
        from app.models.runtime import Material  # noqa: PLC0415
        material = db.get(Material, body.material_id)
        if material is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "error": ErrorCode.MATERIAL_NOT_FOUND,
                    "message": f"Material '{body.material_id}' not found",
                },
            )
        if material.student_id != session.student_id:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": ErrorCode.MATERIAL_NOT_OWNED_BY_STUDENT,
                    "message": f"Material '{body.material_id}' does not belong to the session's student",
                },
            )
        item.status = UploadFileItemStatusEnum.PARSED.value
        item.material_id = body.material_id
        item.error_message = None
    elif new_status == UploadFileItemStatusEnum.FAILED.value:
        item.status = UploadFileItemStatusEnum.FAILED.value
        item.error_message = body.error_message or "解析失败"
        item.material_id = None
    elif new_status == UploadFileItemStatusEnum.REJECTED.value:
        item.status = UploadFileItemStatusEnum.REJECTED.value
        item.error_message = body.error_message or "输入不满足结构层门槛"
        item.material_id = None
    else:
        raise HTTPException(
            status_code=422,
            detail={
                "error": "UPLOAD_FILE_ITEM_INVALID_STATUS",
                "message": f"Invalid target status '{new_status}'. Must be one of: parsed, failed, rejected",
            },
        )

    # Recalculate batch-level status
    _recalculate_batch_status(db, batch)

    db.commit()
    db.refresh(item)

    return UploadFileItemRead(
        fileItemId=str(item.id),
        fileName=item.file_name,
        fileSizeBytes=item.file_size_bytes,
        mimeType=item.mime_type,
        status=item.status,
        errorMessage=item.error_message,
        materialId=str(item.material_id) if item.material_id else None,
        createdAt=item.created_at,
    )


# ─────────────────────────────────────────────────────────────
#  Internal helpers
# ─────────────────────────────────────────────────────────────


def _recalculate_batch_status(db: Session, batch: UploadBatch) -> None:
    """Recalculate batch-level status and completed_at based on file items.

    Called after any file item status transition.
    """
    db.refresh(batch)
    items = batch.file_items
    if not items:
        return

    all_terminal = True
    has_parsed = False
    has_failed_rejected = False
    has_in_progress = False

    for item in items:
        if item.status == UploadFileItemStatusEnum.PARSED.value:
            has_parsed = True
        elif item.status in (
            UploadFileItemStatusEnum.FAILED.value,
            UploadFileItemStatusEnum.REJECTED.value,
        ):
            has_failed_rejected = True
        else:
            has_in_progress = True
            all_terminal = False

    if has_in_progress:
        batch.status = UploadBatchStatusEnum.PROCESSING.value
        return

    if all_terminal and has_parsed and not has_failed_rejected:
        batch.status = UploadBatchStatusEnum.COMPLETED.value
    elif all_terminal and has_failed_rejected and not has_parsed:
        batch.status = UploadBatchStatusEnum.FAILED.value
    elif all_terminal and has_parsed and has_failed_rejected:
        batch.status = UploadBatchStatusEnum.PARTIAL_FAILED.value

    if all_terminal:
        batch.completed_at = datetime.now(timezone.utc)


def _enrich_from_session(
    db: Session,
    session_id: UUID,
    agents: list[TopLevelAgentView],
) -> None:
    """Pull live status from the session's latest AgentRun(s)."""
    from app.models.runtime import AgentRun, AgentRunStatus

    recent_runs = (
        db.query(AgentRun)
        .filter(
            AgentRun.learning_session_id == session_id,
            AgentRun.status.in_([
                AgentRunStatus.RUNNING,
                AgentRunStatus.COMPLETED,
                AgentRunStatus.PARTIAL_FAILED,
                AgentRunStatus.FAILED,
            ]),
        )
        .order_by(AgentRun.created_at.desc())
        .limit(5)
        .all()
    )

    if not recent_runs:
        return

    agent_map = {a.agent_type: a for a in agents}

    # Map mutation_scope → agent types that participated
    for run in recent_runs:
        mapped_type = _MUTATION_TO_AGENT_TYPE.get(run.mutation_scope.value if hasattr(run.mutation_scope, 'value') else str(run.mutation_scope))
        if mapped_type and mapped_type in agent_map:
            agent = agent_map[mapped_type]
            agent.participating = True
            if run.status == AgentRunStatus.RUNNING:
                agent.status = "active"
            elif run.status == AgentRunStatus.COMPLETED:
                agent.status = "completed"
                agent.latest_output = run.outcome_type or "生成完成"
            elif run.status in (AgentRunStatus.FAILED, AgentRunStatus.PARTIAL_FAILED):
                agent.status = "degraded"
                agent.latest_output = run.failure_summary or "执行中遇到问题"
