"""Dispatch layer tests for the python/pi Agent runtime backends.

The pi path is exercised with ``httpx.MockTransport`` so no runtime sidecar is
required.  The python path stubs the Celery worker so no broker is required.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Iterator
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 - register every table on Base.metadata
from app.agent_runtime import dispatch
from app.agent_runtime.capabilities import LEARNING_PAGE_RESOURCE_ARTIFACT, require_capability_set
from app.agent_runtime.orchestration import list_events
from app.agent_runtime.run_tokens import issue_run_token
from app.api.routes import agent_runtime as agent_runtime_routes
from app.core.config import Settings, settings
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app
from app.models.runtime import (
    AgentRun,
    AgentRunIntent,
    AgentRunMutationScope,
    AgentRunStatus,
    AgentRunTriggerType,
    AgentTask,
    AgentTaskStatus,
    AsyncTask,
    LearningPath,
    LearningPathNode,
    LearningSession,
    NodeConversation,
    NodeConversationMessage,
    NodeConversationMessageRole,
    NodeConversationMessageStatus,
    TaskKind,
    TaskStatus,
)


# ── Fixtures ──────────────────────────────────────────────────────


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
def runtime_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point dispatch at a deterministic mock runtime."""
    monkeypatch.setattr(settings, "agent_runtime_backend", "python")
    monkeypatch.setattr(settings, "agent_runtime_action_backends", {})
    monkeypatch.setattr(settings, "agent_runtime_base_url", "http://runtime.test:8080")
    monkeypatch.setattr(settings, "agent_runtime_token", "service-token")
    monkeypatch.setattr(settings, "agent_runtime_timeout_seconds", 3.0)
    monkeypatch.setattr(settings, "agent_runtime_dispatch_fallback", True)
    monkeypatch.setattr(
        settings, "agent_runtime_tool_bridge_base_url", "http://backend.test:8000/"
    )
    monkeypatch.setattr(settings, "agent_run_token_secret", "test-run-secret")


def _seed_run(
    factory: sessionmaker[Session],
    *,
    action_type: str | None = None,
    task_name: str = "generate_concept_explanation",
    run_status: AgentRunStatus = AgentRunStatus.RUNNING,
    task_status: AgentTaskStatus = AgentTaskStatus.QUEUED,
    async_payload: dict | None = None,
    started_at: datetime | None = None,
    created_at: datetime | None = None,
    prompt: str = "讲一下二叉树遍历",
) -> tuple[UUID, UUID, UUID, UUID]:
    """Create a run/task/async task and return their ids plus session id."""
    now = datetime.now(timezone.utc)
    with factory() as db:
        session_id = uuid4()
        node_id = uuid4()
        run = AgentRun(
            learning_session_id=session_id,
            learning_path_node_id=node_id,
            trigger_type=AgentRunTriggerType.CONVERSATION_TURN,
            trigger_ref_type="node_conversation_message",
            trigger_ref_id=uuid4(),
            action_type=action_type,
            run_intent=AgentRunIntent.PRODUCE_ARTIFACT,
            mutation_scope=AgentRunMutationScope.RESOURCE_STUDIO,
            mutation_ref_type="learning_path_node",
            mutation_ref_id=node_id,
            capability_set=LEARNING_PAGE_RESOURCE_ARTIFACT,
            status=run_status,
            started_at=started_at if started_at is not None else now,
            created_at=created_at if created_at is not None else now,
        )
        db.add(run)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            message="补充讲解卡生成任务已排队",
            payload=async_payload if async_payload is not None else {},
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="resource_generation_agent",
            task_name=task_name,
            status=task_status,
            capability_set=LEARNING_PAGE_RESOURCE_ARTIFACT,
            input={
                "mode": "direct_generation",
                "learningSessionId": str(session_id),
                "learningPathNodeId": str(node_id),
                "prompt": prompt,
                "sourceMessageId": None,
            },
            output={},
            error={},
        )
        db.add(task)
        db.flush()
        async_task.payload = {
            **(async_task.payload or {}),
            "agentRunId": str(run.id),
            "agentTaskId": str(task.id),
        }
        db.commit()
        return run.id, task.id, async_task.id, session_id


def _load(factory: sessionmaker[Session], run_id: UUID, task_id: UUID, async_task_id: UUID):
    with factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        return run, task, async_task


