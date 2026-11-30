"""Timeout watchdog for pi-dispatched Agent runs.

The pi runtime keeps its run registry in memory.  If the sidecar restarts or a
run never reports a terminal event, the backend must converge the run instead
of leaving the frontend SSE stream open forever.  This module owns that
convergence:

* :func:`is_stale_pi_run` is a pure predicate (no DB, no clock side effects
  beyond the injected ``now``) so the policy is easy to test.
* :func:`reconcile_stale_runs` selects stale, pi-dispatched runs and moves them
  to ``failed`` through the orchestration single-writer helpers, recording
  ``failure_type="timeout"`` and one ``turn_failed`` event per run.

The watchdog is invoked by an external scheduler (cron/worker beat); this
module only exposes the reconciliation entry point.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.dispatch import async_task_uses_pi
from app.agent_runtime.orchestration import (
    active_statuses,
    is_task_terminal,
    is_terminal,
    transition_run_to_failed,
    transition_task_to_failed,
)
from app.agent_runtime.orchestration._state_machine import transition
from app.core.config import settings
from app.models.runtime import AgentRun, AgentRunStatus, AgentTask, AsyncTask

logger = logging.getLogger(__name__)

_FAILURE_MESSAGE = "Agent runtime 运行超时，已标记失败"


def is_stale_pi_run(
    *,
    status: AgentRunStatus,
    started_at: datetime | None,
    created_at: datetime | None,
    dispatched_to_pi: bool,
    now: datetime,
    older_than_seconds: float,
) -> bool:
    """Return whether a run should be converged by the watchdog.

    A run is stale when it is non-terminal, was dispatched to the pi runtime,
    and its start timestamp is at least *older_than_seconds* old.
    """
    if older_than_seconds < 0:
        raise ValueError("older_than_seconds must be non-negative")
    if not dispatched_to_pi or is_terminal(status):
        return False
    reference = started_at or created_at
    if reference is None:
        return False
    age = now - _as_utc(reference)
    return age >= timedelta(seconds=older_than_seconds)


def reconcile_stale_runs(
    db: Session,
    older_than_seconds: float | None = None,
) -> int:
    """Converge stale pi-dispatched runs to ``failed``; return the count.

    ``older_than_seconds`` defaults to
    ``settings.agent_runtime_watchdog_timeout_seconds``.  Only runs whose
    current status can legally transition to ``failed`` are converged; the
    governance states stay untouched (handled by #13).
    """
    threshold = (
        settings.agent_runtime_watchdog_timeout_seconds
        if older_than_seconds is None
        else older_than_seconds
    )
    now = datetime.now(timezone.utc)
    runs = db.scalars(
        select(AgentRun).where(AgentRun.status.in_(list(active_statuses())))
    ).all()

    converged = 0
    for run in runs:
        if not _can_fail(run.status):
            continue
        pi_task, pi_async_task = _pi_task_for_run(db, run)
        if pi_task is None or pi_async_task is None:
            continue
        if not is_stale_pi_run(
            status=run.status,
            started_at=run.started_at,
            created_at=run.created_at,
            dispatched_to_pi=True,
            now=now,
            older_than_seconds=threshold,
        ):
            continue
        _converge_run(db, run, pi_task, pi_async_task, threshold)
        if run.status == AgentRunStatus.FAILED:
            converged += 1

    if converged:
        logger.warning("watchdog converged %d stale pi run(s) to failed", converged)
    return converged


def _converge_run(
    db: Session,
    run: AgentRun,
    pi_task: AgentTask,
    pi_async_task: AsyncTask,
    threshold: float,
) -> None:
    error = TimeoutError(f"{_FAILURE_MESSAGE}（阈值 {threshold:g} 秒）")
    # Fail any sibling tasks first so the run is not terminal with active work.
    for task in run.tasks:
        if task.id == pi_task.id or is_task_terminal(task.status):
            continue
        sibling_async = db.get(AsyncTask, task.async_task_id) if task.async_task_id else None
        transition_task_to_failed(
            db,
            task,
            sibling_async,
            error,
            failure_type="timeout",
        )
    transition_run_to_failed(
        db,
        run,
        pi_task,
        pi_async_task,
        error,
        failure_type="timeout",
    )
    db.refresh(run)


def _pi_task_for_run(
    db: Session,
    run: AgentRun,
) -> tuple[AgentTask | None, AsyncTask | None]:
    for task in run.tasks:
        if not task.async_task_id:
            continue
        async_task = db.get(AsyncTask, task.async_task_id)
        if async_task_uses_pi(async_task):
            return task, async_task
    return None, None


def _can_fail(status: AgentRunStatus) -> bool:
    """Return whether *status* can legally transition to ``failed``."""
    try:
        transition(status, AgentRunStatus.FAILED)
    except ValueError:
        return False
    return True


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
