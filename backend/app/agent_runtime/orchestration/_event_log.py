"""Append-only event log for Agent runs.

The log is the persistence and SSE source of truth.  Writers allocate the
next per-run ``seq`` inside a SAVEPOINT so a unique-conflict retry does not
roll back the caller's status transition.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.runtime import AgentRun, AgentRunEvent


_MAX_APPEND_ATTEMPTS = 2


def _status_value(status: str | None) -> str | None:
    """Normalise enum-like status values to their plain string value."""
    if status is None:
        return None
    value = getattr(status, "value", status)
    return str(value)


def _next_seq(db: Session, run_id: UUID) -> int:
    """Return the next event sequence number for *run_id*."""
    current = db.scalar(
        select(func.max(AgentRunEvent.seq)).where(
            AgentRunEvent.agent_run_id == run_id,
        )
    )
    return int(current or 0) + 1


def append_event(
    db: Session,
    run_id: UUID,
    event_type: str,
    *,
    message: str = "",
    visibility: str = "student",
    status: str | None = None,
    payload: Mapping[str, Any] | None = None,
) -> AgentRunEvent:
    """Append one event to the run log and return it.

    ``seq`` is allocated as ``max(seq) + 1`` for the run.  When two writers
    race, the unique constraint on ``(agent_run_id, seq)`` rejects one of
    them; that writer retries once with a fresh sequence.  The SAVEPOINT
    keeps the caller's pending state changes alive during the retry.  The
    caller owns the final commit, so a status change and its event can be
    committed atomically.
    """
    normalised_status = _status_value(status)
    if normalised_status is None:
        run = db.get(AgentRun, run_id)
        if run is not None:
            normalised_status = _status_value(run.status)

    event: AgentRunEvent | None = None
    for attempt in range(_MAX_APPEND_ATTEMPTS):
        try:
            with db.begin_nested():
                event = AgentRunEvent(
                    agent_run_id=run_id,
                    seq=_next_seq(db, run_id),
                    event_type=event_type,
                    visibility=visibility,
                    status=normalised_status,
                    message=message,
                    payload=dict(payload or {}),
                )
                db.add(event)
                db.flush()
            return event
        except IntegrityError:
            if event is not None and event in db:
                db.expunge(event)
            if attempt + 1 >= _MAX_APPEND_ATTEMPTS:
                raise
    raise AssertionError("unreachable: append_event retry loop exhausted")


def append_events_bulk(
    db: Session,
    run_id: UUID,
    events: Iterable[Mapping[str, Any]],
) -> list[AgentRunEvent]:
    """Append a batch of canonical event mappings for *run_id*.

    Accepts either ``eventType`` / ``event_type`` keys.  Each event gets its
    own sequence number; the caller still owns the commit boundary, so a
    batch can be grouped with other writes by wrapping this call in a
    transaction.
    """
    appended: list[AgentRunEvent] = []
    for raw in events:
        event_type = raw.get("eventType") or raw.get("event_type")
        if not event_type:
            raise ValueError("event mapping requires eventType or event_type")
        appended.append(
            append_event(
                db,
                run_id,
                str(event_type),
                message=str(raw.get("message") or ""),
                visibility=str(raw.get("visibility") or "student"),
                status=raw.get("status"),
                payload=raw.get("payload"),
            )
        )
    return appended


def list_events(db: Session, run_id: UUID, after_seq: int = 0) -> list[AgentRunEvent]:
    """Return events for *run_id* in ascending ``seq`` order after *after_seq*."""
    return list(
        db.scalars(
            select(AgentRunEvent)
            .where(
                AgentRunEvent.agent_run_id == run_id,
                AgentRunEvent.seq > after_seq,
            )
            .order_by(AgentRunEvent.seq.asc())
        ).all()
    )


def event_exists(db: Session, run_id: UUID, event_type: str) -> bool:
    """Return whether *run_id* already has an event of *event_type*."""
    return (
        db.scalar(
            select(AgentRunEvent.id)
            .where(
                AgentRunEvent.agent_run_id == run_id,
                AgentRunEvent.event_type == event_type,
            )
            .limit(1)
        )
        is not None
    )
