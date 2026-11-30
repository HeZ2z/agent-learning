"""Python/pi parity for the generate_concept_explanation workflow.

The python path runs the real Celery worker body against an in-memory SQLite
database with fake LLM/retrieval seams.  The pi path dispatches through
``dispatch`` (``httpx.MockTransport`` returns 202), creates the artifact through
the internal tool bridge with the run-scoped token, and reports the equivalent
canonical events to the ingest endpoint.  Both paths are then observed through
the same database projection: run/task state, ResourceStudioVersion, governance
review, trace, and the frontend-visible event sequence.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Iterator
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 - register every table on Base.metadata
from app.agent_runtime import dispatch
from app.agent_runtime.orchestration import (
    AgentRunCancelledError,
    cancel_agent_run,
    create_concept_explanation_run,
    list_events,
)
from app.agent_runtime.run_tokens import issue_run_token
from app.agent_runtime.tools.vector_retrieval import RetrievalCitation, VectorRetrievalError
from app.agent_runtime.workers import resource_generation
from app.api.routes import agent_runtime as agent_runtime_routes
from app.core.config import settings
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app
from app.models.resource_studio import (
    GovernanceReview,
    GovernanceReviewTask,
    ResourceStudioVersion,
)
from app.models.runtime import (
    AgentRun,
    AgentRunStatus,
    AgentTask,
    AgentTaskStatus,
    AgentTrace,
    AsyncTask,
    LearningPath,
    LearningPathNode,
    LearningSession,
    NodeConversation,
    NodeConversationMessage,
    NodeConversationMessageRole,
    NodeConversationMessageStatus,
    TaskStatus,
)
from app.services import governance as governance_module
from fixtures.concept_explanation_golden import GOLDEN_CASES, expected_student_event_types

TERMINAL_EVENT_TYPES = frozenset({"turn_completed", "turn_failed", "turn_stopped"})


# ── DB helpers ────────────────────────────────────────────────────


def _db_factory() -> tuple[Any, sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return engine, factory


def _seed_graph(
    factory: sessionmaker[Session],
    *,
    source_message_text: str | None,
) -> dict[str, UUID]:
    with factory() as db:
        session = LearningSession(student_id="student-parity")
        db.add(session)
        db.flush()

        path = LearningPath(
            learning_session_id=session.id,
            version=1,
            rationale="parity path",
        )
        db.add(path)
        db.flush()

        node = LearningPathNode(
            learning_path_id=path.id,
            position=1,
            node_type="remedial",
            module="tree_binary_tree",
            title="二叉树遍历",
            status="available",
            completion_mode="mainline",
            track="mainline",
            knowledge_node_refs=["KB/tree_binary_tree/tree_traversal"],
        )
        db.add(node)
        db.flush()
        session.current_learning_path_id = path.id

        source_message_id: UUID | None = None
        if source_message_text is not None:
            conversation = NodeConversation(
                learning_session_id=session.id,
                learning_path_node_id=node.id,
            )
            db.add(conversation)
            db.flush()
            message = NodeConversationMessage(
                conversation_id=conversation.id,
                learning_session_id=session.id,
                learning_path_node_id=node.id,
                role=NodeConversationMessageRole.ASSISTANT,
                content=source_message_text,
                status=NodeConversationMessageStatus.COMPLETED,
                source_refs=[],
                message_metadata={},
            )
            db.add(message)
            db.flush()
            source_message_id = message.id

        db.commit()
        return {
            "session_id": session.id,
            "path_id": path.id,
            "node_id": node.id,
            "source_message_id": source_message_id,
        }


def _create_run(
    factory: sessionmaker[Session],
    graph: dict[str, UUID],
    case: dict[str, Any],
) -> dict[str, UUID]:
    with factory() as db:
        run, task, async_task = create_concept_explanation_run(
            db,
            learning_session_id=graph["session_id"],
            learning_path_node_id=graph["node_id"],
            prompt=case["prompt"],
            source_message_id=graph["source_message_id"],
        )
        return {
            "run_id": run.id,
            "task_id": task.id,
            "async_task_id": async_task.id,
            "session_id": graph["session_id"],
            "node_id": graph["node_id"],
        }


# ── Seams ─────────────────────────────────────────────────────────


def _citation_objects(case: dict[str, Any]) -> list[RetrievalCitation]:
    return [
        RetrievalCitation(
            citation_id=item["citationId"],
            source_type=item["sourceType"],
            source_ref=item["sourceRef"],
            knowledge_node_id=item["knowledgeNodeId"],
            display_label=item["label"],
            snippet=item["snippet"],
            scope=item["scope"],
        )
        for item in case["citations"]
    ]


def _install_seams(monkeypatch: pytest.MonkeyPatch, case: dict[str, Any]) -> None:
    monkeypatch.setattr(settings, "llm_api_key", "test-llm-key")
    monkeypatch.setattr(settings, "agent_run_token_secret", "test-run-token-secret")
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    monkeypatch.setattr(settings, "agent_runtime_action_backends", {})
    monkeypatch.setattr(settings, "agent_runtime_base_url", "http://runtime.test:8080")
    monkeypatch.setattr(settings, "agent_runtime_token", "service-token")
    monkeypatch.setattr(settings, "agent_runtime_timeout_seconds", 3.0)
    monkeypatch.setattr(settings, "agent_runtime_dispatch_fallback", False)
    monkeypatch.setattr(
        settings, "agent_runtime_tool_bridge_base_url", "http://backend.test:8000/"
    )
    # Governance dispatch is out of scope; keep the test broker-free.
    monkeypatch.setattr(governance_module, "_dispatch_celery_task", lambda *args: None)

    def fake_retrieval(
        db: Session,
        learning_path_node_id: UUID,
        *,
        query_text: str = "",
        top_k: int = 5,
        allow_one_hop: bool = True,
    ) -> list[RetrievalCitation]:
        if case.get("retrieval_error"):
            raise VectorRetrievalError(str(case["retrieval_error"]))
        return _citation_objects(case)

    monkeypatch.setattr(
        "app.agent_runtime.tools.vector_retrieval.retrieve_learning_source_citations",
        fake_retrieval,
    )

    class FakeCompletions:
        def create(self, **kwargs: Any) -> Any:
            if case.get("llm_raises"):
                message = str(case["llm_raises"])
                if case.get("llm_error_type") == "TimeoutError":
                    raise TimeoutError(message)
                raise RuntimeError(message)
            raw = case["llm_output"]
            if not isinstance(raw, str):
                raw = json.dumps(raw, ensure_ascii=False)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=raw))]
            )

    class FakeOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(resource_generation, "OpenAI", FakeOpenAI)


# ── Python path ───────────────────────────────────────────────────


def _run_python_path(
    factory: sessionmaker[Session],
    ids: dict[str, UUID],
    case: dict[str, Any],
) -> None:
    with factory() as db:
        if case["expected_failure_code"] == "cancelled":
            cancel_agent_run(db, ids["run_id"])
            with pytest.raises(AgentRunCancelledError):
                resource_generation.run_generate_concept_explanation(db, ids["task_id"])
            return
        try:
            resource_generation.run_generate_concept_explanation(db, ids["task_id"])
        except Exception:
            # Business failures are expected for the failure golden cases.
            return


# ── Pi path ───────────────────────────────────────────────────────


def _auth_headers(run_id: UUID) -> dict[str, str]:
    return {
        "X-Agent-Run-Id": str(run_id),
        "X-Agent-Run-Token": issue_run_token(run_id),
    }


def _canonical_event(
    event_type: str,
    seq: int,
    *,
    message: str = "",
    status: str = "running",
    payload: dict[str, Any] | None = None,
    visibility: str = "student",
) -> dict[str, Any]:
    return {
        "eventType": event_type,
        "seq": seq,
        "visibility": visibility,
        "status": status,
        "message": message,
        "payload": payload or {},
        "createdAt": "2026-10-19T12:00:00+00:00",
    }


def _studio_citations(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "citationId": item["citation_id"],
            "sourceType": item["source_type"],
            "sourceRef": item["source_ref"],
            "label": item["display_label"],
            "snippet": item["snippet"],
            "locator": {
                "kind": "segment",
                "sourceId": item["knowledge_node_id"],
                "segmentId": item["source_ref"],
            },
        }
        for item in raw
    ]


def _make_client(factory: sessionmaker[Session]) -> TestClient:
    app = create_app()

    @asynccontextmanager
    async def _noop_lifespan(_app: FastAPI):
        yield

    app.router.lifespan_context = _noop_lifespan

    def _override_db() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    return TestClient(app)


def _success_events(
    *,
    version_id: str,
    title: str,
) -> list[dict[str, Any]]:
    return [
        _canonical_event("run_started", 1),
        _canonical_event("agent_step_started", 2),
        _canonical_event("agent_step_completed", 3, visibility="internal"),
        _canonical_event("agent_step_started", 4),
        _canonical_event("agent_step_completed", 5, visibility="internal"),
        _canonical_event(
            "artifact_created",
            6,
            message="已生成补充讲解卡",
            payload={
                "resourceStudioVersionId": version_id,
                "resourceType": "concept_explanation",
                "title": title,
            },
        ),
        _canonical_event("run_completed", 7, message="补充讲解卡生成完成", status="completed"),
    ]


def _generation_failure_events(
    failure_code: str,
    failure_message: str,
) -> list[dict[str, Any]]:
    return [
        _canonical_event("run_started", 1),
        _canonical_event("agent_step_started", 2),
        _canonical_event("agent_step_completed", 3, visibility="internal"),
        _canonical_event("agent_step_started", 4),
        _canonical_event("agent_step_completed", 5, visibility="internal"),
        _canonical_event(
            "run_failed",
            6,
            message="补充讲解卡生成失败",
            status="failed",
            payload={"code": failure_code, "message": failure_message},
        ),
    ]


def _semantic_failure_events(failure_message: str) -> list[dict[str, Any]]:
    return [
        _canonical_event("run_started", 1),
        _canonical_event("agent_step_started", 2),
        _canonical_event(
            "run_failed",
            3,
            message="补充讲解卡生成失败",
            status="failed",
            payload={"code": "semantic", "message": failure_message},
        ),
    ]


def _run_pi_path(
    factory: sessionmaker[Session],
    ids: dict[str, UUID],
    case: dict[str, Any],
    *,
    failure_message: str | None,
) -> None:
    client = _make_client(factory)
    run_id = ids["run_id"]
    node_id = ids["node_id"]
    headers = _auth_headers(run_id)
    try:
        # 1. Dispatch to the runtime; only a 202 means the backend stops here.
        with factory() as db:
            run = db.get(AgentRun, run_id)
            task = db.get(AgentTask, ids["task_id"])
            async_task = db.get(AsyncTask, ids["async_task_id"])
            assert run is not None and task is not None and async_task is not None
            dispatch.dispatch_agent_task(
                db, run=run, task=task, async_task=async_task
            )
            assert (async_task.payload or {}).get("agentRuntime") == "pi"

        # 2. Empty-citation / cancellation cases still go through the bridge so
        # the test covers the same tool authorization path.
        retrieval = client.post(
            "/internal/agent-tools/vector_retrieval_tool",
            json={
                "runId": str(run_id),
                "args": {
                    "learning_path_node_id": str(node_id),
                    "query_text": case["prompt"],
                    "top_k": 5,
                    "allow_one_hop": True,
                },
            },
            headers=headers,
        )
        assert retrieval.status_code == 200, retrieval.text
        retrieval_body = retrieval.json()

        code = case["expected_failure_code"]
        if code == "cancelled":
            cancelled = client.post(f"/api/v1/agent-runs/{run_id}/cancel")
            assert cancelled.status_code == 200
            events = [
                _canonical_event("run_started", 1),
                _canonical_event(
                    "run_cancelled",
                    2,
                    message="已停止生成",
                    status="cancelled",
                    payload={"reason": "cancelled_by_request"},
                ),
            ]
        elif code is None:
            assert retrieval_body["ok"] is True, retrieval_body
            citations = _studio_citations(retrieval_body["result"])
            assert [
                {key: item.get(key) for key in ("citationId", "sourceRef", "snippet")}
                for item in citations
            ] == [
                {key: item.get(key) for key in ("citationId", "sourceRef", "snippet")}
                for item in case["citations"]
            ]
            created = client.post(
                "/internal/agent-tools/create_resource_studio_version",
                json={
                    "runId": str(run_id),
                    "args": {
                        "learning_session_id": str(ids["session_id"]),
                        "learning_path_node_id": str(node_id),
                        "title": case["expected_title"],
                        "content": case["expected_content"],
                        "citations": citations,
                        "generation_input": {
                            "agentRunId": str(run_id),
                            "agentTaskId": str(ids["task_id"]),
                            "promptPreview": case["prompt"][:200],
                            "citationIds": [item["citationId"] for item in citations],
                        },
                    },
                },
                headers=headers,
            )
            assert created.status_code == 200, created.text
            created_body = created.json()
            assert created_body["ok"] is True, created_body
            version_id = created_body["result"]["versionId"]
            assert created_body["result"]["title"] == case["expected_title"]
            events = _success_events(
                version_id=version_id,
                title=created_body["result"]["title"],
            )
        elif code == "semantic":
            assert retrieval_body["ok"] is False
            assert retrieval_body["error"]["code"] == "VECTOR_RETRIEVAL_FAILED"
            events = _semantic_failure_events(failure_message or "检索失败")
        else:
            # Retrieval succeeded; the runtime fails while generating/persisting.
            assert retrieval_body["ok"] is True, retrieval_body
            assert failure_message is not None
            events = _generation_failure_events(str(code), failure_message)

        reported = client.post(
            f"/internal/agent-runs/{run_id}/events",
            json={"events": events},
            headers=headers,
        )
        assert reported.status_code == 200, reported.text
    finally:
        client.close()


# ── Observation ───────────────────────────────────────────────────


@dataclass
class _Observation:
    run_status: str
    run_failure_type: str | None
    run_failure_summary: str | None
    task_status: str
    task_failure_type: str | None
    task_error_message: str | None
    task_output: dict[str, Any]
    async_status: str
    version: dict[str, Any] | None
    review: dict[str, Any] | None
    review_task_perspectives: list[str]
    trace: dict[str, Any] | None
    snapshot: dict[str, Any] | None
    student_event_types: list[str]
    terminal_event_types: list[str]


def _observe(factory: sessionmaker[Session], ids: dict[str, UUID]) -> _Observation:
    with factory() as db:
        run = db.get(AgentRun, ids["run_id"])
        task = db.get(AgentTask, ids["task_id"])
        async_task = db.get(AsyncTask, ids["async_task_id"])
        assert run is not None and task is not None and async_task is not None

        version = db.scalar(
            select(ResourceStudioVersion).where(
                ResourceStudioVersion.agent_run_id == run.id
            )
        )
        version_view: dict[str, Any] | None = None
        snapshot: dict[str, Any] | None = None
        if version is not None:
            version_view = {
                "version_id": str(version.id),
                "title": version.title,
                "content": version.content,
                "citations": version.citations,
                "resource_type": version.resource_type,
                "generation_status": version.generation_status,
                "governance_status": version.governance_status,
                "agent_run_linked": version.agent_run_id == run.id,
            }
            snapshot = version.review_input_snapshot

        review = db.scalar(
            select(GovernanceReview).where(GovernanceReview.agent_run_id == run.id)
        )
        review_view: dict[str, Any] | None = None
        perspectives: list[str] = []
        if review is not None:
            review_view = {
                "status": review.status,
                "attempt": review.attempt,
            }
            perspectives = sorted(
                db.scalars(
                    select(GovernanceReviewTask.perspective).where(
                        GovernanceReviewTask.review_id == review.id
                    )
                ).all()
            )

        trace = db.scalar(
            select(AgentTrace).where(
                AgentTrace.learning_session_id == run.learning_session_id,
                AgentTrace.action == "major_agent_result",
            )
        )
        trace_view = (
            {
                "agent": trace.agent,
                "action": trace.action,
                "evidence_summary": trace.evidence_summary,
                "output_summary": trace.output_summary,
                "adopted": trace.adopted,
            }
            if trace is not None
            else None
        )

        events = list_events(db, run.id)
        student_types = [
            event.event_type for event in events if event.visibility == "student"
        ]
        terminal_types = [
            event.event_type for event in events if event.event_type in TERMINAL_EVENT_TYPES
        ]

        return _Observation(
            run_status=run.status.value,
            run_failure_type=run.failure_type,
            run_failure_summary=run.failure_summary,
            task_status=task.status.value,
            task_failure_type=task.failure_type,
            task_error_message=(task.error or {}).get("message"),
            task_output=dict(task.output or {}),
            async_status=async_task.status.value,
            version=version_view,
            review=review_view,
            review_task_perspectives=perspectives,
            trace=trace_view,
            snapshot=snapshot,
            student_event_types=student_types,
            terminal_event_types=terminal_types,
        )


def _normalized_snapshot(snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
    if snapshot is None:
        return None
    return {
        key: value
        for key, value in snapshot.items()
        if key not in {"generationTimestamp", "agentTaskId", "agentRunId"}
    }


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture()
def dbs() -> Iterator[tuple[sessionmaker[Session], sessionmaker[Session]]]:
    py_engine, py_factory = _db_factory()
    pi_engine, pi_factory = _db_factory()
    try:
        yield py_factory, pi_factory
    finally:
        Base.metadata.drop_all(py_engine)
        py_engine.dispose()
        Base.metadata.drop_all(pi_engine)
        pi_engine.dispose()


def _patch_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        dispatch,
        "_http_transport",
        httpx.MockTransport(
            lambda request: httpx.Response(202, json={"accepted": True})
        ),
    )


# ── Golden parity cases ──────────────────────────────────────────


@pytest.mark.parametrize("case", GOLDEN_CASES, ids=[case["id"] for case in GOLDEN_CASES])
def test_golden_case_python_and_pi_paths_converge_identically(
    case: dict[str, Any],
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    py_factory, pi_factory = dbs
    _install_seams(monkeypatch, case)
    _patch_transport(monkeypatch)

    py_graph = _seed_graph(py_factory, source_message_text=case["source_message_text"])
    py_ids = _create_run(py_factory, py_graph, case)
    _run_python_path(py_factory, py_ids, case)
    py_obs = _observe(py_factory, py_ids)

    pi_graph = _seed_graph(pi_factory, source_message_text=case["source_message_text"])
    pi_ids = _create_run(pi_factory, pi_graph, case)
    _run_pi_path(
        pi_factory,
        pi_ids,
        case,
        failure_message=py_obs.run_failure_summary,
    )
    pi_obs = _observe(pi_factory, pi_ids)

    expected_events = expected_student_event_types(case)
    assert py_obs.student_event_types == expected_events
    assert pi_obs.student_event_types == expected_events
    assert py_obs.terminal_event_types == expected_events[-1:]
    assert pi_obs.terminal_event_types == expected_events[-1:]

    code = case["expected_failure_code"]
    if code is None:
        assert py_obs.run_status == pi_obs.run_status == AgentRunStatus.GOVERNING.value
    elif code == "cancelled":
        assert py_obs.run_status == pi_obs.run_status == AgentRunStatus.CANCELLED.value
    else:
        assert py_obs.run_status == pi_obs.run_status == AgentRunStatus.FAILED.value
        assert py_obs.run_failure_type == pi_obs.run_failure_type == code
        assert py_obs.task_failure_type == pi_obs.task_failure_type == code
        assert py_obs.task_error_message == pi_obs.task_error_message
        assert py_obs.run_failure_summary == pi_obs.run_failure_summary
    assert py_obs.task_status == pi_obs.task_status
    assert py_obs.async_status == pi_obs.async_status

    def _version_without_id(observation: _Observation) -> dict[str, Any] | None:
        if observation.version is None:
            return None
        return {
            key: value
            for key, value in observation.version.items()
            if key != "version_id"
        }

    assert _version_without_id(py_obs) == _version_without_id(pi_obs)
    if code is None:
        assert py_obs.version is not None
        assert py_obs.version["title"] == case["expected_title"]
        assert py_obs.version["content"] == case["expected_content"]
        assert py_obs.version["governance_status"] == "review_pending"
        assert py_obs.review == pi_obs.review == {"status": "evaluating", "attempt": 1}
        assert py_obs.review_task_perspectives == pi_obs.review_task_perspectives == [
            "fact_consistency",
            "resource_usability",
        ]
        assert py_obs.trace == pi_obs.trace
        assert py_obs.trace is not None
        assert py_obs.trace["action"] == "major_agent_result"
        assert _normalized_snapshot(py_obs.snapshot) == _normalized_snapshot(
            pi_obs.snapshot
        )
        assert py_obs.task_output["title"] == case["expected_title"]
        assert py_obs.task_output["resourceType"] == "concept_explanation"
        assert (
            py_obs.task_output["resourceStudioVersionId"]
            == py_obs.version["version_id"]
        )
        assert (
            pi_obs.task_output["resourceStudioVersionId"]
            == pi_obs.version["version_id"]
        )
        assert {
            key: value
            for key, value in py_obs.task_output.items()
            if key != "resourceStudioVersionId"
        } == {
            key: value
            for key, value in pi_obs.task_output.items()
            if key != "resourceStudioVersionId"
        }
    else:
        assert py_obs.version is None and pi_obs.version is None
        assert py_obs.review is None and pi_obs.review is None
        assert py_obs.trace is None and pi_obs.trace is None


# ── Cancellation / idempotency / failure mapping ─────────────────


def _seed_dispatched_run(
    factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    *,
    prompt: str = "讲一下二叉树遍历",
) -> dict[str, UUID]:
    _patch_transport(monkeypatch)
    case = {
        "id": "manual",
        "prompt": prompt,
        "source_message_text": None,
        "citations": [],
        "llm_output": "",
        "expected_failure_code": None,
    }
    graph = _seed_graph(factory, source_message_text=None)
    ids = _create_run(factory, graph, case)
    with factory() as db:
        run = db.get(AgentRun, ids["run_id"])
        task = db.get(AgentTask, ids["task_id"])
        async_task = db.get(AsyncTask, ids["async_task_id"])
        assert run is not None and task is not None and async_task is not None
        dispatch.dispatch_agent_task(db, run=run, task=task, async_task=async_task)
    return ids


def _report(
    client: TestClient,
    run_id: UUID,
    events: list[dict[str, Any]],
) -> httpx.Response:
    return client.post(
        f"/internal/agent-runs/{run_id}/events",
        json={"events": events},
        headers=_auth_headers(run_id),
    )


def test_failure_code_maps_to_failure_type_and_summary(
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pi_factory = dbs
    _install_seams(
        monkeypatch,
        {
            "id": "manual",
            "prompt": "讲一下",
            "source_message_text": None,
            "citations": [],
            "llm_output": "",
            "expected_failure_code": None,
        },
    )
    ids = _seed_dispatched_run(pi_factory, monkeypatch)
    run_id = ids["run_id"]

    client = _make_client(pi_factory)
    try:
        response = _report(
            client,
            run_id,
            [
                _canonical_event("run_started", 1),
                _canonical_event(
                    "run_failed",
                    2,
                    status="failed",
                    payload={"code": "validation_failed", "message": "schema mismatch"},
                ),
            ],
        )
        assert response.status_code == 200
    finally:
        client.close()

    with pi_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, ids["task_id"])
        assert run is not None and task is not None
        assert run.status == AgentRunStatus.FAILED
        assert run.failure_type == "validation_failed"
        assert run.failure_summary == "schema mismatch"
        assert task.failure_type == "validation_failed"
        assert task.error == {"message": "schema mismatch"}
        events = list_events(db, run_id)
    assert [event.event_type for event in events] == ["turn_started", "turn_failed"]


def test_unknown_failure_code_degrades_to_transient(
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pi_factory = dbs
    _install_seams(
        monkeypatch,
        {
            "id": "manual",
            "prompt": "讲一下",
            "source_message_text": None,
            "citations": [],
            "llm_output": "",
            "expected_failure_code": None,
        },
    )
    ids = _seed_dispatched_run(pi_factory, monkeypatch)
    client = _make_client(pi_factory)
    try:
        _report(
            client,
            ids["run_id"],
            [
                _canonical_event("run_started", 1),
                _canonical_event(
                    "run_failed",
                    2,
                    status="failed",
                    payload={"code": "execution_error", "message": "boom"},
                ),
            ],
        )
    finally:
        client.close()

    with pi_factory() as db:
        run = db.get(AgentRun, ids["run_id"])
        assert run is not None
        assert run.failure_type == "transient"
        assert run.failure_summary == "boom"


def test_duplicate_success_report_does_not_duplicate_state_or_events(
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pi_factory = dbs
    case = next(item for item in GOLDEN_CASES if item["id"] == "success_direct_basic")
    _install_seams(monkeypatch, case)
    graph = _seed_graph(pi_factory, source_message_text=None)
    ids = _create_run(pi_factory, graph, case)
    client = _make_client(pi_factory)
    try:
        # Create the artifact first through the bridge.
        retrieval = client.post(
            "/internal/agent-tools/vector_retrieval_tool",
            json={
                "runId": str(ids["run_id"]),
                "args": {
                    "learning_path_node_id": str(ids["node_id"]),
                    "query_text": case["prompt"],
                },
            },
            headers=_auth_headers(ids["run_id"]),
        )
        citations = _studio_citations(retrieval.json()["result"])
        created = client.post(
            "/internal/agent-tools/create_resource_studio_version",
            json={
                "runId": str(ids["run_id"]),
                "args": {
                    "learning_session_id": str(ids["session_id"]),
                    "learning_path_node_id": str(ids["node_id"]),
                    "title": case["expected_title"],
                    "content": case["expected_content"],
                    "citations": citations,
                    "generation_input": {"agentRunId": str(ids["run_id"])},
                },
            },
            headers=_auth_headers(ids["run_id"]),
        )
        version_id = created.json()["result"]["versionId"]
        events = _success_events(version_id=version_id, title=case["expected_title"])

        first = _report(client, ids["run_id"], events)
        second = _report(client, ids["run_id"], events)
        assert first.status_code == 200 and second.status_code == 200
        assert first.json()["accepted"] > 0
        assert second.json() == {"accepted": 0, "skipped": len(events)}
    finally:
        client.close()

    with pi_factory() as db:
        assert db.scalar(
            select(ResourceStudioVersion).where(
                ResourceStudioVersion.agent_run_id == ids["run_id"]
            )
        ) is not None
        assert db.scalar(
            select(AgentTrace).where(
                AgentTrace.learning_session_id == ids["session_id"],
                AgentTrace.action == "major_agent_result",
            )
        ) is not None
        assert db.scalar(
            select(GovernanceReview).where(
                GovernanceReview.agent_run_id == ids["run_id"]
            )
        ) is not None
        run = db.get(AgentRun, ids["run_id"])
        assert run is not None and run.status == AgentRunStatus.GOVERNING
        events = list_events(db, ids["run_id"])
    assert sum(event.event_type == "artifact_created" for event in events) == 1
    assert sum(event.event_type in TERMINAL_EVENT_TYPES for event in events) == 1


def test_artifact_reported_in_earlier_batch_is_used_for_completion(
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pi_factory = dbs
    case = next(item for item in GOLDEN_CASES if item["id"] == "success_direct_basic")
    _install_seams(monkeypatch, case)
    graph = _seed_graph(pi_factory, source_message_text=None)
    ids = _create_run(pi_factory, graph, case)
    client = _make_client(pi_factory)
    try:
        retrieval = client.post(
            "/internal/agent-tools/vector_retrieval_tool",
            json={
                "runId": str(ids["run_id"]),
                "args": {
                    "learning_path_node_id": str(ids["node_id"]),
                    "query_text": case["prompt"],
                },
            },
            headers=_auth_headers(ids["run_id"]),
        )
        citations = _studio_citations(retrieval.json()["result"])
        created = client.post(
            "/internal/agent-tools/create_resource_studio_version",
            json={
                "runId": str(ids["run_id"]),
                "args": {
                    "learning_session_id": str(ids["session_id"]),
                    "learning_path_node_id": str(ids["node_id"]),
                    "title": case["expected_title"],
                    "content": case["expected_content"],
                    "citations": citations,
                    "generation_input": {"agentRunId": str(ids["run_id"])},
                },
            },
            headers=_auth_headers(ids["run_id"]),
        )
        version_id = created.json()["result"]["versionId"]

        artifact = _report(
            client,
            ids["run_id"],
            [
                _canonical_event("run_started", 1),
                _canonical_event("agent_step_started", 2),
                _canonical_event(
                    "artifact_created",
                    3,
                    payload={
                        "resourceStudioVersionId": version_id,
                        "resourceType": "concept_explanation",
                        "title": case["expected_title"],
                    },
                ),
            ],
        )
        assert artifact.status_code == 200
        completed = _report(
            client,
            ids["run_id"],
            [_canonical_event("run_completed", 4, status="completed")],
        )
        assert completed.status_code == 200
    finally:
        client.close()

    with pi_factory() as db:
        run = db.get(AgentRun, ids["run_id"])
        task = db.get(AgentTask, ids["task_id"])
        assert run is not None and task is not None
        assert run.status == AgentRunStatus.GOVERNING
        assert task.status == AgentTaskStatus.COMPLETED
        assert (task.output or {}).get("resourceStudioVersionId") == version_id
        version = db.scalar(
            select(ResourceStudioVersion).where(
                ResourceStudioVersion.agent_run_id == ids["run_id"]
            )
        )
        assert version is not None and version.governance_status == "review_pending"
        events = list_events(db, ids["run_id"])
    assert [event.event_type for event in events] == [
        "turn_started",
        "agent_step_started",
        "artifact_created",
        "turn_completed",
    ]


def test_completion_without_usable_artifact_event_falls_back_to_run_lineage(
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pi_factory = dbs
    case = next(item for item in GOLDEN_CASES if item["id"] == "success_direct_basic")
    _install_seams(monkeypatch, case)
    graph = _seed_graph(pi_factory, source_message_text=None)
    ids = _create_run(pi_factory, graph, case)
    client = _make_client(pi_factory)
    try:
        retrieval = client.post(
            "/internal/agent-tools/vector_retrieval_tool",
            json={
                "runId": str(ids["run_id"]),
                "args": {
                    "learning_path_node_id": str(ids["node_id"]),
                    "query_text": case["prompt"],
                },
            },
            headers=_auth_headers(ids["run_id"]),
        )
        citations = _studio_citations(retrieval.json()["result"])
        created = client.post(
            "/internal/agent-tools/create_resource_studio_version",
            json={
                "runId": str(ids["run_id"]),
                "args": {
                    "learning_session_id": str(ids["session_id"]),
                    "learning_path_node_id": str(ids["node_id"]),
                    "title": case["expected_title"],
                    "content": case["expected_content"],
                    "citations": citations,
                    "generation_input": {"agentRunId": str(ids["run_id"])},
                },
            },
            headers=_auth_headers(ids["run_id"]),
        )
        version_id = created.json()["result"]["versionId"]

        # The completion report carries a version id that is not a UUID; the
        # converger must fall back to the version linked by agent_run_id.
        response = _report(
            client,
            ids["run_id"],
            [
                _canonical_event("run_started", 1),
                _canonical_event(
                    "artifact_created",
                    2,
                    payload={
                        "resourceStudioVersionId": "not-a-uuid",
                        "resourceType": "concept_explanation",
                        "title": "ignored",
                    },
                ),
                _canonical_event("run_completed", 3, status="completed"),
            ],
        )
        assert response.status_code == 200
    finally:
        client.close()

    with pi_factory() as db:
        run = db.get(AgentRun, ids["run_id"])
        task = db.get(AgentTask, ids["task_id"])
        assert run is not None and task is not None
        assert run.status == AgentRunStatus.GOVERNING
        assert task.status == AgentTaskStatus.COMPLETED
        # Persisted version lineage wins over the malformed payload id.
        assert (task.output or {}).get("resourceStudioVersionId") == version_id
        assert (task.output or {}).get("title") == case["expected_title"]
        version = db.scalar(
            select(ResourceStudioVersion).where(
                ResourceStudioVersion.agent_run_id == ids["run_id"]
            )
        )
        assert version is not None and version.governance_status == "review_pending"
        events = list_events(db, ids["run_id"])
    assert [event.event_type for event in events] == [
        "turn_started",
        "artifact_created",
        "turn_completed",
    ]


def test_duplicate_failure_and_late_failure_after_success_are_idempotent(
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pi_factory = dbs
    _install_seams(
        monkeypatch,
        {
            "id": "manual",
            "prompt": "讲一下",
            "source_message_text": None,
            "citations": [],
            "llm_output": "",
            "expected_failure_code": None,
        },
    )
    ids = _seed_dispatched_run(pi_factory, monkeypatch)
    run_id = ids["run_id"]
    failure_events = [
        _canonical_event("run_started", 1),
        _canonical_event(
            "run_failed",
            2,
            status="failed",
            payload={"code": "transient", "message": "network error"},
        ),
    ]
    client = _make_client(pi_factory)
    try:
        assert _report(client, run_id, failure_events).status_code == 200
        duplicate = _report(client, run_id, failure_events)
        assert duplicate.status_code == 200
        assert duplicate.json() == {"accepted": 0, "skipped": 2}
    finally:
        client.close()

    with pi_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None and run.status == AgentRunStatus.FAILED
        events = list_events(db, run_id)
    assert [event.event_type for event in events] == ["turn_started", "turn_failed"]

    # A late failure after success must not append a second terminal event.
    success_case = next(
        item for item in GOLDEN_CASES if item["id"] == "success_direct_basic"
    )
    _install_seams(monkeypatch, success_case)
    graph = _seed_graph(pi_factory, source_message_text=None)
    success_ids = _create_run(pi_factory, graph, success_case)
    client = _make_client(pi_factory)
    try:
        retrieval = client.post(
            "/internal/agent-tools/vector_retrieval_tool",
            json={
                "runId": str(success_ids["run_id"]),
                "args": {
                    "learning_path_node_id": str(success_ids["node_id"]),
                    "query_text": success_case["prompt"],
                },
            },
            headers=_auth_headers(success_ids["run_id"]),
        )
        citations = _studio_citations(retrieval.json()["result"])
        created = client.post(
            "/internal/agent-tools/create_resource_studio_version",
            json={
                "runId": str(success_ids["run_id"]),
                "args": {
                    "learning_session_id": str(success_ids["session_id"]),
                    "learning_path_node_id": str(success_ids["node_id"]),
                    "title": success_case["expected_title"],
                    "content": success_case["expected_content"],
                    "citations": citations,
                    "generation_input": {"agentRunId": str(success_ids["run_id"])},
                },
            },
            headers=_auth_headers(success_ids["run_id"]),
        )
        version_id = created.json()["result"]["versionId"]
        assert _report(
            client,
            success_ids["run_id"],
            _success_events(
                version_id=version_id,
                title=success_case["expected_title"],
            ),
        ).status_code == 200
        late_failure = _report(
            client,
            success_ids["run_id"],
            [
                _canonical_event(
                    "run_failed",
                    8,
                    status="failed",
                    payload={"code": "transient", "message": "late failure"},
                )
            ],
        )
        assert late_failure.status_code == 200
        assert late_failure.json() == {"accepted": 0, "skipped": 1}
    finally:
        client.close()

    with pi_factory() as db:
        run = db.get(AgentRun, success_ids["run_id"])
        assert run is not None and run.status == AgentRunStatus.GOVERNING
        events = list_events(db, success_ids["run_id"])
    assert [event.event_type for event in events] == [
        "turn_started",
        "agent_step_started",
        "agent_step_completed",
        "agent_step_started",
        "agent_step_completed",
        "artifact_created",
        "turn_completed",
    ]


def test_cancellation_race_produces_one_terminal_event(
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pi_factory = dbs
    _install_seams(
        monkeypatch,
        {
            "id": "manual",
            "prompt": "讲一下",
            "source_message_text": None,
            "citations": [],
            "llm_output": "",
            "expected_failure_code": None,
        },
    )
    ids = _seed_dispatched_run(pi_factory, monkeypatch)
    run_id = ids["run_id"]
    client = _make_client(pi_factory)
    try:
        # Student cancels first; the runtime's late run_cancelled must be dropped.
        cancelled = client.post(f"/api/v1/agent-runs/{run_id}/cancel")
        assert cancelled.status_code == 200
        late = _report(
            client,
            run_id,
            [
                _canonical_event("run_started", 1),
                _canonical_event(
                    "run_cancelled",
                    2,
                    status="cancelled",
                    payload={"reason": "cancelled_by_request"},
                ),
            ],
        )
        assert late.status_code == 200
        assert late.json() == {"accepted": 0, "skipped": 2}
    finally:
        client.close()

    with pi_factory() as db:
        run = db.get(AgentRun, run_id)
        task = db.get(AgentTask, ids["task_id"])
        async_task = db.get(AsyncTask, ids["async_task_id"])
        assert run is not None and task is not None and async_task is not None
        assert run.status == AgentRunStatus.CANCELLED
        assert task.status == AgentTaskStatus.CANCELLED
        assert async_task.status == TaskStatus.CANCELLED
        events = list_events(db, run_id)
    assert [event.event_type for event in events] == ["turn_started", "turn_stopped"]
    assert sum(event.event_type in TERMINAL_EVENT_TYPES for event in events) == 1


def test_runtime_initiated_cancel_converges_run_and_task(
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pi_factory = dbs
    _install_seams(
        monkeypatch,
        {
            "id": "manual",
            "prompt": "讲一下",
            "source_message_text": None,
            "citations": [],
            "llm_output": "",
            "expected_failure_code": None,
        },
    )
    ids = _seed_dispatched_run(pi_factory, monkeypatch)
    client = _make_client(pi_factory)
    try:
        response = _report(
            client,
            ids["run_id"],
            [
                _canonical_event("run_started", 1),
                _canonical_event(
                    "run_cancelled",
                    2,
                    status="cancelled",
                    payload={"reason": "cancelled_by_request"},
                ),
            ],
        )
        assert response.status_code == 200
    finally:
        client.close()

    with pi_factory() as db:
        run = db.get(AgentRun, ids["run_id"])
        task = db.get(AgentTask, ids["task_id"])
        async_task = db.get(AsyncTask, ids["async_task_id"])
        assert run is not None and task is not None and async_task is not None
        assert run.status == AgentRunStatus.CANCELLED
        assert task.status == AgentTaskStatus.CANCELLED
        assert async_task.status == TaskStatus.CANCELLED
        events = list_events(db, ids["run_id"])
    assert [event.event_type for event in events] == ["turn_started", "turn_stopped"]


def test_convergence_error_does_not_500_or_drop_reported_events(
    dbs: tuple[sessionmaker[Session], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pi_factory = dbs
    _install_seams(
        monkeypatch,
        {
            "id": "manual",
            "prompt": "讲一下",
            "source_message_text": None,
            "citations": [],
            "llm_output": "",
            "expected_failure_code": None,
        },
    )
    ids = _seed_dispatched_run(pi_factory, monkeypatch)

    from app.agent_runtime import pi_completion

    def explode(*args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("convergence exploded")

    monkeypatch.setattr(pi_completion, "converge_pi_terminal_events", explode)

    client = _make_client(pi_factory)
    try:
        response = _report(
            client,
            ids["run_id"],
            [
                _canonical_event("run_started", 1),
                _canonical_event(
                    "run_failed",
                    2,
                    status="failed",
                    payload={"code": "transient", "message": "convergence skipped"},
                ),
            ],
        )
        assert response.status_code == 200
        assert response.json() == {"accepted": 1, "skipped": 1}
    finally:
        client.close()

    with pi_factory() as db:
        events = list_events(db, ids["run_id"])
        run = db.get(AgentRun, ids["run_id"])
    assert [event.event_type for event in events] == ["turn_started", "turn_failed"]
    # The event is retained even though convergence failed; the watchdog can
    # still converge the run on a later retry.
    assert run is not None and run.status == AgentRunStatus.RUNNING
