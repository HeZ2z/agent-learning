"""Tests for the persisted Agent run event log and SSE replay/tail."""

from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Iterator
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent_runtime.orchestration import (
    append_event,
    append_events_bulk,
    cancel_agent_run,
    list_events,
    transition_run_to_failed,
    transition_run_to_running,
)
from app.agent_runtime.orchestration import _event_log as event_log_module
from app.api.routes import agent_runtime as agent_runtime_routes
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app
from app.models.runtime import (
    AgentRun,
    AgentRunEvent,
    AgentRunIntent,
    AgentRunMutationScope,
    AgentRunStatus,
    AgentRunTriggerType,
    AgentTask,
    AgentTaskStatus,
    AsyncTask,
    TaskKind,
    TaskStatus,
)


# ── DB fixtures ────────────────────────────────────────────────────


@pytest.fixture()
def db_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def sse_env(
    db_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> sessionmaker[Session]:
    monkeypatch.setattr(agent_runtime_routes, "session_factory", db_factory)
    monkeypatch.setattr(agent_runtime_routes, "_SSE_POLL_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(agent_runtime_routes, "_SSE_MAX_POLL_SECONDS", 1.0)
    return db_factory


@pytest.fixture()
def client(
    sse_env: sessionmaker[Session],
) -> Iterator[TestClient]:
    app = create_app()

    @asynccontextmanager
    async def _noop_lifespan(_app: FastAPI):
        yield

    app.router.lifespan_context = _noop_lifespan

    def _override_db():
        with sse_env() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


# ── helpers ────────────────────────────────────────────────────────


def _seed_run(
    factory: sessionmaker[Session],
    *,
    status: AgentRunStatus = AgentRunStatus.RUNNING,
) -> tuple[UUID, UUID, UUID]:
    """Create a run + task + async task and return their ids."""
    with factory() as db:
        run = AgentRun(
            learning_session_id=uuid4(),
            learning_path_node_id=None,
            trigger_type=AgentRunTriggerType.CONVERSATION_TURN,
            trigger_ref_type="node_conversation_message",
            trigger_ref_id=uuid4(),
            run_intent=AgentRunIntent.PRODUCE_ARTIFACT,
            mutation_scope=AgentRunMutationScope.RESOURCE_STUDIO,
            capability_set="learning_page_resource_artifact",
            status=status,
            started_at=datetime.now(timezone.utc),
        )
        db.add(run)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            message="queued",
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
            capability_set="learning_page_resource_artifact",
            input={},
            output={},
            error={},
        )
        db.add(task)
        db.commit()
        return run.id, task.id, async_task.id


def _append(
    factory: sessionmaker[Session],
    run_id: UUID,
    event_type: str,
    *,
    message: str = "",
    status: str = "running",
    payload: dict | None = None,
) -> int:
    with factory() as db:
        event = append_event(
            db,
            run_id,
            event_type,
            message=message,
            status=status,
            payload=payload,
        )
        db.commit()
        return event.seq


def _event_types(factory: sessionmaker[Session], run_id: UUID) -> list[str]:
    with factory() as db:
        return [event.event_type for event in list_events(db, run_id)]


def _sse_payloads(text: str) -> list[dict]:
    return [
        json.loads(line[len("data: "):])
        for line in text.splitlines()
        if line.startswith("data: ")
    ]


# ── event log unit tests ───────────────────────────────────────────


def test_append_event_allocates_monotonic_unique_seq(
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)

    assert _append(db_factory, run_id, "turn_started", message="开始") == 1
    assert _append(db_factory, run_id, "agent_step_started", message="步骤") == 2
    assert _append(db_factory, run_id, "turn_completed", message="完成", status="completed") == 3

    with db_factory() as db:
        events = list_events(db, run_id)
    assert [event.seq for event in events] == [1, 2, 3]
    assert [event.event_type for event in events] == [
        "turn_started",
        "agent_step_started",
        "turn_completed",
    ]
    assert all(event.visibility == "student" for event in events)


def test_duplicate_seq_is_rejected_by_unique_constraint(
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)
    _append(db_factory, run_id, "turn_started")

    with db_factory() as db:
        db.add(
            AgentRunEvent(
                agent_run_id=run_id,
                seq=1,
                event_type="agent_step_started",
                visibility="student",
                status="running",
                message="duplicate",
                payload={},
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def test_append_event_retries_once_on_seq_conflict(
    db_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id, _, _ = _seed_run(db_factory)
    _append(db_factory, run_id, "turn_started")

    real_next_seq = event_log_module._next_seq
    calls = {"count": 0}

    def stale_once(db: Session, run: UUID) -> int:
        calls["count"] += 1
        if calls["count"] == 1:
            return 1  # simulate another writer winning the race
        return real_next_seq(db, run)

    monkeypatch.setattr(event_log_module, "_next_seq", stale_once)

    with db_factory() as db:
        event = append_event(db, run_id, "agent_step_started", message="retry")
        db.commit()
        event_id = event.id

    assert calls["count"] == 2
    with db_factory() as db:
        events = list_events(db, run_id)
    assert [event.seq for event in events] == [1, 2]
    assert events[1].id == event_id
    assert events[1].message == "retry"


def test_list_events_after_seq(
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)
    for index, event_type in enumerate(
        ["turn_started", "agent_step_started", "turn_completed"],
        start=1,
    ):
        _append(db_factory, run_id, event_type)

    with db_factory() as db:
        assert [event.seq for event in list_events(db, run_id, after_seq=1)] == [2, 3]
        assert [event.seq for event in list_events(db, run_id, after_seq=3)] == []
        assert [event.seq for event in list_events(db, run_id, after_seq=0)] == [1, 2, 3]


def test_append_events_bulk_reuses_seq_allocation(
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)

    with db_factory() as db:
        events = append_events_bulk(
            db,
            run_id,
            [
                {"eventType": "turn_started", "message": "开始", "status": "running"},
                {
                    "event_type": "artifact_created",
                    "message": "产物",
                    "payload": {"resourceStudioVersionId": "v1"},
                },
            ],
        )
        db.commit()

    assert [event.seq for event in events] == [1, 2]
    assert events[1].payload == {"resourceStudioVersionId": "v1"}


# ── transition / worker-path event writes ─────────────────────────


def test_transition_to_running_writes_turn_started_once(
    db_factory: sessionmaker[Session],
) -> None:
    run_id, task_id, async_task_id = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        transition_run_to_running(db, run, task, async_task)
        # A Celery retry must not duplicate turn_started.
        transition_run_to_running(db, run, task, async_task)

    with db_factory() as db:
        events = list_events(db, run_id)
    assert [event.event_type for event in events] == ["turn_started"]
    assert events[0].status == "running"


def test_transition_to_failed_writes_turn_failed(
    db_factory: sessionmaker[Session],
) -> None:
    run_id, task_id, async_task_id = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        transition_run_to_running(db, run, task, async_task)
        transition_run_to_failed(
            db,
            run,
            task,
            async_task,
            RuntimeError("LLM generation failed"),
            failure_type="transient",
        )

    with db_factory() as db:
        events = list_events(db, run_id)
    assert [event.event_type for event in events] == ["turn_started", "turn_failed"]
    assert events[-1].message == "LLM generation failed"
    assert events[-1].status == "failed"


def test_cancel_run_writes_turn_stopped(
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)
    _append(db_factory, run_id, "turn_started")

    with db_factory() as db:
        run = cancel_agent_run(db, run_id)
        assert run.status == AgentRunStatus.CANCELLED

    with db_factory() as db:
        events = list_events(db, run_id)
        run = db.get(AgentRun, run_id)
    assert run is not None and run.status == AgentRunStatus.CANCELLED
    assert [event.event_type for event in events] == ["turn_started", "turn_stopped"]
    assert events[-1].status == "cancelled"
    assert events[-1].message == "已停止生成"


# ── SSE replay / reconnect / tail ─────────────────────────────────


def test_sse_replays_persisted_events_with_unchanged_contract(
    client: TestClient,
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)
    _append(db_factory, run_id, "turn_started", message="已开始生成补充讲解卡")
    _append(
        db_factory,
        run_id,
        "artifact_created",
        message="已生成补充讲解卡",
        payload={"resourceStudioVersionId": "version-1"},
    )
    _append(
        db_factory,
        run_id,
        "turn_completed",
        message="补充讲解卡生成完成",
        status="completed",
    )
    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None
        run.status = AgentRunStatus.COMPLETED
        run.completed_at = datetime.now(timezone.utc)
        db.commit()

    response = client.get(f"/api/v1/agent-runs/{run_id}/events")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text.index("id: 1") < response.text.index("id: 2") < response.text.index("id: 3")
    assert "event: turn_started" in response.text
    assert "event: artifact_created" in response.text
    assert "event: turn_completed" in response.text

    payloads = _sse_payloads(response.text)
    assert [payload["eventType"] for payload in payloads] == [
        "turn_started",
        "artifact_created",
        "turn_completed",
    ]
    # Frontend contract fields stay unchanged (seq only appears as SSE id).
    assert set(payloads[0]) == {
        "agentRunId",
        "agentId",
        "eventType",
        "visibility",
        "status",
        "message",
    }
    assert payloads[0]["agentRunId"] == str(run_id)
    assert payloads[0]["agentId"] == "learning_guide_orchestrator"
    assert payloads[0]["visibility"] == "student"


def test_sse_reconnect_uses_last_event_id(
    client: TestClient,
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)
    for event_type in ["turn_started", "agent_step_started", "turn_completed"]:
        _append(db_factory, run_id, event_type)
    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None
        run.status = AgentRunStatus.COMPLETED
        db.commit()

    response = client.get(
        f"/api/v1/agent-runs/{run_id}/events",
        headers={"Last-Event-ID": "2"},
    )

    assert response.status_code == 200
    payloads = _sse_payloads(response.text)
    assert [payload["eventType"] for payload in payloads] == ["turn_completed"]
    assert "id: 3" in response.text
    assert "id: 1" not in response.text


def test_sse_reconnect_supports_after_seq_query(
    client: TestClient,
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)
    for event_type in ["turn_started", "agent_step_started", "turn_completed"]:
        _append(db_factory, run_id, event_type)
    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None
        run.status = AgentRunStatus.COMPLETED
        db.commit()

    response = client.get(f"/api/v1/agent-runs/{run_id}/events?after_seq=1")

    payloads = _sse_payloads(response.text)
    assert [payload["eventType"] for payload in payloads] == [
        "agent_step_started",
        "turn_completed",
    ]


def test_sse_tails_new_events_until_terminal(
    sse_env: sessionmaker[Session],
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)
    _append(db_factory, run_id, "turn_started", message="已开始生成补充讲解卡")

    stream = agent_runtime_routes._stream_agent_run_events(run_id, after_seq=0)
    first = next(stream)
    assert "id: 1" in first
    assert "event: turn_started" in first

    _append(
        db_factory,
        run_id,
        "turn_completed",
        message="补充讲解卡生成完成",
        status="completed",
    )
    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None
        run.status = AgentRunStatus.COMPLETED
        run.completed_at = datetime.now(timezone.utc)
        db.commit()

    second = next(stream)
    assert "id: 2" in second
    assert "event: turn_completed" in second
    with pytest.raises(StopIteration):
        next(stream)


def test_sse_heartbeats_while_waiting_then_tails(
    sse_env: sessionmaker[Session],
    db_factory: sessionmaker[Session],
) -> None:
    run_id, _, _ = _seed_run(db_factory)

    stream = agent_runtime_routes._stream_agent_run_events(run_id, after_seq=0)
    assert next(stream) == agent_runtime_routes._SSE_HEARTBEAT

    _append(db_factory, run_id, "turn_completed", status="completed")
    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None
        run.status = AgentRunStatus.COMPLETED
        db.commit()

    assert "event: turn_completed" in next(stream)
    with pytest.raises(StopIteration):
        next(stream)


def test_sse_unknown_run_returns_404(client: TestClient) -> None:
    response = client.get(f"/api/v1/agent-runs/{uuid4()}/events")
    assert response.status_code == 404


# ── SSE closes on every terminal run status ───────────────────────


@pytest.mark.parametrize(
    ("terminal_status", "event_type", "event_status"),
    [
        (AgentRunStatus.PARTIAL_FAILED, "turn_failed", "partial_failed"),
        (AgentRunStatus.EXPIRED, "turn_failed", "expired"),
        (AgentRunStatus.COMPLETED, "turn_completed", "completed"),
    ],
)
def test_sse_closes_immediately_on_terminal_run(
    client: TestClient,
    db_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    terminal_status: AgentRunStatus,
    event_type: str,
    event_status: str,
) -> None:
    """Every terminal status, including PARTIAL_FAILED, ends the stream.

    A non-zero poll interval makes a missing terminal status observable:
    the generator would keep sleeping (up to the patched cap) after replay
    instead of returning immediately.
    """
    monkeypatch.setattr(agent_runtime_routes, "_SSE_POLL_INTERVAL_SECONDS", 0.05)
    monkeypatch.setattr(agent_runtime_routes, "_SSE_MAX_POLL_SECONDS", 2.0)

    run_id, _, _ = _seed_run(db_factory, status=terminal_status)
    _append(db_factory, run_id, "turn_started", message="已开始生成补充讲解卡")
    _append(db_factory, run_id, event_type, message="run 已结束", status=event_status)

    started = time.monotonic()
    response = client.get(f"/api/v1/agent-runs/{run_id}/events")
    elapsed = time.monotonic() - started

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    # Terminal runs must not fall back to keep-alive polling.
    assert ": keep-alive" not in response.text
    assert [payload["eventType"] for payload in _sse_payloads(response.text)] == [
        "turn_started",
        event_type,
    ]
    assert elapsed < 1.0