def _add_source_message(
    factory: sessionmaker[Session],
    *,
    session_id: UUID,
    node_id: UUID,
    content: str,
) -> UUID:
    """Persist an assistant message that a run spec can reference."""
    with factory() as db:
        conversation = NodeConversation(
            learning_session_id=session_id,
            learning_path_node_id=node_id,
        )
        db.add(conversation)
        db.flush()
        message = NodeConversationMessage(
            conversation_id=conversation.id,
            learning_session_id=session_id,
            learning_path_node_id=node_id,
            role=NodeConversationMessageRole.ASSISTANT,
            content=content,
            status=NodeConversationMessageStatus.COMPLETED,
            source_refs=[],
            message_metadata={},
        )
        db.add(message)
        db.commit()
        return message.id


# ── Config / selection ───────────────────────────────────────────


def test_settings_default_to_pi_backend_and_empty_overrides() -> None:
    resolved = Settings(_env_file=None)

    assert resolved.agent_runtime_backend == "pi"
    assert resolved.agent_runtime_action_backends == {}
    assert resolved.agent_runtime_base_url == "http://localhost:8080"
    assert resolved.agent_runtime_timeout_seconds == 10.0
    assert resolved.agent_runtime_dispatch_fallback is True


def test_settings_parse_action_backends_from_json_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "AGENT_RUNTIME_ACTION_BACKENDS",
        '{"generate_concept_explanation":"pi","node_conversation":"python"}',
    )
    monkeypatch.setenv("AGENT_RUNTIME_BACKEND", "pi")
    monkeypatch.setenv("AGENT_RUNTIME_DISPATCH_FALLBACK", "false")

    resolved = Settings(_env_file=None)

    assert resolved.agent_runtime_backend == "pi"
    assert resolved.agent_runtime_dispatch_fallback is False
    assert resolved.agent_runtime_action_backends == {
        "generate_concept_explanation": "pi",
        "node_conversation": "python",
    }


def test_settings_reject_unknown_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_RUNTIME_BACKEND", "node")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_resolve_backend_prefers_action_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "python")
    monkeypatch.setattr(
        settings,
        "agent_runtime_action_backends",
        {"generate_concept_explanation": "pi"},
    )

    assert dispatch.resolve_backend("generate_concept_explanation") == "pi"
    assert dispatch.resolve_backend("other_action") == "python"

    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    monkeypatch.setattr(
        settings,
        "agent_runtime_action_backends",
        {"generate_concept_explanation": "python"},
    )

    assert dispatch.resolve_backend("generate_concept_explanation") == "python"
    assert dispatch.resolve_backend("other_action") == "pi"


# ── python backend ───────────────────────────────────────────────


