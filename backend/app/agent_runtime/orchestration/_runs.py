"""Agent run DB operations — creation, cancellation, status transitions.

Every function in this module owns the corresponding SQL writes.
The caller (route handler or Celery worker) is responsible for the
DB session lifecycle.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.action_registry import (
    ACTION_GENERATE_CONCEPT_EXPLANATION,
    require_system_action,
)
from app.agent_runtime.capabilities import require_capability_set
from app.agent_runtime.orchestration._event_log import append_event, event_exists
from app.agent_runtime.orchestration._state_machine import (
    active_statuses,
    assert_can_cancel,
    is_terminal,
    transition,
)
from app.agent_runtime.orchestration._task_state_machine import (
    is_terminal as is_task_terminal,
    transition_task,
)
from app.models.runtime import (
    AgentRun,
    AgentRunIntent,
    AgentRunMutationScope,
    AgentRunStatus,
    AgentRunTriggerType,
    AgentTask,
    AgentTaskStatus,
    AsyncTask,
    NodeConversation,
    NodeConversationMessage,
    NodeConversationMessageRole,
    NodeConversationMessageStatus,
    TaskKind,
    TaskStatus,
)


# ── Exception ─────────────────────────────────────────────────────


class AgentRunCancelledError(Exception):
    """Raised when cooperative cancellation is detected — do not mark as failed."""


# ── Single-writer status transitions ──────────────────────────────


def apply_run_transition(
    run: AgentRun,
    target: AgentRunStatus,
) -> AgentRunStatus:
    """Apply a legal ``AgentRun`` status transition to an ORM instance.

    This is the only place runtime code mutates ``AgentRun.status``.
    The caller owns the DB transaction/commit, so governance services
    can group the status change with review/version updates.
    """
    run.status = transition(run.status, target)
    return run.status


def apply_task_transition(
    task: AgentTask,
    target: AgentTaskStatus,
) -> AgentTaskStatus:
    """Apply a legal ``AgentTask`` status transition to an ORM instance.

    This is the only place runtime code mutates ``AgentTask.status``.
    The caller owns the DB transaction/commit.
    """
    task.status = transition_task(task.status, target)
    return task.status


def mark_run_completed(
    run: AgentRun,
    *,
    outcome_type: str | None = None,
    completed_at: datetime | None = None,
) -> None:
    """Transition *run* to COMPLETED and record completion metadata.

    Re-entering the same terminal status is an idempotent no-op: a
    duplicated worker callback must not fail after the run finished.
    """
    if run.status == AgentRunStatus.COMPLETED:
        if outcome_type is not None:
            run.outcome_type = outcome_type
        return
    apply_run_transition(run, AgentRunStatus.COMPLETED)
    if outcome_type is not None:
        run.outcome_type = outcome_type
    run.completed_at = completed_at or datetime.now(timezone.utc)


def mark_run_partial_failed(
    run: AgentRun,
    *,
    failure_type: str,
    failure_summary: str,
    completed_at: datetime | None = None,
) -> None:
    """Transition *run* to PARTIAL_FAILED and record failure metadata.

    Used by governance terminal paths (blocked / unavailable) where the
    run produced no publishable artifact but did not crash outright.
    Re-entering the same terminal status is an idempotent no-op.
    """
    if run.status == AgentRunStatus.PARTIAL_FAILED:
        run.failure_type = failure_type
        run.failure_summary = failure_summary
        return
    apply_run_transition(run, AgentRunStatus.PARTIAL_FAILED)
    run.failure_type = failure_type
    run.failure_summary = failure_summary
    run.completed_at = completed_at or datetime.now(timezone.utc)


# ── Run creation ──────────────────────────────────────────────────


def create_concept_explanation_run(
    db: Session,
    *,
    learning_session_id: UUID,
    learning_path_node_id: UUID,
    prompt: str,
    source_message_id: UUID | None = None,
) -> tuple[AgentRun, AgentTask, AsyncTask]:
    """Create a produce_artifact run and enqueueable resource_generation task."""
    action = require_system_action(ACTION_GENERATE_CONCEPT_EXPLANATION)
    trigger_ref_type = "node_conversation_message"
    if trigger_ref_type not in action.trigger_ref_types:
        raise ValueError(
            f"system action {action.action_type!r} does not accept trigger ref "
            f"type {trigger_ref_type!r}"
        )
    capability = require_capability_set(action.capability_set)
    trigger_message = (
        _require_source_message(db, source_message_id, learning_session_id, learning_path_node_id)
        if source_message_id
        else _create_user_node_message(
            db,
            learning_session_id=learning_session_id,
            learning_path_node_id=learning_path_node_id,
            content=prompt,
        )
    )
    _cancel_active_conflicting_runs(
        db,
        learning_session_id=learning_session_id,
        mutation_scope=AgentRunMutationScope.RESOURCE_STUDIO,
        mutation_ref_type="learning_path_node",
        mutation_ref_id=learning_path_node_id,
    )

    run = AgentRun(
        learning_session_id=learning_session_id,
        learning_path_node_id=learning_path_node_id,
        trigger_type=AgentRunTriggerType.CONVERSATION_TURN,
        trigger_ref_type="node_conversation_message",
        trigger_ref_id=trigger_message.id,
        action_type=action.action_type,
        run_intent=AgentRunIntent(action.run_intent),
        mutation_scope=AgentRunMutationScope(action.mutation_scope),
        mutation_ref_type="learning_path_node",
        mutation_ref_id=learning_path_node_id,
        capability_set=capability.name,
        status=AgentRunStatus.RUNNING,
        started_at=datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()

    async_task = AsyncTask(
        learning_session_id=learning_session_id,
        kind=TaskKind.AGENT_TASK,
        status=TaskStatus.QUEUED,
        stage="queued",
        message="补充讲解卡生成任务已排队",
        payload={
            "agentRunId": str(run.id),
            "learningPathNodeId": str(learning_path_node_id),
        },
        attempts=0,
        max_attempts=3,
    )
    db.add(async_task)
    db.flush()

    task = AgentTask(
        agent_run_id=run.id,
        async_task_id=async_task.id,
        agent_type="resource_generation_agent",
        task_name="generate_concept_explanation",
        status=AgentTaskStatus.QUEUED,
        capability_set=capability.name,
        input={
            "mode": "saved_message" if source_message_id else "direct_generation",
            "learningSessionId": str(learning_session_id),
            "learningPathNodeId": str(learning_path_node_id),
            "prompt": prompt,
            "sourceMessageId": str(source_message_id) if source_message_id else None,
        },
        output={},
        error={},
        retry_policy="celery_auto",
    )
    db.add(task)
    db.flush()
    trigger_message.agent_run_id = run.id
    async_task.payload = {**(async_task.payload or {}), "agentTaskId": str(task.id)}
    append_event(
        db,
        run.id,
        "turn_started",
        message="已开始生成补充讲解卡",
        status=run.status,
    )
    db.commit()
    db.refresh(run)
    db.refresh(task)
    db.refresh(async_task)
    return run, task, async_task


# ── Cancellation ──────────────────────────────────────────────────


def cancel_agent_run(db: Session, run_id: UUID) -> AgentRun:
    """Cancel an agent run and all its in-flight tasks."""
    run = db.get(AgentRun, run_id)
    if run is None:
        raise LookupError("agent run not found")
    if is_terminal(run.status):
        return run
    assert_can_cancel(run.status)
    now = datetime.now(timezone.utc)
    apply_run_transition(run, AgentRunStatus.CANCELLED)
    run.cancelled_at = now
    run.completed_at = now
    for task in run.tasks:
        if is_task_terminal(task.status):
            continue
        apply_task_transition(task, AgentTaskStatus.CANCELLED)
        task.cancelled_at = now
        task.completed_at = now
        if task.async_task_id:
            async_task = db.get(AsyncTask, task.async_task_id)
            if async_task and async_task.status not in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}:
                async_task.status = TaskStatus.CANCELLED
                async_task.stage = "cancelled"
                async_task.message = "用户已停止生成"
                async_task.completed_at = now
    if not event_exists(db, run.id, "turn_stopped"):
        append_event(
            db,
            run.id,
            "turn_stopped",
            message="已停止生成",
            status=AgentRunStatus.CANCELLED,
        )
    db.commit()
    db.refresh(run)
    return run


def check_cancelled(run: AgentRun, task: AgentTask, async_task: AsyncTask | None) -> None:
    """Raise ``AgentRunCancelledError`` if any of the entities was cancelled.

    Called by workers at cooperative cancellation points to avoid
    overwriting cancelled status with in-flight progress.
    """
    if run.status == AgentRunStatus.CANCELLED or task.status == AgentTaskStatus.CANCELLED:
        raise AgentRunCancelledError("agent run was cancelled")
    if async_task is not None and async_task.status == TaskStatus.CANCELLED:
        raise AgentRunCancelledError("async task was cancelled")


# ── Status transitions (called by workers) ────────────────────────


def transition_run_to_running(
    db: Session,
    run: AgentRun,
    task: AgentTask,
    async_task: AsyncTask | None,
) -> None:
    """Mark run/task/async_task as RUNNING with cooperative cancellation guard."""
    # Re-fetch from DB to detect cross-session cancellation
    db.expire(run)
    db.refresh(run)
    check_cancelled(run, task, async_task)
    db.expire(task)
    db.refresh(task)
    check_cancelled(run, task, async_task)
    if async_task is not None:
        db.expire(async_task)
        db.refresh(async_task)
        check_cancelled(run, task, async_task)

    now = datetime.now(timezone.utc)
    apply_run_transition(run, AgentRunStatus.RUNNING)
    if run.started_at is None:
        run.started_at = now
    apply_task_transition(task, AgentTaskStatus.RUNNING)
    task.started_at = task.started_at or now
    if async_task is not None:
        async_task.status = TaskStatus.RUNNING
        async_task.stage = "generating_concept_explanation"
        async_task.message = "正在生成补充讲解卡"
        async_task.started_at = async_task.started_at or now
        async_task.attempts = (async_task.attempts or 0) + 1
    if not event_exists(db, run.id, "turn_started"):
        append_event(
            db,
            run.id,
            "turn_started",
            message="已开始生成补充讲解卡",
            status=AgentRunStatus.RUNNING,
        )
    db.commit()


def transition_task_to_completed(
    db: Session,
    task: AgentTask,
    async_task: AsyncTask | None,
    result: dict[str, Any],
) -> bool:
    """Mark task/async_task as COMPLETED without ending the run.

    Used by governance-aware workers that separate task completion from
    run completion. The run remains active so governance tasks can be
    mounted. Returns ``False`` when the task was cancelled concurrently and
    no completion was written.
    """
    fresh_task = db.get(AgentTask, task.id)
    if fresh_task is None or fresh_task.status == AgentTaskStatus.CANCELLED:
        db.commit()
        return False
    if async_task is not None:
        fresh_at = db.get(AsyncTask, async_task.id)
        if fresh_at is None or fresh_at.status == TaskStatus.CANCELLED:
            db.commit()
            return False

    now = datetime.now(timezone.utc)
    apply_task_transition(task, AgentTaskStatus.COMPLETED)
    task.output = result
    task.completed_at = now
    if async_task is not None:
        async_task.status = TaskStatus.COMPLETED
        async_task.stage = "artifact_created"
        async_task.message = "资源生成完成"
        async_task.result = result
        async_task.completed_at = now
    db.commit()
    return True


def transition_task_to_running(
    db: Session,
    task: AgentTask,
    async_task: AsyncTask | None,
) -> None:
    """Mark task/async_task as RUNNING without touching run status.

    Used by governance sub-tasks (Critic, Council) that execute under
    an existing GOVERNING run. The run status stays unchanged.
    """
    fresh_task = db.get(AgentTask, task.id)
    if fresh_task is None or fresh_task.status == AgentTaskStatus.CANCELLED:
        db.commit()
        return
    if async_task is not None:
        fresh_at = db.get(AsyncTask, async_task.id)
        if fresh_at is None or fresh_at.status == TaskStatus.CANCELLED:
            db.commit()
            return

    now = datetime.now(timezone.utc)
    apply_task_transition(task, AgentTaskStatus.RUNNING)
    task.started_at = task.started_at or now
    if async_task is not None:
        async_task.status = TaskStatus.RUNNING
        async_task.started_at = async_task.started_at or now
        async_task.attempts = (async_task.attempts or 0) + 1
    db.commit()


def transition_task_to_failed(
    db: Session,
    task: AgentTask,
    async_task: AsyncTask | None,
    exc: Exception,
    *,
    failure_type: str | None = None,
) -> None:
    """Mark task/async_task as FAILED without touching run status.

    Used by governance sub-tasks (Critic, Council) that must not end
    the parent GOVERNING run. The aggregate_review method handles
    run-level status changes.
    """
    fresh_task = db.get(AgentTask, task.id)
    if fresh_task is None or fresh_task.status == AgentTaskStatus.CANCELLED:
        db.commit()
        return
    if async_task is not None:
        fresh_at = db.get(AsyncTask, async_task.id)
        if fresh_at is None or fresh_at.status == TaskStatus.CANCELLED:
            db.commit()
            return

    now = datetime.now(timezone.utc)
    message = str(exc)
    apply_task_transition(task, AgentTaskStatus.FAILED)
    task.failure_type = failure_type
    task.error = {"message": message}
    task.completed_at = now
    if async_task is not None:
        async_task.status = TaskStatus.FAILED
        async_task.stage = "governance_task_failed"
        async_task.message = f"治理子任务失败: {message[:200]}"
        async_task.error = message
        async_task.completed_at = now
    db.commit()


def transition_run_to_waiting_for_governance(
    db: Session,
    run: AgentRun,
) -> None:
    """Transition run from running to waiting_for_governance after resource generation.

    This allows governance tasks (Critic, Council, revision) to be created
    on the same run. Does not end the run.
    """
    fresh_run = db.get(AgentRun, run.id)
    if fresh_run is None or fresh_run.status == AgentRunStatus.CANCELLED:
        db.commit()
        return
    apply_run_transition(run, AgentRunStatus.WAITING_FOR_GOVERNANCE)
    db.commit()


def transition_run_to_failed(
    db: Session,
    run: AgentRun,
    task: AgentTask,
    async_task: AsyncTask | None,
    exc: Exception,
    *,
    failure_type: str | None = None,
) -> None:
    """Mark run/task/async_task as FAILED.

    Cancellation guard: if the run was cancelled between the last
    guard check and this write, skip the transition to preserve the
    cancelled status.
    """
    fresh_run = db.get(AgentRun, run.id)
    if fresh_run is None or fresh_run.status == AgentRunStatus.CANCELLED:
        db.commit()
        return
    fresh_task = db.get(AgentTask, task.id)
    if fresh_task is None or fresh_task.status == AgentTaskStatus.CANCELLED:
        db.commit()
        return
    if async_task is not None:
        fresh_at = db.get(AsyncTask, async_task.id)
        if fresh_at is None or fresh_at.status == TaskStatus.CANCELLED:
            db.commit()
            return

    now = datetime.now(timezone.utc)
    message = str(exc)
    apply_task_transition(task, AgentTaskStatus.FAILED)
    task.failure_type = failure_type
    task.error = {"message": message}
    task.completed_at = now
    if async_task is not None:
        async_task.status = TaskStatus.FAILED
        async_task.stage = "generation_failed"
        async_task.message = "补充讲解卡生成失败"
        async_task.error = message
        async_task.completed_at = now
    apply_run_transition(run, AgentRunStatus.FAILED)
    run.failure_type = failure_type
    run.failure_summary = message
    run.completed_at = now
    if not event_exists(db, run.id, "turn_failed"):
        append_event(
            db,
            run.id,
            "turn_failed",
            message=message or "补充讲解卡生成失败",
            status=AgentRunStatus.FAILED,
        )
    db.commit()


# ── Dispatch result ───────────────────────────────────────────────


def mark_dispatch_result(
    db: Session,
    *,
    agent_task_id: UUID,
    celery_task_id: str | None,
    error: str | None = None,
) -> None:
    """Record Celery dispatch outcome (success or transient failure)."""
    task = db.get(AgentTask, agent_task_id)
    if task is None:
        return
    async_task = db.get(AsyncTask, task.async_task_id) if task.async_task_id else None
    run = db.get(AgentRun, task.agent_run_id)
    if error:
        now = datetime.now(timezone.utc)
        apply_task_transition(task, AgentTaskStatus.FAILED)
        task.error = {"message": error}
        task.failure_type = "transient"
        task.completed_at = now
        if async_task is not None:
            async_task.status = TaskStatus.FAILED
            async_task.stage = "dispatch_failed"
            async_task.message = "补充讲解卡任务派发失败"
            async_task.error = error
            async_task.completed_at = now
        if run is not None:
            apply_run_transition(run, AgentRunStatus.FAILED)
            run.failure_type = "transient"
            run.failure_summary = error
            run.completed_at = now
            if not event_exists(db, run.id, "turn_failed"):
                append_event(
                    db,
                    run.id,
                    "turn_failed",
                    message=error,
                    status=AgentRunStatus.FAILED,
                )
    elif async_task is not None:
        async_task.celery_task_id = celery_task_id
    db.commit()


# ── Internal helpers ──────────────────────────────────────────────


def _cancel_active_conflicting_runs(
    db: Session,
    *,
    learning_session_id: UUID,
    mutation_scope: AgentRunMutationScope,
    mutation_ref_type: str,
    mutation_ref_id: UUID,
) -> None:
    """Cancel all runs in the same mutation scope before creating a new one."""
    rows = db.scalars(
        select(AgentRun).where(
            AgentRun.learning_session_id == learning_session_id,
            AgentRun.mutation_scope == mutation_scope,
            AgentRun.mutation_ref_type == mutation_ref_type,
            AgentRun.mutation_ref_id == mutation_ref_id,
            AgentRun.status.in_(list(active_statuses())),
        )
    ).all()
    now = datetime.now(timezone.utc)
    for row in rows:
        apply_run_transition(row, AgentRunStatus.CANCELLED)
        row.cancelled_at = now
        row.completed_at = now
        for task in row.tasks:
            if is_task_terminal(task.status):
                continue
            apply_task_transition(task, AgentTaskStatus.CANCELLED)
            task.cancelled_at = now
            task.completed_at = now
            if task.async_task_id:
                async_task = db.get(AsyncTask, task.async_task_id)
                if async_task and async_task.status not in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}:
                    async_task.status = TaskStatus.CANCELLED
                    async_task.stage = "cancelled"
                    async_task.message = "用户已停止生成"
                    async_task.completed_at = now
        append_event(
            db,
            row.id,
            "turn_stopped",
            message="已停止生成",
            status=AgentRunStatus.CANCELLED,
        )


def _get_or_create_node_conversation(
    db: Session,
    *,
    learning_session_id: UUID,
    learning_path_node_id: UUID,
) -> NodeConversation:
    existing = db.scalar(
        select(NodeConversation).where(
            NodeConversation.learning_session_id == learning_session_id,
            NodeConversation.learning_path_node_id == learning_path_node_id,
        )
    )
    if existing is not None:
        return existing
    conversation = NodeConversation(
        learning_session_id=learning_session_id,
        learning_path_node_id=learning_path_node_id,
        status="active",
    )
    db.add(conversation)
    db.flush()
    return conversation


def _create_user_node_message(
    db: Session,
    *,
    learning_session_id: UUID,
    learning_path_node_id: UUID,
    content: str,
) -> NodeConversationMessage:
    conversation = _get_or_create_node_conversation(
        db,
        learning_session_id=learning_session_id,
        learning_path_node_id=learning_path_node_id,
    )
    message = NodeConversationMessage(
        conversation_id=conversation.id,
        learning_session_id=learning_session_id,
        learning_path_node_id=learning_path_node_id,
        role=NodeConversationMessageRole.USER,
        content=content,
        status=NodeConversationMessageStatus.COMPLETED,
        source_refs=[],
        message_metadata={},
    )
    db.add(message)
    db.flush()
    return message


def _require_source_message(
    db: Session,
    source_message_id: UUID,
    learning_session_id: UUID,
    learning_path_node_id: UUID,
) -> NodeConversationMessage:
    message = db.get(NodeConversationMessage, source_message_id)
    if message is None:
        raise LookupError("source message not found")
    if message.learning_session_id != learning_session_id or message.learning_path_node_id != learning_path_node_id:
        raise ValueError("source message does not belong to the current node conversation")
    if message.role != NodeConversationMessageRole.ASSISTANT:
        raise ValueError("source message must be an assistant message")
    return message
