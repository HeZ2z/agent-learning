"""Converge backend AgentRun/AgentTask state from pi canonical events.

The pi runtime reports canonical events through
``POST /internal/agent-runs/{runId}/events``.  The event log is the frontend
source of truth, but backend run/task state, governance, and audit traces stay
authoritative in FastAPI.  This module is the single place that turns a
terminal canonical event into those writes:

* ``run_completed``: resolve the artifact version, complete the generation
  task, record the ``major_agent_result`` trace, move the run to
  ``waiting_for_governance``, and start ``GovernanceCoordinator.start_review``
  with the same immutable snapshot as the Python worker.
* ``run_failed``: map the runtime failure code (``semantic`` /
  ``validation_failed`` / ``transient``) and converge run/task to failed.
* ``run_cancelled``: converge a still-active run/task to cancelled.

The ingest route has already persisted (and projected) the terminal event, so
these helpers never append another terminal event.  Every write is guarded by
the current run/task state and existing governance review, making repeated or
late reports idempotent.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.governance_start import start_governance_review
from app.agent_runtime.orchestration import (
    AgentRunCancelledError,
    cancel_agent_run,
    is_task_terminal,
    is_terminal,
    transition_run_to_failed,
    transition_run_to_running,
    transition_run_to_waiting_for_governance,
    transition_task_to_completed,
)
from app.models.resource_studio import ResourceStudioVersion
from app.models.runtime import (
    AgentRun,
    AgentRunEvent,
    AgentRunStatus,
    AgentTask,
    AgentTaskStatus,
    AgentTrace,
    AsyncTask,
)

logger = logging.getLogger(__name__)

TERMINAL_CANONICAL_EVENT_TYPES = frozenset({
    "run_completed",
    "run_failed",
    "run_cancelled",
})

# Runtime failure code -> backend failure_type.  Unknown codes degrade to
# ``transient`` so an unexpected runtime failure still converges.
FAILURE_TYPE_BY_CODE: dict[str, str] = {
    "semantic": "semantic",
    "validation_failed": "validation_failed",
    "transient": "transient",
}

_DEFAULT_FAILURE_MESSAGE = "补充讲解卡生成失败"


def converge_pi_terminal_events(
    db: Session,
    run_id: UUID,
    events: list[Any],
) -> bool:
    """Apply the terminal canonical event in *events* to backend state.

    *events* are the events from one ingest request, in either mapping or
    pydantic-model form.  Only the earliest terminal event is authoritative;
    the ingest route already rejects later terminal events for the run.

    Returns ``True`` when this call wrote the convergence; ``False`` when the
    run was already converged or there was nothing safe to write.  Errors are
    logged and rolled back instead of propagating to the ingest route.
    """
    terminal = _first_terminal_event(events)
    if terminal is None:
        return False

    try:
        run = db.get(AgentRun, run_id)
        if run is None:
            return False
        # Serialise duplicate terminal reports.  The ingest request released
        # its own row lock when it committed the event batch.
        db.refresh(run, with_for_update=True)

        if is_terminal(run.status):
            return False

        task = _generation_task(db, run)
        if task is None:
            logger.warning(
                "no generation task found for pi run %s; skipping convergence",
                run.id,
            )
            return False
        async_task = (
            db.get(AsyncTask, task.async_task_id) if task.async_task_id else None
        )

        event_type = _field(terminal, "eventType")
        if event_type == "run_completed":
            return _converge_success(
                db,
                run=run,
                task=task,
                async_task=async_task,
                events=events,
            )
        if event_type == "run_failed":
            return _converge_failure(
                db,
                run=run,
                task=task,
                async_task=async_task,
                event=terminal,
            )
        if event_type == "run_cancelled":
            return _converge_cancelled(db, run=run)
        return False
    except Exception:
        db.rollback()
        logger.exception("failed to converge pi run %s", run_id)
        return False


# ── Success ───────────────────────────────────────────────────────


def _converge_success(
    db: Session,
    *,
    run: AgentRun,
    task: AgentTask,
    async_task: AsyncTask | None,
    events: list[Any],
) -> bool:
    if run.status == AgentRunStatus.GOVERNING:
        # Already reviewed (or review recovery is handled by the coordinator).
        return False
    if run.status not in {
        AgentRunStatus.RUNNING,
        AgentRunStatus.WAITING_FOR_GOVERNANCE,
    }:
        return False

    version, artifact_payload = _resolve_artifact_version(db, run=run, events=events)
    if version is None:
        logger.warning(
            "pi run %s completed without a resource studio version; "
            "leaving it for the watchdog",
            run.id,
        )
        return False

    # The payload is authoritative only when it points at the version we
    # resolved; a malformed/missing id falls back to the persisted lineage.
    payload_matches_version = (
        str(artifact_payload.get("resourceStudioVersionId") or "") == str(version.id)
    )
    result = {
        "resourceStudioVersionId": str(version.id),
        "resourceType": (
            artifact_payload.get("resourceType")
            if payload_matches_version
            else None
        )
        or version.resource_type,
        "title": (
            artifact_payload.get("title") if payload_matches_version else None
        )
        or version.title,
    }

    if task.status == AgentTaskStatus.COMPLETED:
        pass
    elif is_task_terminal(task.status):
        logger.warning(
            "pi run %s reported success but task %s is %s; skipping convergence",
            run.id,
            task.id,
            task.status.value,
        )
        return False
    else:
        if run.status != AgentRunStatus.RUNNING:
            return False
        if task.status in {
            AgentTaskStatus.QUEUED,
            AgentTaskStatus.PENDING_DEPENDENCIES,
        }:
            try:
                transition_run_to_running(db, run, task, async_task)
            except AgentRunCancelledError:
                db.rollback()
                return False
        elif task.status != AgentTaskStatus.RUNNING:
            return False

        # The trace is committed atomically with task completion; if the task
        # was cancelled concurrently, remove the pending trace.
        trace = AgentTrace(
            learning_session_id=run.learning_session_id,
            agent="resource_generation_agent",
            action="major_agent_result",
            evidence_summary=(
                f"引用 {len(version.citations or [])} 条当前节点知识源生成补充讲解卡"
            ),
            output_summary=f"已生成「{version.title}」",
            adopted=True,
        )
        db.add(trace)
        completed = transition_task_to_completed(db, task, async_task, result)
        if not completed:
            if trace in db:
                db.delete(trace)
                db.commit()
            return False

    if run.status == AgentRunStatus.RUNNING:
        transition_run_to_waiting_for_governance(db, run)
    if run.status != AgentRunStatus.WAITING_FOR_GOVERNANCE:
        return False

    start_governance_review(
        db,
        run=run,
        task=task,
        result=result,
        version=version,
    )
    return True


def _resolve_artifact_version(
    db: Session,
    *,
    run: AgentRun,
    events: list[Any],
) -> tuple[ResourceStudioVersion | None, dict[str, Any]]:
    """Resolve the generated version from the artifact event or run lineage.

    The terminal report may not repeat ``artifact_created`` (it is normally in
    an earlier batch), so the persisted event log is the fallback before the
    ``ResourceStudioVersion.agent_run_id`` query.
    """
    payload = _artifact_payload(events)
    if not payload:
        row = db.scalar(
            select(AgentRunEvent)
            .where(
                AgentRunEvent.agent_run_id == run.id,
                AgentRunEvent.event_type == "artifact_created",
            )
            .order_by(AgentRunEvent.seq.desc())
            .limit(1)
        )
        if row is not None and isinstance(row.payload, Mapping):
            payload = dict(row.payload)

    version: ResourceStudioVersion | None = None
    version_id = payload.get("resourceStudioVersionId")
    if version_id:
        try:
            version = db.get(ResourceStudioVersion, UUID(str(version_id)))
        except (TypeError, ValueError):
            logger.warning(
                "invalid resourceStudioVersionId %r on run %s", version_id, run.id
            )
        if version is not None and version.agent_run_id != run.id:
            logger.warning(
                "resource studio version %s does not belong to run %s",
                version_id,
                run.id,
            )
            version = None
    if version is None:
        version = db.scalar(
            select(ResourceStudioVersion)
            .where(ResourceStudioVersion.agent_run_id == run.id)
            .order_by(ResourceStudioVersion.created_at.desc())
            .limit(1)
        )
    return version, payload


def _artifact_payload(events: list[Any]) -> dict[str, Any]:
    for event in sorted(events, key=_seq):
        if _field(event, "eventType") == "artifact_created":
            payload = _field(event, "payload")
            if isinstance(payload, Mapping):
                return dict(payload)
    return {}


# ── Failure ───────────────────────────────────────────────────────


def _converge_failure(
    db: Session,
    *,
    run: AgentRun,
    task: AgentTask,
    async_task: AsyncTask | None,
    event: Any,
) -> bool:
    # A previous success already handed the run to governance: a late or
    # duplicated failure report must not undo it.
    if run.status != AgentRunStatus.RUNNING:
        return False
    if is_task_terminal(task.status):
        return False

    payload = _field(event, "payload")
    payload = payload if isinstance(payload, Mapping) else {}
    code = payload.get("code")
    failure_type = FAILURE_TYPE_BY_CODE.get(str(code), "transient")
    message = str(
        payload.get("message")
        or _field(event, "message")
        or _DEFAULT_FAILURE_MESSAGE
    )

    transition_run_to_failed(
        db,
        run,
        task,
        async_task,
        RuntimeError(message),
        failure_type=failure_type,
    )
    # The terminal turn_failed event was already projected by the ingest route;
    # transition_run_to_failed only appends one when it is missing.
    return True


# ── Cancellation ──────────────────────────────────────────────────


def _converge_cancelled(db: Session, *, run: AgentRun) -> bool:
    if is_terminal(run.status):
        return False
    try:
        cancel_agent_run(db, run.id)
    except ValueError:
        logger.warning("pi run %s cannot be cancelled from %s", run.id, run.status)
        return False
    return True


# ── Lookup / event helpers ────────────────────────────────────────


def _generation_task(db: Session, run: AgentRun) -> AgentTask | None:
    """Return the resource generation task of *run*, ignoring governance tasks."""
    tasks = list(
        db.scalars(
            select(AgentTask)
            .where(AgentTask.agent_run_id == run.id)
            .order_by(AgentTask.created_at.asc())
        ).all()
    )
    preferred = [
        task
        for task in tasks
        if task.agent_type == "resource_generation_agent"
        or task.task_name == "generate_concept_explanation"
    ]
    if not preferred:
        return None
    active = [task for task in preferred if not is_task_terminal(task.status)]
    # Prefer the still-active generation task; retries may have left older
    # terminal rows in place.
    return (active or preferred)[-1]


def _first_terminal_event(events: list[Any]) -> Any | None:
    terminals = [
        event
        for event in events
        if _field(event, "eventType") in TERMINAL_CANONICAL_EVENT_TYPES
    ]
    if not terminals:
        return None
    return min(terminals, key=_seq)


def _field(event: Any, name: str) -> Any:
    if isinstance(event, Mapping):
        return event.get(name)
    return getattr(event, name, None)


def _seq(event: Any) -> int:
    value = _field(event, "seq")
    return value if isinstance(value, int) else 0
