"""GovernanceCoordinator — Critic/Council 治理编排服务。

职责：
- 创建 CriticTask、CouncilTask、Owner 修订 Task
- 聚合 GovernanceReview
- 判断 Council 触发
- 管理版本血缘、幂等和并发控制
- 管理技术重试与治理修订次数隔离
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, func, text
from sqlalchemy.orm import Session

from app.agent_runtime.orchestration import (
    apply_run_transition,
    apply_task_transition,
    is_task_terminal,
    mark_run_completed,
    mark_run_partial_failed,
)
from app.models.resource_studio import (
    GovernanceReview,
    GovernanceReviewTask,
    ResourceStudioVersion,
)
from app.models.runtime import (
    AgentRun,
    AgentRunStatus,
    AgentTask,
    AgentTaskDependency,
    AgentTaskDependencyPolicy,
    AgentTaskStatus,
    AsyncTask,
    TaskKind,
    TaskStatus,
)

logger = logging.getLogger(__name__)


def _unmet_dependency_ids(db: Session, task: AgentTask) -> list[UUID]:
    """Return dependency task ids that do not satisfy their dependency policy.

    ``AgentTaskDependency`` rows are written when a governance task is created
    in ``pending_dependencies``.  Dispatch reads them before sending the task,
    so a dependency that never succeeded cannot be skipped silently.
    """
    dependencies = db.scalars(
        select(AgentTaskDependency).where(AgentTaskDependency.task_id == task.id)
    ).all()
    unmet: list[UUID] = []
    for dependency in dependencies:
        depends_on = db.get(AgentTask, dependency.depends_on_task_id)
        if dependency.dependency_policy == AgentTaskDependencyPolicy.ALL_SUCCESS:
            if depends_on is None or depends_on.status != AgentTaskStatus.COMPLETED:
                unmet.append(dependency.depends_on_task_id)
        elif depends_on is None or not is_task_terminal(depends_on.status):
            # ALLOW_PARTIAL only requires every dependency to reach a terminal
            # state; a failed dependency is tolerated by that policy.
            unmet.append(dependency.depends_on_task_id)
    return unmet


def _mark_governance_dispatch_failed(
    db: Session,
    task: AgentTask,
    *,
    stage: str,
    failure_type: str,
    error: str,
    message: str,
) -> None:
    """Persist a governance dispatch failure on AgentTask and AsyncTask."""
    now = datetime.now(timezone.utc)
    if not is_task_terminal(task.status):
        apply_task_transition(task, AgentTaskStatus.FAILED)
    task.error = {"message": error}
    task.failure_type = failure_type
    task.completed_at = now
    if task.async_task_id is not None:
        async_task = db.get(AsyncTask, task.async_task_id)
        if async_task is not None and async_task.status not in {
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        }:
            async_task.status = TaskStatus.FAILED
            async_task.stage = stage
            async_task.message = message
            async_task.error = error
            async_task.completed_at = now
    db.commit()


def _dispatch_celery_task(db: Session, task: AgentTask, task_name: str) -> bool:
    """Validate dependencies, dispatch a governance sub-task, persist failures.

    Uses send_task so the target worker doesn't need to be imported locally.
    A task created in ``pending_dependencies`` is queued only after every
    dependency is satisfied.  Dispatch failures are written to ``AgentTask``
    and ``AsyncTask`` instead of being dropped after a log line.
    """
    if task.status == AgentTaskStatus.PENDING_DEPENDENCIES:
        unmet = _unmet_dependency_ids(db, task)
        if unmet:
            error = (
                "dependency tasks did not complete successfully: "
                + ", ".join(str(depends_on_id) for depends_on_id in unmet)
            )
            _mark_governance_dispatch_failed(
                db,
                task,
                stage="dependency_not_satisfied",
                failure_type="dependency_not_satisfied",
                error=error,
                message="治理任务依赖未满足",
            )
            logger.warning(
                "Refusing to dispatch %s for AgentTask %s: %s",
                task_name,
                task.id,
                error,
            )
            return False
        apply_task_transition(task, AgentTaskStatus.QUEUED)
        db.commit()

    try:
        from app.agent_runtime.celery_app import celery_app

        celery_app.send_task(task_name, args=[str(task.id)])
        logger.info("Dispatched %s for AgentTask %s", task_name, task.id)
        return True
    except Exception as exc:
        logger.warning(
            "Failed to dispatch %s for AgentTask %s",
            task_name,
            task.id,
            exc_info=True,
        )
        _mark_governance_dispatch_failed(
            db,
            task,
            stage="dispatch_failed",
            failure_type="dispatch_failed",
            error=str(exc),
            message="治理任务派发失败",
        )
        return False


# ── Constants ─────────────────────────────────────────────────────

MAX_GOVERNANCE_REVISIONS = 2
"""治理修订次数上限。"""

MAX_TECHNICAL_ATTEMPTS = 3
"""技术重试次数上限（总共最多 3 次执行）。"""

CRITIC_PERSPECTIVES = ("fact_consistency", "resource_usability")
"""第一版两个 Critic 视角。"""

COUNCIL_CONFIDENCE_THRESHOLD = 0.8
"""Council 触发置信度门槛。"""


# ── Content hashing ───────────────────────────────────────────────


def compute_content_hash(
    resource_type: str,
    content: dict[str, Any] | None,
    citations: list[dict[str, Any]] | None,
) -> str:
    """计算规范化 resource_type + content + citations 的 SHA-256 哈希。"""
    normalized = json.dumps(
        {
            "resourceType": resource_type,
            "content": content if content else {},
            "citations": citations if citations else [],
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compute_snapshot_hash(snapshot: dict[str, Any] | None) -> str:
    """计算 review_input_snapshot 的 SHA-256 哈希。"""
    normalized = json.dumps(snapshot if snapshot else {}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ── Idempotency key helpers ───────────────────────────────────────


def build_critic_idempotency_key(
    run_id: UUID,
    resource_version_id: UUID,
    attempt: int,
    perspective: str,
) -> str:
    return f"{run_id}:{resource_version_id}:critic:{attempt}:{perspective}"


def build_council_idempotency_key(
    run_id: UUID,
    resource_version_id: UUID,
    attempt: int,
) -> str:
    return f"{run_id}:{resource_version_id}:council:{attempt}:summary"


def build_revision_idempotency_key(
    run_id: UUID,
    resource_version_id: UUID,
    attempt: int,
) -> str:
    return f"{run_id}:{resource_version_id}:revision:{attempt}:owner"


# ── GovernanceCoordinator ─────────────────────────────────────────


class GovernanceCoordinator:
    """治理编排协调器。"""

    def __init__(self, db: Session) -> None:
        self.db = db

    # ── Start review: create two CriticTasks ────────────────────────

    def start_review(
        self,
        agent_run: AgentRun,
        resource_version: ResourceStudioVersion,
        review_input_snapshot: dict[str, Any] | None = None,
        *,
        _depends_on_task_id: UUID | None = None,
    ) -> GovernanceReview:
        """创建两个 CriticTask 并启动治理审阅轮次。

        幂等：已存在该版本和 attempt 的 GovernanceReview 时返回已有记录。
        状态转换：Run -> governing, Version -> review_pending。

        Raises ValueError: review_input_snapshot is required (P1-7).

        _depends_on_task_id: If provided, CriticTasks will declare a dependency
          on this AgentTask (typically the resource generation task, P1-6).
          Falls back to reading from snapshot["agentTaskId"].
        """
        if review_input_snapshot is None:
            raise ValueError("review_input_snapshot is required for governance review")
        # Lock the resource version to prevent concurrent review creation
        self.db.execute(
            select(ResourceStudioVersion).where(
                ResourceStudioVersion.id == resource_version.id
            ).with_for_update()
        )

        # Idempotency check: find existing review for (resource_version, attempt=1)
        existing = self.db.scalar(
            select(GovernanceReview).where(
                GovernanceReview.resource_version_id == resource_version.id,
                GovernanceReview.attempt == 1,
            )
        )
        if existing is not None:
            logger.info("Review already exists for version %s, attempt 1", resource_version.id)
            return existing

        # Create GovernanceReview
        review = GovernanceReview(
            resource_version_id=resource_version.id,
            agent_run_id=agent_run.id,
            council_task_id=None,
            attempt=1,
            status="pending",
            failure_level=None,
            findings=None,
            revision_decision=None,
            reviewed_content_hash=resource_version.content_hash,
        )
        self.db.add(review)
        self.db.flush()

        # Create two CriticTasks
        critic_tasks: list[AgentTask] = []
        for perspective in CRITIC_PERSPECTIVES:
            idem_key = build_critic_idempotency_key(
                agent_run.id, resource_version.id, 1, perspective
            )
            # Check if task with this idempotency key already exists
            existing_task = self.db.scalar(
                select(AgentTask).where(AgentTask.idempotency_key == idem_key)
            )
            if existing_task is not None:
                logger.info("CriticTask already exists for %s", idem_key)
                continue

            async_task = AsyncTask(
                learning_session_id=agent_run.learning_session_id,
                kind=TaskKind.AGENT_TASK,
                status=TaskStatus.QUEUED,
                stage="queued",
                message=f"Critic 审阅 ({perspective}) 已排队",
                attempts=0,
                max_attempts=MAX_TECHNICAL_ATTEMPTS,
            )
            self.db.add(async_task)
            self.db.flush()

            critic_task = AgentTask(
                agent_run_id=agent_run.id,
                async_task_id=async_task.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.QUEUED,
                capability_set="learning_page_resource_artifact",
                idempotency_key=idem_key,
                input={
                    "perspective": perspective,
                    "resourceVersionId": str(resource_version.id),
                    "contentHash": resource_version.content_hash,
                    "reviewId": str(review.id),
                    "agentRunId": str(agent_run.id),
                },
                output={},
            )
            self.db.add(critic_task)
            self.db.flush()

            # Link to GovernanceReview
            gvt = GovernanceReviewTask(
                review_id=review.id,
                task_id=critic_task.id,
                role="critic",
                perspective=perspective,
            )
            self.db.add(gvt)

            # Add dependency on resource generation task (P1-6)
            depends_on_id = _depends_on_task_id or (
                UUID(review_input_snapshot["agentTaskId"])
                if review_input_snapshot and "agentTaskId" in review_input_snapshot
                else None
            )
            if depends_on_id is not None:
                dep = AgentTaskDependency(
                    task_id=critic_task.id,
                    depends_on_task_id=depends_on_id,
                    dependency_policy=AgentTaskDependencyPolicy.ALL_SUCCESS,
                )
                self.db.add(dep)

            critic_tasks.append(critic_task)

        # Update statuses
        review.status = "evaluating"
        resource_version.governance_status = "review_pending"
        if review_input_snapshot is not None:
            resource_version.review_input_snapshot = review_input_snapshot
            resource_version.review_input_snapshot_hash = compute_snapshot_hash(review_input_snapshot)

        # Transition run to governing
        if agent_run.status == AgentRunStatus.WAITING_FOR_GOVERNANCE:
            apply_run_transition(agent_run, AgentRunStatus.GOVERNING)

        self.db.commit()
        self.db.refresh(review)

        # Dispatch critic tasks; _dispatch_celery_task persists any failure.
        for critic_task in critic_tasks:
            _dispatch_celery_task(self.db, critic_task, "critic_agent.review")

        return review

    # ── Aggregate review results ──────────────────────────────────

    def aggregate_review(
        self,
        review: GovernanceReview,
    ) -> GovernanceReview:
        """聚合两个 CriticTask 的结果并决定下一步动作。

        使用事务锁防止并发聚合。返回更新后的 GovernanceReview。
        """
        # Lock the review row
        self.db.execute(
            select(GovernanceReview).where(
                GovernanceReview.id == review.id
            ).with_for_update()
        )

        # Re-read fresh data
        self.db.refresh(review)
        if review.status != "evaluating":
            logger.info("Review %s already completed (status=%s)", review.id, review.status)
            return review

        # Read both critic tasks
        gvt_rows = self.db.scalars(
            select(GovernanceReviewTask).where(
                GovernanceReviewTask.review_id == review.id
            )
        ).all()

        critic_tasks: dict[str, AgentTask] = {}
        for gvt in gvt_rows:
            task = self.db.get(AgentTask, gvt.task_id)
            if task is not None:
                critic_tasks[gvt.perspective] = task

        # Check if both critics have completed or failed
        all_done = all(
            t.status in (AgentTaskStatus.COMPLETED, AgentTaskStatus.FAILED)
            for t in critic_tasks.values()
        )
        if not all_done:
            logger.info("Not all critic tasks completed yet for review %s", review.id)
            return review

        # Extract outputs
        findings: dict[str, Any] = {"critics": {}}
        failure_levels: list[str] = []
        revision_decisions: list[str] = []
        all_passed = True
        needs_council = False
        hard_constraint_failed = False
        technical_failure_count = 0

        for perspective, task in critic_tasks.items():
            output = task.output or {}
            if task.status == AgentTaskStatus.COMPLETED:
                critic_result = output.get("criticReviewResult", {})
                findings["critics"][perspective] = critic_result

                if critic_result.get("hardConstraintResult") == "failed":
                    hard_constraint_failed = True

                if critic_result.get("revisionDecision") != "pass":
                    all_passed = False

                if critic_result.get("failureLevel"):
                    failure_levels.append(critic_result["failureLevel"])

                if critic_result.get("revisionDecision"):
                    revision_decisions.append(critic_result["revisionDecision"])

                if critic_result.get("needsCouncil"):
                    needs_council = True

                # Check low confidence
                confidence = critic_result.get("confidence", 1.0)
                if confidence < COUNCIL_CONFIDENCE_THRESHOLD:
                    needs_council = True
            else:
                # Critic task failed technically (P1-5: technical failure isolation)
                technical_failure_count += 1
                findings["critics"][perspective] = {
                    "status": "failed",
                    "error": task.error,
                    "failureType": task.failure_type,
                }

        # Determine the overall failure level
        overall_failure_level: str | None = None
        if hard_constraint_failed:
            overall_failure_level = "critical"
        elif "critical" in failure_levels:
            overall_failure_level = "critical"
        elif "moderate" in failure_levels:
            overall_failure_level = "moderate"
        elif "minor" in failure_levels:
            overall_failure_level = "minor"

        # Determine revision decision (P1-4: hard constraint → block, P1-5: tech fail isolation)
        has_any_critic_failed_technically = technical_failure_count > 0
        all_critics_failed_technically = technical_failure_count == len(critic_tasks)

        if all_critics_failed_technically:
            # All critics failed technically — governance unavailable
            revision_decision = "critic_unavailable"
        elif hard_constraint_failed:
            # Hard constraint failure — skip Council, directly block (P1-4)
            revision_decision = "block"
        elif has_any_critic_failed_technically:
            # P1-5: Any required critic technical failure → cannot pass
            revision_decision = "critic_unavailable"
        elif needs_council:
            # Low confidence or critic-flagged needs_council — escalate to Council
            revision_decision = "needs_council"
        elif not all_passed:
            revision_decision = "owner_revision"
        else:
            revision_decision = "pass"

        # Check for conflict between critics (skip if technical failure dominates)
        if not all_critics_failed_technically and not hard_constraint_failed:
            if self._has_critic_conflict(findings["critics"]):
                needs_council = True
                revision_decision = "needs_council"

        # Update review
        review.findings = findings
        review.failure_level = overall_failure_level
        review.revision_decision = revision_decision

        if revision_decision == "pass":
            # P0-4: Both critics passed — complete the run and activate the version.
            agent_run = self.db.get(AgentRun, review.agent_run_id)
            resource_version = self.db.get(ResourceStudioVersion, review.resource_version_id)
            if agent_run and resource_version:
                self.finish_run(agent_run, resource_version, review)
            else:
                # Fallback: set statuses directly if agent_run/version vanished
                review.status = "passed"
                review.completed_at = datetime.now(timezone.utc)
                self.db.commit()
        elif revision_decision == "needs_council":
            review.status = "council_pending"
        elif revision_decision == "owner_revision":
            review.status = "revision_required"
        # ── Triple-state sync: GovernanceReview + ResourceStudioVersion + AgentRun ──
        agent_run = self.db.get(AgentRun, review.agent_run_id)
        resource_version = self.db.get(ResourceStudioVersion, review.resource_version_id)

        if revision_decision == "needs_council":
            review.status = "council_pending"
            if resource_version is not None:
                resource_version.governance_status = "council_pending"
        elif revision_decision == "owner_revision":
            review.status = "revision_required"
            if resource_version is not None:
                resource_version.governance_status = "revision_required"
        elif revision_decision == "block":
            review.status = "blocked"
            review.completed_at = datetime.now(timezone.utc)
            if resource_version is not None:
                resource_version.governance_status = "governance_blocked"
            if agent_run is not None:
                mark_run_partial_failed(
                    agent_run,
                    failure_type="governance_blocked",
                    failure_summary="Critic 硬约束阻断",
                )
        elif revision_decision == "critic_unavailable":
            review.status = "critic_unavailable"
            review.completed_at = datetime.now(timezone.utc)
            if resource_version is not None:
                resource_version.governance_status = "critic_unavailable"
            if agent_run is not None:
                mark_run_partial_failed(
                    agent_run,
                    failure_type="critic_unavailable",
                    failure_summary="Critic 全部技术失败 — 治理不可用",
                )

        self.db.commit()
        self.db.refresh(review)
        return review

    # ── Council creation ───────────────────────────────────────────

    def create_council_task(
        self,
        review: GovernanceReview,
        agent_run: AgentRun,
        resource_version: ResourceStudioVersion,
    ) -> AgentTask | None:
        """创建 CouncilTask（仅在需要 Council 时调用）。

        幂等：已存在对应 council_task_id 时直接返回。
        """
        if review.council_task_id is not None:
            existing = self.db.get(AgentTask, review.council_task_id)
            if existing is not None:
                return existing

        idem_key = build_council_idempotency_key(
            agent_run.id, resource_version.id, review.attempt
        )
        existing_task = self.db.scalar(
            select(AgentTask).where(AgentTask.idempotency_key == idem_key)
        )
        if existing_task is not None:
            review.council_task_id = existing_task.id
            self.db.commit()
            return existing_task

        async_task = AsyncTask(
            learning_session_id=agent_run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            message="Council 协商已排队",
            attempts=0,
            max_attempts=MAX_TECHNICAL_ATTEMPTS,
        )
        self.db.add(async_task)
        self.db.flush()

        council_task = AgentTask(
            agent_run_id=agent_run.id,
            async_task_id=async_task.id,
            agent_type="council_agent",
            task_name="council_summary",
            status=AgentTaskStatus.PENDING_DEPENDENCIES,
            capability_set="learning_page_resource_artifact",
            idempotency_key=idem_key,
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(resource_version.id),
                "contentHash": resource_version.content_hash,
                "attempt": review.attempt,
                "findings": review.findings,
            },
            output={},
        )
        self.db.add(council_task)
        self.db.flush()

        # Add dependencies on both critic tasks
        gvt_rows = self.db.scalars(
            select(GovernanceReviewTask).where(
                GovernanceReviewTask.review_id == review.id
            )
        ).all()
        for gvt in gvt_rows:
            dep = AgentTaskDependency(
                task_id=council_task.id,
                depends_on_task_id=gvt.task_id,
                dependency_policy=AgentTaskDependencyPolicy.ALL_SUCCESS,
            )
            self.db.add(dep)

        review.council_task_id = council_task.id
        resource_version.governance_status = "council_pending"

        self.db.commit()
        self.db.refresh(council_task)

        # Dispatch council task; _dispatch_celery_task persists any failure.
        _dispatch_celery_task(self.db, council_task, "council_agent.adjudicate")

        return council_task

    # ── Owner revision ───────────────────────────────────────────────

    def create_revision_task(
        self,
        review: GovernanceReview,
        agent_run: AgentRun,
        resource_version: ResourceStudioVersion,
    ) -> AgentTask | None:
        """创建 Owner 修订 Task。

        在修订次数未超限时调用。超过 MAX_GOVERNANCE_REVISIONS 则标记为 governance_blocked。
        """
        if resource_version.revision_number >= MAX_GOVERNANCE_REVISIONS:
            logger.warning(
                "Revision limit reached for version %s (revision_number=%d)",
                resource_version.id,
                resource_version.revision_number,
            )
            resource_version.governance_status = "governance_blocked"
            mark_run_partial_failed(
                agent_run,
                failure_type="governance_blocked",
                failure_summary="治理修订次数已达上限",
            )
            review.status = "blocked"
            review.completed_at = datetime.now(timezone.utc)
            self.db.commit()
            return None

        idem_key = build_revision_idempotency_key(
            agent_run.id, resource_version.id, review.attempt
        )
        existing_task = self.db.scalar(
            select(AgentTask).where(AgentTask.idempotency_key == idem_key)
        )
        if existing_task is not None:
            return existing_task

        async_task = AsyncTask(
            learning_session_id=agent_run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            message="Owner 修订已排队",
            attempts=0,
            max_attempts=MAX_TECHNICAL_ATTEMPTS,
        )
        self.db.add(async_task)
        self.db.flush()

        revision_task = AgentTask(
            agent_run_id=agent_run.id,
            async_task_id=async_task.id,
            agent_type="resource_generation_agent",
            task_name="owner_revision",
            status=AgentTaskStatus.PENDING_DEPENDENCIES,
            capability_set="learning_page_resource_artifact",
            idempotency_key=idem_key,
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(resource_version.id),
                "parentVersionId": str(resource_version.id),
                "findings": review.findings,
                "revisionNumber": resource_version.revision_number + 1,
            },
            output={},
        )
        self.db.add(revision_task)
        self.db.flush()

        # Add dependency on critic tasks (or council task if present)
        if review.council_task_id is not None:
            dep = AgentTaskDependency(
                task_id=revision_task.id,
                depends_on_task_id=review.council_task_id,
                dependency_policy=AgentTaskDependencyPolicy.ALL_SUCCESS,
            )
            self.db.add(dep)
        else:
            gvt_rows = self.db.scalars(
                select(GovernanceReviewTask).where(
                    GovernanceReviewTask.review_id == review.id
                )
            ).all()
            for gvt in gvt_rows:
                dep = AgentTaskDependency(
                    task_id=revision_task.id,
                    depends_on_task_id=gvt.task_id,
                    dependency_policy=AgentTaskDependencyPolicy.ALL_SUCCESS,
                )
                self.db.add(dep)

        self.db.commit()
        self.db.refresh(revision_task)

        # Dispatch revision task; _dispatch_celery_task persists any failure.
        _dispatch_celery_task(self.db, revision_task, "revision_agent.revise")

        return revision_task

    # ── Finish run after governance passed ──────────────────────────

    def finish_run(
        self,
        agent_run: AgentRun,
        resource_version: ResourceStudioVersion,
        review: GovernanceReview,
    ) -> None:
        """治理通过后完成 AgentRun。"""
        mark_run_completed(agent_run, outcome_type="governance_passed")
        resource_version.governance_status = "active"
        review.status = "passed"
        review.completed_at = datetime.now(timezone.utc)
        self.db.commit()

    # ── Council decision handler ────────────────────────────────────

    def handle_council_decision(
        self,
        review: GovernanceReview,
        agent_run: AgentRun,
        resource_version: ResourceStudioVersion,
        council_decision: dict[str, Any],
    ) -> str:
        """处理 Council 裁决结果。

        返回 next_action: "pass" | "revise" | "block"
        """
        # Lock review and version
        self.db.execute(
            select(GovernanceReview).where(
                GovernanceReview.id == review.id
            ).with_for_update()
        )
        self.db.execute(
            select(ResourceStudioVersion).where(
                ResourceStudioVersion.id == resource_version.id
            ).with_for_update()
        )

        review.council_decision = council_decision
        # Map council output: finalDecision (from worker) or legacy "decision"
        decision = council_decision.get("finalDecision") or council_decision.get("decision", "partial_regenerate")

        if decision == "pass":
            self.finish_run(agent_run, resource_version, review)
            return "pass"
        elif decision in ("owner_revision", "partial_regenerate"):
            review.status = "revision_required"
            resource_version.governance_status = "revision_required"
            self.db.commit()
            return "revise"
        else:
            review.status = "blocked"
            review.completed_at = datetime.now(timezone.utc)
            resource_version.governance_status = "governance_blocked"
            mark_run_partial_failed(
                agent_run,
                failure_type="governance_blocked",
                failure_summary="Council 确认阻断",
            )
            self.db.commit()
            return "block"

    # ── Start next review for new version ──────────────────────────

    def start_next_review(
        self,
        agent_run: AgentRun,
        old_version: ResourceStudioVersion,
        new_version: ResourceStudioVersion,
        review_input_snapshot: dict[str, Any] | None = None,
    ) -> GovernanceReview:
        """为新修订版本启动下一轮治理审阅。"""
        next_attempt = old_version.revision_number + 1

        # Lock new version
        self.db.execute(
            select(ResourceStudioVersion).where(
                ResourceStudioVersion.id == new_version.id
            ).with_for_update()
        )

        existing = self.db.scalar(
            select(GovernanceReview).where(
                GovernanceReview.resource_version_id == new_version.id,
                GovernanceReview.attempt == next_attempt,
            )
        )
        if existing is not None:
            return existing

        review = GovernanceReview(
            resource_version_id=new_version.id,
            agent_run_id=agent_run.id,
            attempt=next_attempt,
            status="pending",
            reviewed_content_hash=new_version.content_hash,
        )
        self.db.add(review)
        self.db.flush()

        critic_tasks: list[AgentTask] = []
        for perspective in CRITIC_PERSPECTIVES:
            idem_key = build_critic_idempotency_key(
                agent_run.id, new_version.id, next_attempt, perspective
            )
            existing_task = self.db.scalar(
                select(AgentTask).where(AgentTask.idempotency_key == idem_key)
            )
            if existing_task is not None:
                continue

            async_task = AsyncTask(
                learning_session_id=agent_run.learning_session_id,
                kind=TaskKind.AGENT_TASK,
                status=TaskStatus.QUEUED,
                attempts=0,
                max_attempts=MAX_TECHNICAL_ATTEMPTS,
            )
            self.db.add(async_task)
            self.db.flush()

            critic_task = AgentTask(
                agent_run_id=agent_run.id,
                async_task_id=async_task.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.QUEUED,
                capability_set="learning_page_resource_artifact",
                idempotency_key=idem_key,
                input={
                    "perspective": perspective,
                    "resourceVersionId": str(new_version.id),
                    "contentHash": new_version.content_hash,
                    "reviewId": str(review.id),
                    "agentRunId": str(agent_run.id),
                },
                output={},
            )
            self.db.add(critic_task)
            self.db.flush()

            gvt = GovernanceReviewTask(
                review_id=review.id,
                task_id=critic_task.id,
                role="critic",
                perspective=perspective,
            )
            self.db.add(gvt)
            critic_tasks.append(critic_task)

        review.status = "evaluating"
        new_version.governance_status = "review_pending"
        if review_input_snapshot is not None:
            new_version.review_input_snapshot = review_input_snapshot
            new_version.review_input_snapshot_hash = compute_snapshot_hash(review_input_snapshot)

        self.db.commit()
        self.db.refresh(review)

        # Dispatch next-round critic tasks to Celery (P0-3)
        for critic_task in critic_tasks:
            _dispatch_celery_task(self.db, critic_task, "critic_agent.review")

        return review

    # ── Internal helpers ─────────────────────────────────────────────

    @staticmethod
    def _has_critic_conflict(critics: dict[str, Any]) -> bool:
        """检测两个 Critic 是否对同一关键结论给出互斥判断。"""
        perspectives = list(critics.keys())
        if len(perspectives) < 2:
            return False

        p1 = critics.get(CRITIC_PERSPECTIVES[0], {})
        p2 = critics.get(CRITIC_PERSPECTIVES[1], {})

        # Check for conflicting revision decisions
        d1 = p1.get("revisionDecision", "pass")
        d2 = p2.get("revisionDecision", "pass")
        if d1 != d2 and d1 != "pass" and d2 != "pass":
            return True

        # Check for conflicting failure levels
        f1 = p1.get("failureLevel")
        f2 = p2.get("failureLevel")
        if f1 and f2 and f1 != f2:
            return True

        return False
