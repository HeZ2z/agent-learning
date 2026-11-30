"""pi-backed governance LLM calls (critic / council / revision).

All runtime HTTP is served by ``httpx.MockTransport``; no sidecar or provider
is required. These tests cover issue #16: the three governance agents run
their single LLM step through the pi runtime while Python keeps snapshot
integrity, structured-field validation, retry policy, and state transitions.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent_runtime.llm_call import (
    LLMCompletionTransientError,
    call_json_completion,
)
from app.agent_runtime.workers import council as council_mod
from app.agent_runtime.workers import critic as critic_mod
from app.agent_runtime.workers import revision as revision_mod
from app.core.config import settings
from app.db.base import Base
from app.models.resource_studio import (
    GovernanceReview,
    GovernanceReviewTask,
    ResourceStudioVersion,
)
from app.models.runtime import (
    AgentRun,
    AgentRunIntent,
    AgentRunMutationScope,
    AgentRunStatus,
    AgentRunTriggerType,
    AgentTask,
    AgentTaskStatus,
)
from app.services import pi_completion_client
from app.services.governance import compute_content_hash, compute_snapshot_hash
from app.services.pi_completion_client import PiCompletionError


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler: object, **kw: object) -> str:
    return "JSON"


@pytest.fixture(autouse=True)
def _pi_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "llm_backend", "pi")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "agent_runtime_base_url", "http://runtime.test:8080/")
    monkeypatch.setattr(settings, "agent_runtime_token", "service-token")
    monkeypatch.setattr(settings, "agent_task_timeout_seconds", 90)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        yield session
    Base.metadata.drop_all(engine)


def _install_transport(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[httpx.Request], httpx.Response],
) -> list[httpx.Request]:
    captured: list[httpx.Request] = []

    def recording_handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return handler(request)

    monkeypatch.setattr(
        pi_completion_client,
        "_http_transport",
        httpx.MockTransport(recording_handler),
    )
    return captured


def _json_text_response(payload: dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        200,
        json={"text": json.dumps(payload, ensure_ascii=False), "finishReason": "stop"},
    )


def _request_body(request: httpx.Request) -> dict[str, Any]:
    body = json.loads(request.content)
    assert isinstance(body, dict)
    return body


_CONTENT = {
    "title": "二叉树遍历",
    "summary": "前序、中序、后序遍历的定义与区别。",
    "explanation": "遍历顺序由访问根节点的时机决定。",
    "key_points": ["前序", "中序", "后序"],
}
_CITATIONS = [
    {
        "citationId": "cit_1",
        "sourceRef": "knowledge_node/tree_binary_tree/preorder",
        "sourceType": "knowledge_node",
        "label": "二叉树遍历",
        "snippet": "遍历顺序",
        "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"},
    }
]


def _make_agent_run(db: Session) -> AgentRun:
    run = AgentRun(
        learning_session_id=uuid4(),
        learning_path_node_id=uuid4(),
        trigger_type=AgentRunTriggerType.CONVERSATION_TURN,
        trigger_ref_type="node_conversation_message",
        trigger_ref_id=uuid4(),
        run_intent=AgentRunIntent.PRODUCE_ARTIFACT,
        mutation_scope=AgentRunMutationScope.RESOURCE_STUDIO,
        mutation_ref_type="learning_path_node",
        mutation_ref_id=uuid4(),
        capability_set="learning_page_resource_artifact",
        status=AgentRunStatus.GOVERNING,
    )
    db.add(run)
    db.flush()
    return run


def _make_resource_version(db: Session, run: AgentRun) -> ResourceStudioVersion:
    snapshot = {
        "resourceType": "concept_explanation",
        "title": "测试版本",
        "content": _CONTENT,
        "citations": _CITATIONS,
        "agentTaskId": str(uuid4()),
        "agentRunId": str(run.id),
    }
    version = ResourceStudioVersion(
        agent_run_id=run.id,
        learning_session_id=run.learning_session_id,
        learning_path_node_id=run.learning_path_node_id,
        resource_type="concept_explanation",
        version=1,
        revision_number=0,
        generation_status="ready",
        governance_status="draft",
        title="测试版本",
        content=_CONTENT,
        citations=_CITATIONS,
        content_hash=compute_content_hash("concept_explanation", _CONTENT, _CITATIONS),
        generation_source="agent_runtime",
        generation_input={},
        review_input_snapshot=snapshot,
        review_input_snapshot_hash=compute_snapshot_hash(snapshot),
    )
    db.add(version)
    db.flush()
    return version


def _make_critic_task(
    db: Session,
    run: AgentRun,
    version: ResourceStudioVersion,
    perspective: str,
) -> AgentTask:
    task = AgentTask(
        agent_run_id=run.id,
        agent_type="critic_agent",
        task_name=f"critic_review_{perspective}",
        status=AgentTaskStatus.QUEUED,
        capability_set="learning_page_resource_artifact",
        idempotency_key=str(uuid4()),
        input={
            "perspective": perspective,
            "resourceVersionId": str(version.id),
            "contentHash": version.content_hash,
            "reviewId": str(uuid4()),
            "agentRunId": str(run.id),
        },
        output={},
    )
    db.add(task)
    db.flush()
    return task


class _FakeCeleryRequest:
    def __init__(self, retries: int, max_retries: int = 3) -> None:
        self.retries = retries
        self.max_retries = max_retries


# ── Backend parity ─────────────────────────────────────────────


def test_openai_path_keeps_governance_request_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock, patch

    monkeypatch.setattr(settings, "llm_backend", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "sk-test")
    monkeypatch.setattr(settings, "llm_model", "test-model")
    monkeypatch.setattr(settings, "llm_base_url", "https://llm.test/v1")

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content='{"councilDecision": "approve"}'))
        ]
    )
    with patch("openai.OpenAI", return_value=mock_client) as openai_class:
        result = call_json_completion(
            system_prompt="系统提示",
            user_payload='{"title": "测试"}',
            temperature=0.1,
            max_tokens=1024,
            timeout_seconds=42.0,
        )

    assert result == {"councilDecision": "approve"}
    openai_class.assert_called_once_with(
        api_key="sk-test",
        base_url="https://llm.test/v1",
        timeout=42.0,
    )
    request_kwargs = mock_client.chat.completions.create.call_args.kwargs
    assert request_kwargs["model"] == "test-model"
    assert request_kwargs["messages"] == [
        {"role": "system", "content": "系统提示"},
        {"role": "user", "content": '{"title": "测试"}'},
    ]
    assert request_kwargs["response_format"] == {"type": "json_object"}
    assert request_kwargs["temperature"] == 0.1
    assert request_kwargs["max_tokens"] == 1024


# ── Critic ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("perspective", "label", "review_payload"),
    [
        (
            "fact_consistency",
            "事实一致性",
            {
                "hardConstraintResult": "passed",
                "confidence": 0.93,
                "revisionDecision": "pass",
                "failureLevel": None,
                "needsCouncil": False,
                "findings": [{"description": "引用与知识点一致"}],
            },
        ),
        (
            "resource_usability",
            "资源可用性",
            {
                "hardConstraintResult": "passed",
                "confidence": 0.71,
                "revisionDecision": "owner_revision",
                "failureLevel": "minor",
                "needsCouncil": True,
                "findings": [{"description": "例题步骤可以更细"}],
            },
        ),
    ],
)
def test_critic_semantic_review_on_pi_parses_each_perspective(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    perspective: str,
    label: str,
    review_payload: dict[str, Any],
) -> None:
    captured = _install_transport(
        monkeypatch, lambda request: _json_text_response(review_payload)
    )
    run = _make_agent_run(db)
    version = _make_resource_version(db, run)
    task = _make_critic_task(db, run, version, perspective)

    result = critic_mod._execute_critic_review(db, run, task)

    critic_result = result["criticReviewResult"]
    assert critic_result["perspective"] == perspective
    assert critic_result["hardConstraintResult"] == "passed"
    assert critic_result["confidence"] == review_payload["confidence"]
    assert critic_result["revisionDecision"] == review_payload["revisionDecision"]
    assert critic_result["failureLevel"] == review_payload["failureLevel"]
    assert critic_result["needsCouncil"] is review_payload["needsCouncil"]
    assert critic_result["findings"] == review_payload["findings"]

    assert len(captured) == 1
    request = captured[0]
    assert request.url == "http://runtime.test:8080/v1/completions"
    assert request.headers["Authorization"] == "Bearer service-token"
    body = _request_body(request)
    assert body["responseFormat"] == "json"
    assert body["temperature"] == 0.1
    assert body["maxTokens"] == 2048
    assert body["messages"][0]["role"] == "system"
    assert label in body["messages"][0]["content"]
    assert body["messages"][1]["role"] == "user"
    user_payload = json.loads(body["messages"][1]["content"])
    assert user_payload["perspective"] == perspective
    assert user_payload["content"] == _CONTENT
    assert user_payload["citations"] == _CITATIONS


def test_critic_runtime_5xx_keeps_technical_retry_semantics(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"error": "provider failed"})

    _install_transport(monkeypatch, handler)
    run = _make_agent_run(db)
    version = _make_resource_version(db, run)
    task = _make_critic_task(db, run, version, "fact_consistency")

    with pytest.raises(LLMCompletionTransientError):
        critic_mod.run_critic_review(
            db, task.id, celery_request=_FakeCeleryRequest(retries=0)
        )

    # Retries remain: the task stays RUNNING so Celery can retry it.
    db.refresh(task)
    assert task.status == AgentTaskStatus.RUNNING
    db.refresh(run)
    assert run.status == AgentRunStatus.GOVERNING


@pytest.mark.parametrize(
    ("status_code", "text", "expected_error", "retryable"),
    [
        (400, None, PiCompletionError, False),
        (502, None, LLMCompletionTransientError, True),
        (200, "这不是 JSON", LLMCompletionTransientError, True),
    ],
)
def test_critic_runtime_error_taxonomy(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    text: str | None,
    expected_error: type[Exception],
    retryable: bool,
) -> None:
    if text is None:
        response = httpx.Response(status_code, json={"error": "runtime failed"})
    else:
        response = httpx.Response(200, json={"text": text, "finishReason": "stop"})
    _install_transport(monkeypatch, lambda request: response)

    version = SimpleNamespace(resource_type="concept_explanation", title="测试版本")
    with pytest.raises(expected_error) as exc_info:
        critic_mod._perform_semantic_review(
            "fact_consistency", version, _CONTENT, _CITATIONS
        )
    assert critic_mod._is_retryable_exception(exc_info.value) is retryable


# ── Council ────────────────────────────────────────────────────


@pytest.mark.parametrize("decision", ["approve", "owner_revision", "reject"])
def test_council_adjudication_on_pi_accepts_decision(
    monkeypatch: pytest.MonkeyPatch,
    decision: str,
) -> None:
    captured = _install_transport(
        monkeypatch,
        lambda request: _json_text_response(
            {"councilDecision": decision, "reason": "依据审阅结果"}
        ),
    )
    version = SimpleNamespace(resource_type="concept_explanation", title="测试版本")
    critic_results = [
        {
            "perspective": "fact_consistency",
            "hardConstraintResult": "passed",
            "confidence": 0.8,
            "revisionDecision": "pass",
            "failureLevel": None,
            "needsCouncil": True,
            "findings": [],
        },
        {
            "perspective": "resource_usability",
            "hardConstraintResult": "passed",
            "confidence": 0.7,
            "revisionDecision": "owner_revision",
            "failureLevel": "minor",
            "needsCouncil": True,
            "findings": [],
        },
    ]

    result = council_mod._llm_adjudication(None, version, critic_results)  # type: ignore[arg-type]

    assert result == decision
    assert len(captured) == 1
    body = _request_body(captured[0])
    assert body["responseFormat"] == "json"
    assert body["temperature"] == 0.1
    assert body["maxTokens"] == 1024
    assert body["messages"][0]["role"] == "system"
    user_payload = json.loads(body["messages"][1]["content"])
    assert user_payload["title"] == "测试版本"
    assert user_payload["criticResults"] == critic_results


def test_council_adjudication_rejects_invalid_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_transport(
        monkeypatch,
        lambda request: _json_text_response(
            {"councilDecision": "maybe", "reason": "非法值"}
        ),
    )
    version = SimpleNamespace(resource_type="concept_explanation", title="测试版本")

    with pytest.raises(ValueError, match="Invalid council decision"):
        council_mod._llm_adjudication(None, version, [])  # type: ignore[arg-type]


def test_council_runtime_5xx_keeps_technical_retry_semantics(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_transport(
        monkeypatch,
        lambda request: httpx.Response(503, json={"error": "runtime unavailable"}),
    )
    run = _make_agent_run(db)
    version = _make_resource_version(db, run)
    review = GovernanceReview(
        resource_version_id=version.id,
        agent_run_id=run.id,
        attempt=1,
        status="council_pending",
        revision_decision="needs_council",
        reviewed_content_hash=version.content_hash,
    )
    db.add(review)
    db.flush()

    for perspective in ("fact_consistency", "resource_usability"):
        critic_task = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name=f"critic_review_{perspective}",
            status=AgentTaskStatus.COMPLETED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": perspective,
                "resourceVersionId": str(version.id),
                "reviewId": str(review.id),
                "agentRunId": str(run.id),
            },
            output={
                "criticReviewResult": {
                    "perspective": perspective,
                    "hardConstraintResult": "passed",
                    "confidence": 0.8,
                    "revisionDecision": "owner_revision",
                    "failureLevel": "minor",
                    "needsCouncil": True,
                    "findings": [],
                }
            },
        )
        db.add(critic_task)
        db.flush()
        db.add(
            GovernanceReviewTask(
                review_id=review.id,
                task_id=critic_task.id,
                role="critic",
                perspective=perspective,
            )
        )
    db.flush()

    council_task = AgentTask(
        agent_run_id=run.id,
        agent_type="council_agent",
        task_name="council_summary",
        status=AgentTaskStatus.QUEUED,
        capability_set="learning_page_resource_artifact",
        idempotency_key=str(uuid4()),
        input={
            "reviewId": str(review.id),
            "resourceVersionId": str(version.id),
            "contentHash": version.content_hash,
            "attempt": 1,
        },
        output={},
    )
    db.add(council_task)
    db.flush()

    with pytest.raises(LLMCompletionTransientError):
        council_mod.run_council_adjudicate(
            db, council_task.id, celery_request=_FakeCeleryRequest(retries=0)
        )

    db.refresh(council_task)
    assert council_task.status == AgentTaskStatus.RUNNING
    db.refresh(review)
    assert review.status == "council_pending"


# ── Revision ───────────────────────────────────────────────────


def test_revision_on_pi_parses_json_and_strips_internal_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    revised_payload = {
        "title": "二叉树遍历（修订版）",
        "content": {
            **_CONTENT,
            "title": "二叉树遍历（修订版）",
            "_revisionNote": "内部修订说明",
            "reviewFindings": {"keep": False},
        },
    }
    captured = _install_transport(
        monkeypatch, lambda request: _json_text_response(revised_payload)
    )

    revised = revision_mod._revise_with_llm(
        original_title="二叉树遍历",
        original_content=_CONTENT,
        original_citations=_CITATIONS,
        findings={
            "critics": {
                "resource_usability": {
                    "findings": [{"description": "补充边界条件"}]
                }
            }
        },
        resource_type="concept_explanation",
    )

    assert revised["title"] == "二叉树遍历（修订版）"
    assert revised["content"]["summary"] == _CONTENT["summary"]
    assert "_revisionNote" not in revised["content"]
    assert "reviewFindings" not in revised["content"]

    assert len(captured) == 1
    body = _request_body(captured[0])
    assert body["responseFormat"] == "json"
    assert body["temperature"] == 0.2
    assert body["maxTokens"] == 4096
    assert body["messages"][0]["role"] == "system"
    user_payload = json.loads(body["messages"][1]["content"])
    assert user_payload["originalTitle"] == "二叉树遍历"
    assert user_payload["originalContent"] == _CONTENT
    assert "补充边界条件" in user_payload["revisionGuidance"]


def test_revision_on_pi_invalid_json_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_transport(
        monkeypatch,
        lambda request: httpx.Response(
            200, json={"text": "not-json", "finishReason": "stop"}
        ),
    )

    with pytest.raises(LLMCompletionTransientError):
        revision_mod._revise_with_llm(
            original_title="二叉树遍历",
            original_content=_CONTENT,
            original_citations=_CITATIONS,
            findings={},
            resource_type="concept_explanation",
        )
