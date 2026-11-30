"""Agent runtime API routes."""

from __future__ import annotations

import time
from typing import Iterator
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.agent_runtime.dispatch import cancel_remote_run, run_uses_pi_runtime
from app.agent_runtime.orchestration import (
    build_frontend_event,
    cancel_agent_run,
    is_terminal,
    list_events,
    sse_encode,
)
from app.api.schemas_agent_runtime import AgentRunRead, AgentRunTasksRead, AgentTaskRead
from app.db.session import get_db_session, session_factory
from app.models.runtime import AgentRun


router = APIRouter(prefix="/agent-runs", tags=["agent-runtime"])

# tail polling: same cadence as the previous status projection, but replay
# comes from the persisted event log instead of being derived from status.
_SSE_POLL_INTERVAL_SECONDS = 2.0
_SSE_MAX_POLL_SECONDS = 120.0
_SSE_HEARTBEAT = ": keep-alive\n\n"


@router.get("/{run_id}", response_model=AgentRunRead)
def get_agent_run(run_id: UUID, db: Session = Depends(get_db_session)) -> AgentRunRead:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail={"error": "AGENT_RUN_NOT_FOUND", "message": "agent run not found"})
    return _run_read(run)


@router.get("/{run_id}/tasks", response_model=AgentRunTasksRead)
def get_agent_run_tasks(run_id: UUID, db: Session = Depends(get_db_session)) -> AgentRunTasksRead:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail={"error": "AGENT_RUN_NOT_FOUND", "message": "agent run not found"})
    return AgentRunTasksRead(
        items=[
            AgentTaskRead(
                id=str(task.id),
                agentType=task.agent_type,
                taskName=task.task_name,
                status=task.status.value,
                asyncTaskId=str(task.async_task_id) if task.async_task_id else None,
                output=task.output or {},
                error=task.error or {},
            )
            for task in run.tasks
        ]
    )


def _resolve_after_seq(after_seq: int | None, last_event_id: str | None) -> int:
    """Resolve the replay cursor from ``after_seq`` or ``Last-Event-ID``."""
    cursor = 0
    if after_seq is not None:
        cursor = max(cursor, after_seq)
    if last_event_id:
        try:
            cursor = max(cursor, int(last_event_id.strip()))
        except ValueError:
            # EventSource may send an opaque value; treat it as no cursor.
            pass
    return cursor


def _stream_agent_run_events(run_id: UUID, after_seq: int) -> Iterator[str]:
    """Replay persisted events after *after_seq*, then tail until terminal."""
    cursor = after_seq
    elapsed = 0.0
    while True:
        with session_factory() as poll_db:
            fresh_run = poll_db.get(AgentRun, run_id)
            if fresh_run is None:
                return
            run_status = fresh_run.status
            events = list_events(poll_db, run_id, after_seq=cursor)

        if events:
            cursor = events[-1].seq
            yield sse_encode([build_frontend_event(event) for event in events])
        elif not is_terminal(run_status):
            yield _SSE_HEARTBEAT

        if is_terminal(run_status):
            return
        if elapsed >= _SSE_MAX_POLL_SECONDS:
            return

        time.sleep(_SSE_POLL_INTERVAL_SECONDS)
        elapsed += _SSE_POLL_INTERVAL_SECONDS


@router.get("/{run_id}/events")
def get_agent_run_events(
    run_id: UUID,
    after_seq: int | None = Query(default=None, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    db: Session = Depends(get_db_session),
) -> StreamingResponse:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail={"error": "AGENT_RUN_NOT_FOUND", "message": "agent run not found"})

    cursor = _resolve_after_seq(after_seq, last_event_id)
    return StreamingResponse(
        _stream_agent_run_events(run_id, cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{run_id}/cancel", response_model=AgentRunRead)
def cancel_run(run_id: UUID, db: Session = Depends(get_db_session)) -> AgentRunRead:
    run = db.get(AgentRun, run_id)
    # Decide before cancelling so the AsyncTask.payload marker is still intact;
    # forwarding is best effort and must not affect the backend cancel result.
    dispatched_to_pi = run is not None and run_uses_pi_runtime(db, run)
    try:
        run = cancel_agent_run(db, run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"error": "AGENT_RUN_NOT_FOUND", "message": str(exc)}) from exc
    if dispatched_to_pi:
        cancel_remote_run(run.id)
    return _run_read(run)


def _run_read(run: AgentRun) -> AgentRunRead:
    return AgentRunRead(
        id=str(run.id),
        learningSessionId=str(run.learning_session_id),
        learningPathNodeId=str(run.learning_path_node_id) if run.learning_path_node_id else None,
        triggerType=run.trigger_type.value,
        runIntent=run.run_intent.value,
        mutationScope=run.mutation_scope.value,
        status=run.status.value,
        outcomeType=run.outcome_type,
        failureType=run.failure_type,
        failureSummary=run.failure_summary,
        createdAt=run.created_at,
        startedAt=run.started_at,
        completedAt=run.completed_at,
    )
