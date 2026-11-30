"""Pure state transition graph for AgentTask lifecycle.

No DB, no I/O — only the legal transition graph and status
classification. Every AgentTask status change in the system should
route through ``transition_task()`` so the invariant lives in one
place and invalid writes fail loudly.
"""

from __future__ import annotations

from app.models.runtime import AgentTaskStatus


# ── Transition graph ──────────────────────────────────────────────
# Each key may transition to any member of its value set.
_LEGAL_TRANSITIONS: dict[AgentTaskStatus, frozenset[AgentTaskStatus]] = {
    AgentTaskStatus.PENDING_DEPENDENCIES: frozenset({
        AgentTaskStatus.QUEUED,          # dependencies resolved
        AgentTaskStatus.RUNNING,         # dispatched straight to a worker
        AgentTaskStatus.SKIPPED,         # dependency policy allows partial
        AgentTaskStatus.FAILED,          # dependency resolution failed
        AgentTaskStatus.CANCELLED,
    }),
    AgentTaskStatus.QUEUED: frozenset({
        AgentTaskStatus.RUNNING,
        AgentTaskStatus.SKIPPED,
        AgentTaskStatus.FAILED,          # dispatch failed before worker start
        AgentTaskStatus.CANCELLED,
    }),
    AgentTaskStatus.RUNNING: frozenset({
        AgentTaskStatus.RUNNING,         # idempotent re-entry (Celery retry)
        AgentTaskStatus.COMPLETED,
        AgentTaskStatus.FAILED,
        AgentTaskStatus.SKIPPED,
        AgentTaskStatus.CANCELLED,
    }),
    # ── Terminal states (no outgoing transitions) ──
    AgentTaskStatus.COMPLETED: frozenset(),
    AgentTaskStatus.FAILED: frozenset(),
    AgentTaskStatus.SKIPPED: frozenset(),
    AgentTaskStatus.CANCELLED: frozenset(),
}

_TERMINAL_STATUSES: frozenset[AgentTaskStatus] = frozenset({
    AgentTaskStatus.COMPLETED,
    AgentTaskStatus.FAILED,
    AgentTaskStatus.SKIPPED,
    AgentTaskStatus.CANCELLED,
})

_ACTIVE_STATUSES: frozenset[AgentTaskStatus] = frozenset({
    AgentTaskStatus.PENDING_DEPENDENCIES,
    AgentTaskStatus.QUEUED,
    AgentTaskStatus.RUNNING,
})


# ── Public API ────────────────────────────────────────────────────


def transition_task(
    current: AgentTaskStatus,
    target: AgentTaskStatus,
) -> AgentTaskStatus:
    """Return *target* on legal transition; raise ``ValueError`` otherwise."""
    allowed = _LEGAL_TRANSITIONS.get(current)
    if allowed is None or target not in allowed:
        raise ValueError(
            f"Illegal AgentTask transition: {current.value!r} → {target.value!r}"
        )
    return target


def is_terminal(status: AgentTaskStatus) -> bool:
    return status in _TERMINAL_STATUSES


def is_active(status: AgentTaskStatus) -> bool:
    return status in _ACTIVE_STATUSES


def assert_can_cancel(status: AgentTaskStatus) -> None:
    """Raise if *status* is terminal and the task can no longer be cancelled."""
    if is_terminal(status):
        raise ValueError(
            f"Cannot cancel AgentTask in terminal status {status.value!r}"
        )


def terminal_statuses() -> frozenset[AgentTaskStatus]:
    return _TERMINAL_STATUSES


def active_statuses() -> frozenset[AgentTaskStatus]:
    return _ACTIVE_STATUSES