def test_default_backend_still_dispatches_to_python_worker(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dispatched: list[str] = []

    class FakeWorker:
        def delay(self, agent_task_id: str) -> SimpleNamespace:
            dispatched.append(agent_task_id)
            return SimpleNamespace(id="celery-task-1")

    monkeypatch.setattr(dispatch, "_python_worker", lambda action_type: FakeWorker())
    run_id, task_id, async_task_id, _ = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    _, task, async_task = _load(db_factory, run_id, task_id, async_task_id)
    assert dispatched == [str(task_id)]
    assert async_task.celery_task_id == "celery-task-1"
    assert dispatch.async_task_uses_pi(async_task) is False


def test_python_dispatch_failure_is_persisted(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing python broker call must converge run/task/async_task to FAILED."""

    class FailingWorker:
        def delay(self, agent_task_id: str) -> SimpleNamespace:
            raise RuntimeError("broker down")

    monkeypatch.setattr(dispatch, "_python_worker", lambda action_type: FailingWorker())
    run_id, task_id, async_task_id, _ = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    run, task, async_task = _load(db_factory, run_id, task_id, async_task_id)
    assert run.status == AgentRunStatus.FAILED
    assert run.failure_type == "transient"
    assert task.status == AgentTaskStatus.FAILED
    assert task.failure_type == "transient"
    assert "broker down" in task.error["message"]
    assert async_task.status == TaskStatus.FAILED
    assert async_task.stage == "dispatch_failed"
    assert "broker down" in async_task.error
    with db_factory() as db:
        assert [event.event_type for event in list_events(db, run_id)] == ["turn_failed"]


# ── pi backend: success ─────────────────────────────────────────


def test_pi_dispatch_posts_run_spec_and_marks_async_task(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(202, json={"accepted": True})

    monkeypatch.setattr(dispatch, "_http_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(
        dispatch,
        "_dispatch_python",
        lambda *args, **kwargs: pytest.fail("python fallback must not run on 202"),
    )
    source_message_text = "二叉树遍历的上下文：" + "前序、中序、后序遍历与递归。" * 200
    run_id, task_id, async_task_id, session_id = _seed_run(db_factory)
    with db_factory() as db:
        task = db.get(AgentTask, task_id)
        assert task is not None
        node_id = UUID(str(task.input["learningPathNodeId"]))
    source_message_id = _add_source_message(
        db_factory,
        session_id=session_id,
        node_id=node_id,
        content=source_message_text,
    )
    with db_factory() as db:
        task = db.get(AgentTask, task_id)
        assert task is not None
        task.input = {**task.input, "sourceMessageId": str(source_message_id)}
        db.commit()

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "http://runtime.test:8080/v1/runs"
    assert request.headers["authorization"] == "Bearer service-token"

    body = json.loads(request.content)
    assert body["runId"] == str(run_id)
    assert body["taskId"] == str(task_id)
    assert body["actionType"] == "generate_concept_explanation"
    assert body["capabilitySet"] == LEARNING_PAGE_RESOURCE_ARTIFACT
    assert body["allowedTools"] == sorted(
        require_capability_set(LEARNING_PAGE_RESOURCE_ARTIFACT).allowed_tools
    )
    assert body["input"] == {
        "prompt": "讲一下二叉树遍历",
        "learningSessionId": str(session_id),
        "learningPathNodeId": str(task.input["learningPathNodeId"]),
        "sourceMessageId": str(source_message_id),
        "sourceMessageText": source_message_text,
    }
    assert body["context"] == {}
    assert body["toolBridge"] == {
        "baseUrl": "http://backend.test:8000",
        "runToken": issue_run_token(run_id),
    }

    run, task, async_task = _load(db_factory, run_id, task_id, async_task_id)
    assert run.status == AgentRunStatus.RUNNING
    assert task.status == AgentTaskStatus.QUEUED
    assert async_task.payload is not None
    assert async_task.payload["agentRuntime"] == "pi"
    assert async_task.payload["runtimeAcceptedAt"]
    assert dispatch.async_task_uses_pi(async_task) is True


@pytest.mark.parametrize("source_kind", ["absent", "not_found"])
def test_pi_run_spec_omits_source_message_text_when_unavailable(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
    source_kind: str,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(202, json={"accepted": True})

    monkeypatch.setattr(dispatch, "_http_transport", httpx.MockTransport(handler))
    run_id, task_id, async_task_id, _ = _seed_run(db_factory)
    missing_id: str | None = None
    if source_kind == "not_found":
        missing_id = str(uuid4())
        with db_factory() as db:
            task = db.get(AgentTask, task_id)
            assert task is not None
            task.input = {**task.input, "sourceMessageId": missing_id}
            db.commit()

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    assert len(requests) == 1
    spec_input = json.loads(requests[0].content)["input"]
    assert "sourceMessageText" not in spec_input
    assert spec_input["sourceMessageId"] == missing_id


def test_pi_dispatch_uses_action_override(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        settings,
        "agent_runtime_action_backends",
        {"generate_concept_explanation": "pi"},
    )
    monkeypatch.setattr(
        dispatch,
        "_http_transport",
        httpx.MockTransport(lambda request: httpx.Response(202, json={"accepted": True})),
    )
    run_id, task_id, async_task_id, _ = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    _, _, async_task = _load(db_factory, run_id, task_id, async_task_id)
    assert dispatch.async_task_uses_pi(async_task) is True


# ── pi backend: failure and fallback ─────────────────────────────


def _failing_transport(kind: str) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if kind == "connect":
            raise httpx.ConnectError("connection refused", request=request)
        if kind == "connect_timeout":
            raise httpx.ConnectTimeout("connect timed out", request=request)
        if kind == "read_timeout":
            raise httpx.ReadTimeout("runtime timed out", request=request)
        if kind == "write_timeout":
            raise httpx.WriteTimeout("write timed out", request=request)
        if kind == "remote_protocol":
            raise httpx.RemoteProtocolError("protocol error", request=request)
        if kind == "read_error":
            raise httpx.ReadError("read failed", request=request)
        if kind == "4xx":
            return httpx.Response(422, json={"error": "invalid run spec"})
        return httpx.Response(500, json={"error": "internal"})

    return httpx.MockTransport(handler)


def _assert_pi_dispatch_failed(
    factory: sessionmaker[Session],
    run_id: UUID,
    task_id: UUID,
    async_task_id: UUID,
) -> None:
    run, task, async_task = _load(factory, run_id, task_id, async_task_id)
    assert run.status == AgentRunStatus.FAILED
    assert run.failure_type == "transient"
    assert task.status == AgentTaskStatus.FAILED
    assert task.failure_type == "transient"
    assert async_task.status == TaskStatus.FAILED
    assert async_task.stage == "dispatch_failed"
    assert "agent runtime" in (async_task.error or "").lower()
    with factory() as db:
        assert [event.event_type for event in list_events(db, run_id)] == ["turn_failed"]


@pytest.mark.parametrize("kind", ["connect", "connect_timeout", "4xx"])
def test_pi_not_accepted_falls_back_to_python_when_enabled(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    monkeypatch.setattr(settings, "agent_runtime_dispatch_fallback", True)
    monkeypatch.setattr(dispatch, "_http_transport", _failing_transport(kind))
    fallbacks: list[str] = []

    def fake_python(db: Session, *, task: AgentTask, action_type: str) -> None:
        fallbacks.append(action_type)

    monkeypatch.setattr(dispatch, "_dispatch_python", fake_python)
    run_id, task_id, async_task_id, _ = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    run, task, async_task = _load(db_factory, run_id, task_id, async_task_id)
    assert fallbacks == ["generate_concept_explanation"]
    assert run.status == AgentRunStatus.RUNNING
    assert task.status == AgentTaskStatus.QUEUED
    assert async_task.status == TaskStatus.QUEUED
    assert dispatch.async_task_uses_pi(async_task) is False


@pytest.mark.parametrize(
    "kind",
    ["read_timeout", "write_timeout", "remote_protocol", "read_error", "5xx"],
)
def test_pi_unknown_outcome_fails_without_fallback_even_when_enabled(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    monkeypatch.setattr(settings, "agent_runtime_dispatch_fallback", True)
    monkeypatch.setattr(dispatch, "_http_transport", _failing_transport(kind))
    monkeypatch.setattr(
        dispatch,
        "_dispatch_python",
        lambda *args, **kwargs: pytest.fail("unknown outcome must not fall back"),
    )
    run_id, task_id, async_task_id, _ = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    _assert_pi_dispatch_failed(db_factory, run_id, task_id, async_task_id)


@pytest.mark.parametrize("kind", ["connect", "connect_timeout", "4xx"])
def test_pi_not_accepted_marks_run_failed_when_fallback_disabled(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    monkeypatch.setattr(settings, "agent_runtime_dispatch_fallback", False)
    monkeypatch.setattr(dispatch, "_http_transport", _failing_transport(kind))
    monkeypatch.setattr(
        dispatch,
        "_dispatch_python",
        lambda *args, **kwargs: pytest.fail("fallback disabled; python must not run"),
    )
    run_id, task_id, async_task_id, _ = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    _assert_pi_dispatch_failed(db_factory, run_id, task_id, async_task_id)


def test_pi_dispatch_missing_run_token_secret_is_a_dispatch_failure(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    monkeypatch.setattr(settings, "agent_runtime_dispatch_fallback", False)
    monkeypatch.setattr(settings, "agent_run_token_secret", "")
    run_id, task_id, async_task_id, _ = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    run, _, async_task = _load(db_factory, run_id, task_id, async_task_id)
    assert run.status == AgentRunStatus.FAILED
    assert "AGENT_RUN_TOKEN_SECRET" in (async_task.error or "")


def test_pi_local_config_error_falls_back_to_python_when_enabled(
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    monkeypatch.setattr(settings, "agent_runtime_dispatch_fallback", True)
    monkeypatch.setattr(settings, "agent_run_token_secret", "")
    fallbacks: list[str] = []
    monkeypatch.setattr(
        dispatch,
        "_dispatch_python",
        lambda db, *, task, action_type: fallbacks.append(action_type),
    )
    run_id, task_id, async_task_id, _ = _seed_run(db_factory)

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, task_id)
        async_task = db.get(AsyncTask, async_task_id)
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)

    run, task, async_task = _load(db_factory, run_id, task_id, async_task_id)
    assert fallbacks == ["generate_concept_explanation"]
    assert run.status == AgentRunStatus.RUNNING
    assert task.status == AgentTaskStatus.QUEUED
    assert async_task.status == TaskStatus.QUEUED
    assert dispatch.async_task_uses_pi(async_task) is False


# ── Cancellation forwarding ─────────────────────────────────────


def test_cancel_remote_run_forwards_idempotent_cancel(
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = uuid4()
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(202, json={"accepted": True})

    monkeypatch.setattr(dispatch, "_http_transport", httpx.MockTransport(handler))

    assert dispatch.cancel_remote_run(run_id) is True
    assert len(requests) == 1
    assert requests[0].method == "POST"
    assert str(requests[0].url) == f"http://runtime.test:8080/v1/runs/{run_id}/cancel"
    assert requests[0].headers["authorization"] == "Bearer service-token"


def test_cancel_remote_run_swallows_transport_and_http_failures(
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setattr(dispatch, "_http_transport", httpx.MockTransport(failing))
    assert dispatch.cancel_remote_run(uuid4()) is False

    monkeypatch.setattr(
        dispatch,
        "_http_transport",
        httpx.MockTransport(lambda request: httpx.Response(500)),
    )
    assert dispatch.cancel_remote_run(uuid4()) is False


@pytest.fixture()
def client(
    db_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    monkeypatch.setattr(agent_runtime_routes, "session_factory", db_factory)
    monkeypatch.setattr(agent_runtime_routes, "_SSE_POLL_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(agent_runtime_routes, "_SSE_MAX_POLL_SECONDS", 1.0)

    app = create_app()

    @asynccontextmanager
    async def _noop_lifespan(_app: FastAPI):
        yield

    app.router.lifespan_context = _noop_lifespan

    def _override_db():
        with db_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_cancel_route_forwards_only_pi_dispatched_runs(
    client: TestClient,
    db_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    forwarded: list[UUID] = []
    monkeypatch.setattr(
        agent_runtime_routes,
        "cancel_remote_run",
        lambda run_id: forwarded.append(run_id) or True,
    )
    pi_run_id, _, _, _ = _seed_run(
        db_factory,
        async_payload={"agentRuntime": "pi", "runtimeAcceptedAt": "2026-01-01T00:00:00+00:00"},
    )
    python_run_id, _, _, _ = _seed_run(db_factory)

    response = client.post(f"/api/v1/agent-runs/{pi_run_id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert forwarded == [pi_run_id]

    response = client.post(f"/api/v1/agent-runs/{python_run_id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert forwarded == [pi_run_id]


def test_cancel_route_is_not_blocked_when_forwarding_fails(
    client: TestClient,
    db_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agent_runtime_routes, "cancel_remote_run", lambda run_id: False)
    run_id, _, _, _ = _seed_run(
        db_factory,
        async_payload={"agentRuntime": "pi", "runtimeAcceptedAt": "2026-01-01T00:00:00+00:00"},
    )

    response = client.post(f"/api/v1/agent-runs/{run_id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


# ── Route integration through the dispatch layer ────────────────


def _seed_resource_studio_graph(
    factory: sessionmaker[Session],
) -> tuple[UUID, UUID]:
    with factory() as db:
        session = LearningSession(student_id="student-1")
        db.add(session)
        db.flush()
        path = LearningPath(
            learning_session_id=session.id,
            version=1,
            rationale="test path",
        )
        db.add(path)
        db.flush()
        node = LearningPathNode(
            learning_path_id=path.id,
            position=1,
            node_type="remedial",
            module="tree_binary_tree",
            title="二叉树遍历",
            knowledge_node_refs=["KB/tree_binary_tree/tree_traversal"],
        )
        db.add(node)
        db.commit()
        return session.id, node.id


def test_resource_studio_route_dispatches_to_pi(
    client: TestClient,
    db_factory: sessionmaker[Session],
    runtime_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(202, json={"accepted": True})

    monkeypatch.setattr(dispatch, "_http_transport", httpx.MockTransport(handler))
    session_id, node_id = _seed_resource_studio_graph(db_factory)

    response = client.post(
        f"/api/v1/learning-sessions/{session_id}/path-nodes/{node_id}"
        "/resource-studio/items/concept_explanation/versions",
        json={"prompt": "讲一下二叉树遍历"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "running"
    assert body["eventsUrl"] == f"/api/v1/agent-runs/{body['agentRunId']}/events"
    assert len(requests) == 1
    assert json.loads(requests[0].content)["runId"] == body["agentRunId"]

    with db_factory() as db:
        async_task = (
            db.query(AsyncTask)
            .order_by(AsyncTask.created_at.desc())
            .first()
        )
        assert async_task is not None
        assert (async_task.payload or {})["agentRuntime"] == "pi"
