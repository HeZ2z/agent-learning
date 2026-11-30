"""Watchdog tests for converging stale pi-dispatched Agent runs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 - register every table on Base.metadata
from app.agent_runtime.orchestration import list_events
from app.agent_runtime.watchdog import is_stale_pi_run, reconcile_stale_runs
from app.core.config import settings
from app.db.base import Base
from app.models.runtime import (
    AgentRun,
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


def _seed_run(
    factory: sessionmaker[Session],
    *,
    run_status: AgentRunStatus = AgentRunStatus.RUNNING,
    agent_runtime: str | None = "pi",
    age_seconds: float = 600.0,
    started_at: datetime | None = None,
) -> tuple[UUID, UUID, UUID]:
    now = datetime.now(timezone.utc)
    started = started_at
    if started is None:
        started = now - timedelta(seconds=age_seconds)
    with factory() as db:
        run = AgentRun(
            learning_session_id=uuid4(),
            learning_path_node_id=uuid4(),
            trigger_type=AgentRunTriggerType.CONVERSATION_TURN,
            trigger_ref_type="node_conversation_message",
            trigger_ref_id=uuid4(),
            action_type=None,
            run_intent=AgentRunIntent.PRODUCE_ARTIFACT,
            mutation_scope=AgentRunMutationScope.RESOURCE_STUDIO,
            capability_set="learning_page_resource_artifact",
            status=run_status,
            started_at=started,
            created_at=started,
        )
        db.add(run)
        db.flush()

        payload = {"agentRunId": str(run.id)}
        if agent_runtime:
            payload["agentRuntime"] = agent_runtime
        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            message="queued",
            payload=payload,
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


def _load(factory: sessionmaker[Session], run_id: UUID, task_id: UUID, async_task_id: UUID):
    with factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        return run, task, async_task


# ── Pure predicate ───────────────────────────────────────────────


def test_is_stale_pi_run_predicate() -> None:
    now = datetime.now(timezone.utc)
    old = now - timedelta(seconds=600)

    assert is_stale_pi_run(
        status=AgentRunStatus.RUNNING,
        started_at=old,
        created_at=old,
        dispatched_to_pi=True,
        now=now,
        older_than_seconds=300,
    )
    assert not is_stale_pi_run(
        status=AgentRunStatus.RUNNING,
        started_at=now,
        created_at=now,
        dispatched_to_pi=True,
        now=now,
        older_than_seconds=300,
    )
    assert not is_stale_pi_run(
        status=AgentRunStatus.RUNNING,
        started_at=old,
        created_at=old,
        dispatched_to_pi=False,
        now=now,
        older_than_seconds=300,
    )
    assert not is_stale_pi_run(
        status=AgentRunStatus.COMPLETED,
        started_at=old,
        created_at=old,
        dispatched_to_pi=True,
        now=now,
        older_than_seconds=300,
    )


def test_is_stale_pi_run_falls_back_to_created_at() -> None:
    now = datetime.now(timezone.utc)
    old = now - timedelta(seconds=600)

    assert is_stale_pi_run(
        status=AgentRunStatus.RUNNING,
        started_at=None,
        created_at=old,
        dispatched_to_pi=True,
        now=now,
        older_than_seconds=300,
    )


def test_is_stale_pi_run_rejects_negative_threshold() -> None:
    with pytest.raises(ValueError):
        is_stale_pi_run(
            status=AgentRunStatus.RUNNING,
            started_at=datetime.now(timezone.utc),
            created_at=datetime.now(timezone.utc),
            dispatched_to_pi=True,
            now=datetime.now(timezone.utc),
            older_than_seconds=-1,
        )


# ── Reconciliation ──────────────────────────────────────────────


def test_reconcile_converges_stale_pi_run_to_failed_with_event(
    db_factory: sessionmaker[Session],
) -> None:
    run_id, task_id, async_task_id = _seed_run(db_factory, age_seconds=600)

    with db_factory() as db:
        assert reconcile_stale_runs(db, older_than_seconds=300) == 1

    run, task, async_task = _load(db_factory, run_id, task_id, async_task_id)
    assert run.status == AgentRunStatus.FAILED
    assert run.failure_type == "timeout"
    assert run.failure_summary
    assert task.status == AgentTaskStatus.FAILED
    assert task.failure_type == "timeout"
    assert async_task.status == TaskStatus.FAILED
    with db_factory() as db:
        events = list_events(db, run_id)
    assert [event.event_type for event in events] == ["turn_failed"]
    assert events[0].status == "failed"


def test_reconcile_is_idempotent(db_factory: sessionmaker[Session]) -> None:
    _seed_run(db_factory, age_seconds=600)

    with db_factory() as db:
        assert reconcile_stale_runs(db, older_than_seconds=300) == 1
    with db_factory() as db:
        assert reconcile_stale_runs(db, older_than_seconds=300) == 0

    with db_factory() as db:
        run = db.scalar(select(AgentRun))
        assert run is not None and run.status == AgentRunStatus.FAILED


def test_reconcile_ignores_fresh_run(db_factory: sessionmaker[Session]) -> None:
    run_id, _, _ = _seed_run(db_factory, age_seconds=10)

    with db_factory() as db:
        assert reconcile_stale_runs(db, older_than_seconds=300) == 0

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None and run.status == AgentRunStatus.RUNNING


def test_reconcile_ignores_python_dispatched_run(db_factory: sessionmaker[Session]) -> None:
    run_id, _, _ = _seed_run(db_factory, agent_runtime=None, age_seconds=600)

    with db_factory() as db:
        assert reconcile_stale_runs(db, older_than_seconds=300) == 0

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None and run.status == AgentRunStatus.RUNNING


def test_reconcile_ignores_terminal_run(db_factory: sessionmaker[Session]) -> None:
    run_id, _, _ = _seed_run(
        db_factory,
        run_status=AgentRunStatus.COMPLETED,
        age_seconds=600,
    )

    with db_factory() as db:
        assert reconcile_stale_runs(db, older_than_seconds=300) == 0

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None and run.status == AgentRunStatus.COMPLETED


def test_reconcile_uses_configured_default_threshold(
    db_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_watchdog_timeout_seconds", 60.0)
    _seed_run(db_factory, age_seconds=120)

    with db_factory() as db:
        assert reconcile_stale_runs(db) == 1


def test_reconcile_uses_created_at_when_started_at_missing(
    db_factory: sessionmaker[Session],
) -> None:
    run_id, task_id, async_task_id = _seed_run(db_factory, age_seconds=600)
    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None
        run.started_at = None
        db.commit()

    with db_factory() as db:
        assert reconcile_stale_runs(db, older_than_seconds=300) == 1

    run, _, _ = _load(db_factory, run_id, task_id, async_task_id)
    assert run.status == AgentRunStatus.FAILED
