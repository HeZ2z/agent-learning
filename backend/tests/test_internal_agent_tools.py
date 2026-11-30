"""Tests for the internal Agent tool bridge and run-scoped credentials.

The endpoints are exercised through a real TestClient with an in-memory
SQLite database; no network access is required.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Iterator
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent_runtime import capabilities, tool_pool
from app.agent_runtime.capabilities import (
    LEARNING_PAGE_RESOURCE_ARTIFACT,
    CapabilitySet,
    write_scope_for_tool,
)
from app.agent_runtime.orchestration import list_events
from app.agent_runtime.run_tokens import (
    RunTokenNotConfiguredError,
    issue_run_token,
    verify_run_token,
)
from app.api.routes import agent_runtime as agent_runtime_routes
from app.core.config import Settings, settings
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app
from app.models.resource_studio import ResourceStudioVersion
from app.models.runtime import (
    AgentRun,
    AgentRunIntent,
    AgentRunMutationScope,
    AgentRunStatus,
    AgentRunTriggerType,
    LearningPath,
    LearningPathNode,
    LearningSession,
    LearningSessionState,
    LearningSourceSegment,
    StudentProfile,
)


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture()
def db_factory() -> Iterator[sessionmaker[Session]]:
    import app.models  # noqa: F401 - register every table on Base.metadata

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
def run_token_secret(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(settings, "agent_run_token_secret", "test-run-token-secret")
    return "test-run-token-secret"


@pytest.fixture()
def application(
    db_factory: sessionmaker[Session],
    run_token_secret: str,
    monkeypatch: pytest.MonkeyPatch,
) -> FastAPI:
    monkeypatch.setattr(agent_runtime_routes, "session_factory", db_factory)
    monkeypatch.setattr(agent_runtime_routes, "_SSE_POLL_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(agent_runtime_routes, "_SSE_MAX_POLL_SECONDS", 1.0)

    app = create_app()

    @asynccontextmanager
    async def _noop_lifespan(_app: FastAPI):
        yield

    app.router.lifespan_context = _noop_lifespan

    def _override_db() -> Iterator[Session]:
        with db_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    return app


@pytest.fixture()
def client(application: FastAPI) -> Iterator[TestClient]:
    with TestClient(application) as test_client:
        yield test_client
    application.dependency_overrides.clear()


@pytest.fixture()
def seed(db_factory: sessionmaker[Session]) -> dict[str, UUID]:
    """Create a learning session, profile, path, node and Agent run."""
    with db_factory() as db:
        course_session = LearningSession(
            student_id="student-1",
            state=LearningSessionState.IDLE,
        )
        db.add(course_session)
        db.flush()

        profile = StudentProfile(
            student_id="student-1",
            learning_session_id=course_session.id,
            version=1,
            summary="二叉树遍历薄弱",
            analysis_provider="rule_based",
        )
        db.add(profile)
        db.flush()

        path = LearningPath(
            learning_session_id=course_session.id,
            profile_id=profile.id,
            version=1,
        )
        db.add(path)
        db.flush()

        node = LearningPathNode(
            learning_path_id=path.id,
            position=0,
            node_type="practice",
            module="tree_binary_tree",
            title="二叉树前序遍历",
            status="available",
            completion_mode="mainline",
            track="mainline",
            knowledge_node_refs=["ds.tree.binary_tree"],
        )
        db.add(node)
        db.flush()

        db.add(
            LearningSourceSegment(
                source_type="course_fact",
                source_kind="knowledge_segment",
                source_id="source-1",
                segment_id="segment-1",
                title="二叉树遍历",
                label="二叉树遍历 · 前序",
                module="tree_binary_tree",
                knowledge_node_refs=["ds.tree.binary_tree"],
                text="前序遍历先访问根节点，再遍历左子树和右子树。",
                char_count=24,
                content_hash="hash-segment-1",
            )
        )

        course_session.current_profile_id = profile.id
        course_session.current_learning_path_id = path.id

        run = AgentRun(
            learning_session_id=course_session.id,
            learning_path_node_id=node.id,
            trigger_type=AgentRunTriggerType.SYSTEM_ACTION,
            trigger_ref_type="test",
            trigger_ref_id=uuid4(),
            run_intent=AgentRunIntent.PRODUCE_ARTIFACT,
            mutation_scope=AgentRunMutationScope.RESOURCE_STUDIO,
            capability_set=LEARNING_PAGE_RESOURCE_ARTIFACT,
            status=AgentRunStatus.RUNNING,
            started_at=datetime.now(timezone.utc),
        )
        db.add(run)
        db.commit()

        return {
            "session_id": course_session.id,
            "profile_id": profile.id,
            "path_id": path.id,
            "node_id": node.id,
            "run_id": run.id,
        }


# ── Helpers ───────────────────────────────────────────────────────


def _auth_headers(run_id: UUID, token: str | None = None) -> dict[str, str]:
    return {
        "X-Agent-Run-Id": str(run_id),
        "X-Agent-Run-Token": token if token is not None else issue_run_token(run_id),
    }


def _tool_url(tool_name: str) -> str:
    return f"/internal/agent-tools/{tool_name}"


def _events_url(run_id: UUID) -> str:
    return f"/internal/agent-runs/{run_id}/events"


def _call_tool(
    client: TestClient,
    run_id: UUID,
    tool_name: str,
    args: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
) -> Any:
    return client.post(
        _tool_url(tool_name),
        json={"runId": str(run_id), "args": args or {}},
        headers=headers if headers is not None else _auth_headers(run_id),
    )


def _report_events(
    client: TestClient,
    run_id: UUID,
    events: list[dict[str, Any]],
    *,
    headers: dict[str, str] | None = None,
) -> Any:
    return client.post(
        _events_url(run_id),
        json={"events": events},
        headers=headers if headers is not None else _auth_headers(run_id),
    )


def _canonical_event(event_type: str, seq: int, **overrides: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "eventType": event_type,
        "seq": seq,
        "visibility": "student",
        "status": "running",
        "message": f"{event_type} message",
        "payload": {},
        "createdAt": "2026-10-19T12:00:00+00:00",
    }
    event.update(overrides)
    return event


def _sse_payloads(text: str) -> list[dict[str, Any]]:
    return [
        json.loads(line[len("data: "):])
        for line in text.splitlines()
        if line.startswith("data: ")
    ]


# ── Run-scoped credentials ────────────────────────────────────────


def test_issue_run_token_is_hmac_sha256(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "agent_run_token_secret", "s3cret")
    run_id = uuid4()
    expected = hmac.new(
        b"s3cret",
        str(run_id).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    assert issue_run_token(run_id) == expected
    assert issue_run_token(str(run_id)) == expected
    assert verify_run_token(run_id, expected) is True
    assert verify_run_token(run_id, "0" * 64) is False
    assert verify_run_token(uuid4(), expected) is False
    assert verify_run_token(run_id, None) is False


def test_run_tokens_require_a_configured_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "agent_run_token_secret", "")

    with pytest.raises(RunTokenNotConfiguredError):
        issue_run_token(uuid4())
    with pytest.raises(RunTokenNotConfiguredError):
        verify_run_token(uuid4(), "deadbeef")


def test_settings_run_token_secret_defaults_to_empty() -> None:
    assert Settings(_env_file=None).agent_run_token_secret == ""
    assert (
        Settings(_env_file=None, agent_run_token_secret="deployment-secret").agent_run_token_secret
        == "deployment-secret"
    )


def test_write_tool_scope_mapping() -> None:
    assert write_scope_for_tool("create_resource_studio_version") == "resource_studio"
    assert write_scope_for_tool("read_learning_path_node") is None


# ── Tool bridge: happy paths ──────────────────────────────────────


def test_all_six_tools_succeed_over_http(
    client: TestClient,
    db_factory: sessionmaker[Session],
    seed: dict[str, UUID],
) -> None:
    run_id = seed["run_id"]
    session_id = seed["session_id"]
    node_id = seed["node_id"]
    profile_id = seed["profile_id"]

    calls: list[tuple[str, dict[str, Any]]] = [
        (
            "vector_retrieval_tool",
            {
                "learning_path_node_id": str(node_id),
                "query_text": "",
                "top_k": 3,
                "allow_one_hop": False,
            },
        ),
        ("read_learning_session", {"learning_session_id": str(session_id)}),
        ("read_student_profile", {"profile_id": str(profile_id)}),
        ("read_learning_path_node", {"node_id": str(node_id)}),
        (
            "read_resource_studio_context",
            {
                "learning_session_id": str(session_id),
                "learning_path_node_id": str(node_id),
            },
        ),
        (
            "create_resource_studio_version",
            {
                "learning_session_id": str(session_id),
                "learning_path_node_id": str(node_id),
                "title": "补充讲解卡",
                "content": {
                    "title": "补充讲解卡",
                    "summary": "前序遍历顺序",
                    "explanation": "根-左-右",
                    "key_points": ["根-左-右"],
                },
                "citations": [
                    {
                        "citationId": "citation-1",
                        "sourceType": "segment",
                        "sourceRef": "segment-1",
                        "label": "课程知识源",
                        "snippet": "前序遍历先访问根节点",
                        "locator": {
                            "kind": "segment",
                            "sourceId": "ds.tree.binary_tree",
                            "segmentId": "segment-1",
                        },
                    }
                ],
                "generation_input": {"agentRunId": str(run_id)},
            },
        ),
    ]

    results: dict[str, Any] = {}
    for tool_name, args in calls:
        response = _call_tool(client, run_id, tool_name, args)
        assert response.status_code == 200, (tool_name, response.text)
        body = response.json()
        assert body["ok"] is True, (tool_name, body)
        results[tool_name] = body["result"]

    assert len(results["vector_retrieval_tool"]) == 1
    assert results["vector_retrieval_tool"][0]["source_ref"] == "segment-1"
    assert results["read_learning_session"]["sessionId"] == str(session_id)
    assert results["read_student_profile"]["id"] == str(profile_id)
    assert results["read_student_profile"]["summary"] == "二叉树遍历薄弱"
    assert results["read_learning_path_node"]["id"] == str(node_id)
    assert results["read_learning_path_node"]["title"] == "二叉树前序遍历"
    assert results["read_resource_studio_context"]["nodeId"] == str(node_id)
    assert results["read_resource_studio_context"]["items"]
    assert results["create_resource_studio_version"]["type"] == "concept_explanation"
    assert results["create_resource_studio_version"]["title"] == "补充讲解卡"

    # The write tool commits through the existing domain service.
    with db_factory() as db:
        assert db.scalar(select(func.count(ResourceStudioVersion.id))) == 1


def test_tool_dispatch_goes_through_tool_pool_execute(
    client: TestClient,
    seed: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    real_execute = tool_pool.execute

    def spy(capability_set_name: str | None, tool_name: str, /, **kwargs: Any) -> Any:
        captured["capability_set"] = capability_set_name
        captured["tool_name"] = tool_name
        captured["kwargs"] = kwargs
        return {"dispatched": True}

    monkeypatch.setattr(tool_pool, "execute", spy)
    try:
        response = _call_tool(
            client,
            seed["run_id"],
            "read_learning_path_node",
            {"node_id": str(seed["node_id"])},
        )
    finally:
        monkeypatch.setattr(tool_pool, "execute", real_execute)

    assert response.status_code == 200
    assert response.json() == {"ok": True, "result": {"dispatched": True}}
    assert captured["capability_set"] == LEARNING_PAGE_RESOURCE_ARTIFACT
    assert captured["tool_name"] == "read_learning_path_node"
    assert captured["kwargs"]["node_id"] == seed["node_id"]
    assert isinstance(captured["kwargs"]["node_id"], UUID)


def test_tool_business_failure_is_a_200_envelope(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    response = _call_tool(
        client,
        seed["run_id"],
        "read_resource_studio_context",
        {
            "learning_session_id": str(uuid4()),
            "learning_path_node_id": str(seed["node_id"]),
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "TOOL_RESOURCE_NOT_FOUND"
    assert body["error"]["message"]


def test_vector_retrieval_business_failure_is_a_200_envelope(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    response = _call_tool(
        client,
        seed["run_id"],
        "vector_retrieval_tool",
        {"learning_path_node_id": str(uuid4())},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VECTOR_RETRIEVAL_FAILED"


# ── Tool bridge: authentication / authorization ───────────────────


def test_missing_run_token_returns_401(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    response = _call_tool(
        client,
        seed["run_id"],
        "read_learning_path_node",
        {"node_id": str(seed["node_id"])},
        headers={"X-Agent-Run-Id": str(seed["run_id"])},
    )

    assert response.status_code == 401


def test_wrong_run_token_returns_401(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    response = _call_tool(
        client,
        seed["run_id"],
        "read_learning_path_node",
        {"node_id": str(seed["node_id"])},
        headers=_auth_headers(seed["run_id"], token="not-the-token"),
    )

    assert response.status_code == 401


def test_token_from_another_run_returns_401(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    other_run_id = uuid4()
    response = _call_tool(
        client,
        seed["run_id"],
        "read_learning_path_node",
        {"node_id": str(seed["node_id"])},
        headers={
            "X-Agent-Run-Id": str(seed["run_id"]),
            "X-Agent-Run-Token": issue_run_token(other_run_id),
        },
    )

    assert response.status_code == 401


def test_missing_or_invalid_run_header_returns_401(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    missing = client.post(
        _tool_url("read_learning_path_node"),
        json={"runId": str(seed["run_id"]), "args": {"node_id": str(seed["node_id"])}},
        headers={"X-Agent-Run-Token": issue_run_token(seed["run_id"])},
    )
    invalid = client.post(
        _tool_url("read_learning_path_node"),
        json={"runId": str(seed["run_id"]), "args": {"node_id": str(seed["node_id"])}},
        headers={
            "X-Agent-Run-Id": "not-a-uuid",
            "X-Agent-Run-Token": issue_run_token(seed["run_id"]),
        },
    )

    assert missing.status_code == 401
    assert invalid.status_code == 401


def test_unconfigured_secret_returns_503(
    client: TestClient,
    seed: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_run_token_secret", "")
    response = _call_tool(
        client,
        seed["run_id"],
        "read_learning_path_node",
        {"node_id": str(seed["node_id"])},
        headers={
            "X-Agent-Run-Id": str(seed["run_id"]),
            "X-Agent-Run-Token": "a" * 64,
        },
    )

    assert response.status_code == 503
    assert response.json()["error"] == "AGENT_RUN_TOKEN_NOT_CONFIGURED"


def test_unknown_run_returns_404(client: TestClient) -> None:
    missing_run_id = uuid4()
    response = _call_tool(
        client,
        missing_run_id,
        "read_learning_path_node",
        {"node_id": str(uuid4())},
    )

    assert response.status_code == 404


def test_body_run_id_mismatch_returns_400(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    response = client.post(
        _tool_url("read_learning_path_node"),
        json={"runId": str(uuid4()), "args": {"node_id": str(seed["node_id"])}},
        headers=_auth_headers(seed["run_id"]),
    )

    assert response.status_code == 400
    assert response.json()["error"] == "AGENT_RUN_ID_MISMATCH"


def test_invalid_tool_request_body_returns_400(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    no_run_id = client.post(
        _tool_url("read_learning_path_node"),
        json={"args": {"node_id": str(seed["node_id"])}},
        headers=_auth_headers(seed["run_id"]),
    )
    non_object_args = client.post(
        _tool_url("read_learning_path_node"),
        json={"runId": str(seed["run_id"]), "args": ["node"]},
        headers=_auth_headers(seed["run_id"]),
    )

    assert no_run_id.status_code == 400
    assert non_object_args.status_code == 400


def test_unknown_tool_returns_404(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    response = _call_tool(client, seed["run_id"], "delete_everything", {})

    assert response.status_code == 404


def test_tool_outside_allowed_tools_returns_403(
    client: TestClient,
    seed: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = capabilities.CAPABILITY_SETS[LEARNING_PAGE_RESOURCE_ARTIFACT]
    restricted = CapabilitySet(
        name=original.name,
        allowed_task_agents=original.allowed_task_agents,
        allowed_tools=frozenset({"read_learning_session"}),
        denied_writes=original.denied_writes,
    )
    monkeypatch.setitem(capabilities.CAPABILITY_SETS, LEARNING_PAGE_RESOURCE_ARTIFACT, restricted)

    response = _call_tool(
        client,
        seed["run_id"],
        "read_learning_path_node",
        {"node_id": str(seed["node_id"])},
    )

    assert response.status_code == 403


def test_denied_write_returns_403_and_writes_nothing(
    client: TestClient,
    db_factory: sessionmaker[Session],
    seed: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = capabilities.CAPABILITY_SETS[LEARNING_PAGE_RESOURCE_ARTIFACT]
    denied = replace(
        original,
        denied_writes=original.denied_writes | {"resource_studio"},
    )
    monkeypatch.setitem(capabilities.CAPABILITY_SETS, LEARNING_PAGE_RESOURCE_ARTIFACT, denied)

    response = _call_tool(
        client,
        seed["run_id"],
        "create_resource_studio_version",
        {
            "learning_session_id": str(seed["session_id"]),
            "learning_path_node_id": str(seed["node_id"]),
            "title": "补充讲解卡",
            "content": {
                "title": "补充讲解卡",
                "summary": "s",
                "explanation": "e",
                "key_points": ["k"],
            },
            "citations": [
                {
                    "citationId": "c1",
                    "sourceType": "segment",
                    "sourceRef": "segment-1",
                    "label": "l",
                    "snippet": "s",
                    "locator": {
                        "kind": "segment",
                        "sourceId": "k1",
                        "segmentId": "segment-1",
                    },
                }
            ],
        },
    )

    assert response.status_code == 403
    with db_factory() as db:
        assert db.scalar(select(func.count(ResourceStudioVersion.id))) == 0


def test_invalid_tool_arguments_return_400(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    missing = _call_tool(
        client,
        seed["run_id"],
        "read_learning_path_node",
        {},
    )
    unknown = _call_tool(
        client,
        seed["run_id"],
        "read_learning_path_node",
        {"node_id": str(seed["node_id"]), "unexpected": True},
    )
    invalid_uuid = _call_tool(
        client,
        seed["run_id"],
        "read_learning_path_node",
        {"node_id": "not-a-uuid"},
    )

    assert missing.status_code == 400
    assert unknown.status_code == 400
    assert invalid_uuid.status_code == 400


# ── Event reporting ──────────────────────────────────────────────


def test_event_reporting_maps_canonical_names(
    client: TestClient,
    db_factory: sessionmaker[Session],
    seed: dict[str, UUID],
) -> None:
    run_id = seed["run_id"]
    events = [
        _canonical_event("run_started", 1),
        _canonical_event("agent_step_started", 2),
        _canonical_event("agent_step_completed", 3, visibility="student"),
        _canonical_event(
            "artifact_created",
            4,
            payload={"resourceStudioVersionId": "version-1"},
        ),
        _canonical_event("run_completed", 5, status="completed"),
        _canonical_event("run_failed", 6, status="failed"),
        _canonical_event("run_cancelled", 7, status="cancelled"),
    ]

    response = _report_events(client, run_id, events)

    assert response.status_code == 200
    # Only the first terminal event is accepted; later terminals are dropped
    # so a run cannot have two contradictory outcomes in the event log.
    assert response.json() == {"accepted": 5, "skipped": 2}
    with db_factory() as db:
        rows = list_events(db, run_id)

    assert [row.event_type for row in rows] == [
        "turn_started",
        "agent_step_started",
        "agent_step_completed",
        "artifact_created",
        "turn_completed",
    ]
    assert rows[0].visibility == "student"
    assert rows[2].visibility == "internal"
    assert rows[3].payload == {
        "resourceStudioVersionId": "version-1",
        "runtimeSeq": 4,
    }
    assert [row.payload["runtimeSeq"] for row in rows] == [1, 2, 3, 4, 5]
    assert rows[4].status == "completed"


@pytest.mark.parametrize(
    ("canonical_type", "projected_type", "terminal_status"),
    [
        ("run_completed", "turn_completed", "completed"),
        ("run_failed", "turn_failed", "failed"),
        ("run_cancelled", "turn_stopped", "cancelled"),
    ],
)
def test_terminal_canonical_event_maps_to_one_projected_event(
    client: TestClient,
    db_factory: sessionmaker[Session],
    seed: dict[str, UUID],
    canonical_type: str,
    projected_type: str,
    terminal_status: str,
) -> None:
    run_id = seed["run_id"]

    response = _report_events(
        client,
        run_id,
        [
            _canonical_event("run_started", 1),
            _canonical_event(canonical_type, 2, status=terminal_status),
        ],
    )

    assert response.status_code == 200
    assert response.json() == {"accepted": 2, "skipped": 0}
    with db_factory() as db:
        rows = list_events(db, run_id)
    assert [row.event_type for row in rows] == ["turn_started", projected_type]
    assert rows[-1].status == terminal_status


def test_event_reporting_is_idempotent(
    client: TestClient,
    db_factory: sessionmaker[Session],
    seed: dict[str, UUID],
) -> None:
    run_id = seed["run_id"]
    events = [
        _canonical_event("run_started", 1),
        _canonical_event("artifact_created", 2),
    ]

    first = _report_events(client, run_id, events)
    second = _report_events(client, run_id, events)
    third = _report_events(
        client,
        run_id,
        [
            _canonical_event("artifact_created", 2),
            _canonical_event("run_completed", 3, status="completed"),
        ],
    )

    assert first.json() == {"accepted": 2, "skipped": 0}
    assert second.json() == {"accepted": 0, "skipped": 2}
    assert third.json() == {"accepted": 1, "skipped": 1}

    with db_factory() as db:
        rows = list_events(db, run_id)
    assert [row.event_type for row in rows] == [
        "turn_started",
        "artifact_created",
        "turn_completed",
    ]
    assert [row.seq for row in rows] == [1, 2, 3]


def test_event_batch_dedupes_repeated_runtime_seq(
    client: TestClient,
    db_factory: sessionmaker[Session],
    seed: dict[str, UUID],
) -> None:
    run_id = seed["run_id"]
    response = _report_events(
        client,
        run_id,
        [
            _canonical_event("run_started", 1),
            _canonical_event("agent_step_started", 1),
        ],
    )

    assert response.json() == {"accepted": 1, "skipped": 1}
    with db_factory() as db:
        rows = list_events(db, run_id)
    assert [row.event_type for row in rows] == ["turn_started"]


def test_unknown_event_type_returns_400_without_writes(
    client: TestClient,
    db_factory: sessionmaker[Session],
    seed: dict[str, UUID],
) -> None:
    run_id = seed["run_id"]
    response = _report_events(
        client,
        run_id,
        [
            _canonical_event("run_started", 1),
            _canonical_event("tool_execution_start", 2),
        ],
    )

    assert response.status_code == 400
    assert response.json()["error"] == "UNKNOWN_AGENT_EVENT_TYPE"
    with db_factory() as db:
        assert list_events(db, run_id) == []


def test_invalid_event_batch_returns_400(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    run_id = seed["run_id"]
    missing_seq = _report_events(
        client,
        run_id,
        [{"eventType": "run_started"}],
    )
    events_not_list = client.post(
        _events_url(run_id),
        json={"events": "run_started"},
        headers=_auth_headers(run_id),
    )

    assert missing_seq.status_code == 400
    assert events_not_list.status_code == 400


def test_event_reporting_requires_matching_run_header(
    client: TestClient,
    seed: dict[str, UUID],
) -> None:
    other_run_id = uuid4()
    response = _report_events(
        client,
        seed["run_id"],
        [_canonical_event("run_started", 1)],
        headers=_auth_headers(other_run_id),
    )

    assert response.status_code == 400
    assert response.json()["error"] == "AGENT_RUN_ID_MISMATCH"


def test_event_reporting_authentication_and_run_lookup(
    client: TestClient,
    seed: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wrong_token = _report_events(
        client,
        seed["run_id"],
        [_canonical_event("run_started", 1)],
        headers=_auth_headers(seed["run_id"], token="bad"),
    )
    missing_run = uuid4()
    unknown_run = _report_events(
        client,
        missing_run,
        [_canonical_event("run_started", 1)],
    )

    monkeypatch.setattr(settings, "agent_run_token_secret", "")
    unconfigured = _report_events(
        client,
        seed["run_id"],
        [_canonical_event("run_started", 1)],
        headers={
            "X-Agent-Run-Id": str(seed["run_id"]),
            "X-Agent-Run-Token": "a" * 64,
        },
    )

    assert wrong_token.status_code == 401
    assert unknown_run.status_code == 404
    assert unconfigured.status_code == 503


def test_sse_replays_reported_events(
    client: TestClient,
    db_factory: sessionmaker[Session],
    seed: dict[str, UUID],
) -> None:
    run_id = seed["run_id"]
    reported = _report_events(
        client,
        run_id,
        [
            _canonical_event("run_started", 1, message="开始"),
            _canonical_event("artifact_created", 2, message="产物"),
            _canonical_event("run_completed", 3, status="completed", message="完成"),
        ],
    )
    assert reported.json() == {"accepted": 3, "skipped": 0}

    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None
        run.status = AgentRunStatus.COMPLETED
        run.completed_at = datetime.now(timezone.utc)
        db.commit()

    response = client.get(f"/api/v1/agent-runs/{run_id}/events")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: turn_started" in response.text
    assert "event: artifact_created" in response.text
    assert "event: turn_completed" in response.text
    payloads = _sse_payloads(response.text)
    assert [payload["eventType"] for payload in payloads] == [
        "turn_started",
        "artifact_created",
        "turn_completed",
    ]
    assert [payload["message"] for payload in payloads] == ["开始", "产物", "完成"]


# ── OpenAPI isolation ────────────────────────────────────────────


def test_internal_endpoints_are_absent_from_public_openapi(application: FastAPI) -> None:
    schema = application.openapi()
    paths = schema["paths"]

    assert not any("/internal" in path for path in paths)
    assert any(path.startswith("/api/v1/agent-runs") for path in paths)
