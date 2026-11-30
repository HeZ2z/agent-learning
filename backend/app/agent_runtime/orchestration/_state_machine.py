"""Pure state transition DAG for AgentRun lifecycle.

No DB, no I/O — only legal transition graph, guard predicates,
and status classification. Every status change in the system
should route through ``transition()`` to keep the invariant in
one place.
"""

from __future__ import annotations

from app.models.runtime import AgentRunStatus


# ── Transition graph ──────────────────────────────────────────────
# Each key may transition to any member of its value set.
_LEGAL_TRANSITIONS: dict[AgentRunStatus, frozenset[AgentRunStatus]] = {
    AgentRunStatus.CREATED: frozenset({
        AgentRunStatus.PLANNING,
        AgentRunStatus.RUNNING,          # direct-start for simple flows
    }),
    AgentRunStatus.PLANNING: frozenset({
        AgentRunStatus.RUNNING,
        AgentRunStatus.CANCELLED,
    }),
    AgentRunStatus.RUNNING: frozenset({
        AgentRunStatus.RUNNING,          # idempotent re-entry (worker re-marks)
        AgentRunStatus.COMPLETED,        # non-governance flows complete directly
        AgentRunStatus.WAITING_FOR_GOVERNANCE,
        AgentRunStatus.FAILED,
        AgentRunStatus.PARTIAL_FAILED,
        AgentRunStatus.WAITING_FOR_USER,
        AgentRunStatus.CANCELLED,
    }),
    AgentRunStatus.WAITING_FOR_USER: frozenset({
        AgentRunStatus.RUNNING,
        AgentRunStatus.CANCELLED,
    }),
    AgentRunStatus.WAITING_FOR_GOVERNANCE: frozenset({
        AgentRunStatus.GOVERNING,
        AgentRunStatus.CANCELLED,
    }),
    AgentRunStatus.GOVERNING: frozenset({
        AgentRunStatus.GOVERNING,        # idempotent re-entry
        AgentRunStatus.COMPLETED,
        AgentRunStatus.PARTIAL_FAILED,
        AgentRunStatus.CANCELLED,
    }),
    # ── Terminal states (no outgoing transitions) ──
    AgentRunStatus.COMPLETED: frozenset(),
    AgentRunStatus.PARTIAL_FAILED: frozenset(),
    AgentRunStatus.FAILED: frozenset(),
    AgentRunStatus.CANCELLED: frozenset(),
    AgentRunStatus.EXPIRED: frozenset(),
}

_TERMINAL_STATUSES: frozenset[AgentRunStatus] = frozenset({
    AgentRunStatus.COMPLETED,
    AgentRunStatus.PARTIAL_FAILED,
    AgentRunStatus.FAILED,
    AgentRunStatus.CANCELLED,
    AgentRunStatus.EXPIRED,
})

_ACTIVE_STATUSES: frozenset[AgentRunStatus] = frozenset({
    AgentRunStatus.CREATED,
    AgentRunStatus.PLANNING,
    AgentRunStatus.RUNNING,
    AgentRunStatus.WAITING_FOR_USER,
    AgentRunStatus.WAITING_FOR_GOVERNANCE,
    AgentRunStatus.GOVERNING,
})


# ── Public API ────────────────────────────────────────────────────


def transition(current: AgentRunStatus, target: AgentRunStatus) -> AgentRunStatus:
    """Return *target* on legal transition; raise ``ValueError`` otherwise."""
    allowed = _LEGAL_TRANSITIONS.get(current)
    if allowed is None or target not in allowed:
        raise ValueError(
            f"Illegal AgentRun transition: {current.value!r} → {target.value!r}"
        )
    return target


def is_terminal(status: AgentRunStatus) -> bool:
    return status in _TERMINAL_STATUSES


def is_active(status: AgentRunStatus) -> bool:
    return status in _ACTIVE_STATUSES


def assert_can_cancel(status: AgentRunStatus) -> None:
    """Raise if *status* is already terminal and cannot be cancelled."""
    if is_terminal(status):
        raise ValueError(
            f"Cannot cancel AgentRun in terminal status {status.value!r}"
        )


def terminal_statuses() -> frozenset[AgentRunStatus]:
    return _TERMINAL_STATUSES


def active_statuses() -> frozenset[AgentRunStatus]:
    return _ACTIVE_STATUSES
