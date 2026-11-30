"""pi-backed material study and profile analysis contract tests.

All runtime HTTP is served by ``httpx.MockTransport``; no sidecar or provider
is required. These tests cover the two migrated LLM call sites from issue #15
and their existing rule-based fallback semantics.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import material_session as material_session_route
from app.api.routes.learning_sessions import get_profile_analysis_service
from app.core.config import settings
from app.db.base import Base
from app.models.runtime import LearningSession
from app.services import pi_completion_client
from app.services.llm_client_factory import build_llm_client
from app.services.llm_profile_analysis import LLMProfileAnalysisService
from app.services.material_library import MaterialLibraryService
from app.services.material_session import MaterialSessionService
from app.services.material_study_agent import MaterialStudyAgentService
from app.services.pi_completion_client import PiCompletionClient
from app.services.profile_analysis import (
    RuleBasedProfileAnalysisService,
    ProfilingEvidence,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler: object, **kw: object) -> str:
    return "JSON"


@pytest.fixture(autouse=True)
def _pi_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "llm_backend", "pi")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "agent_runtime_base_url", "http://runtime.test:8080/")
    monkeypatch.setattr(settings, "agent_runtime_token", "service-token")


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


def _mock_transport(
    handler: Callable[[httpx.Request], httpx.Response],
) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def _pi_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> PiCompletionClient:
    client = build_llm_client(transport=_mock_transport(handler))
    assert isinstance(client, PiCompletionClient)
    return client


def _text_response(text: str) -> httpx.Response:
    return httpx.Response(200, json={"text": text, "finishReason": "stop"})


def _material_text() -> str:
    paragraph = (
        "数据结构基础知识点。数组和链表的基本操作。栈和队列的应用场景。"
        "树和图的遍历。排序算法的时间复杂度分析。递归和迭代的比较分析。"
        "空间换时间的基本思路。"
    )
    return "\n\n".join(f"第{i + 1}节: {paragraph * 4}。" for i in range(6))


def _seed_material(db: Session) -> LearningSession:
    session = LearningSession(student_id=f"pi_material_{uuid4().hex}")
    db.add(session)
    db.commit()
    db.refresh(session)

    material = MaterialLibraryService().create_material(
        db, session.student_id, "PI 资料", _material_text()
    )
    MaterialSessionService().activate(db, session.id, material.id)
    db.refresh(session)
    return session


# ── Profile analysis ────────────────────────────────────────────


def _profile_evidence() -> ProfilingEvidence:
    return ProfilingEvidence(
        goal={"exam": "408", "targetStage": "data_structure_review"},
        self_assessment={
            "weakModules": ["tree_binary_tree"],
            "comfortableModules": [],
            "stuckPointTypes": ["code_implementation"],
        },
        preferences={
            "preferredResourceTypes": ["knowledge_card", "code_lab"],
            "pace": "normal",
            "explanationStyle": "step_by_step",
        },
        constraints={"dailyMinutes": 45},
        notes="",
    )


def _profile_payload() -> dict[str, object]:
    draft = RuleBasedProfileAnalysisService().create_initial_profile(
        student_id="pi-profile-student",
        learning_session_id=UUID("00000000-0000-0000-0000-000000000001"),
        evidence=_profile_evidence(),
        evidence_ref="profiling_submission:pi",
    ).draft
    return {
        "summary": "这是 pi runtime 生成的画像摘要。",
        "goals": draft.goals,
        "resource_preferences": draft.resource_preferences,
        "weak_modules": list(draft.weak_modules),
        "stuck_point_types": list(draft.stuck_point_types),
        "knowledge_point_mastery": list(draft.knowledge_point_mastery),
        "error_mode_stats": draft.error_mode_stats,
        "style_hint_stats": draft.style_hint_stats,
        "code_ability": draft.code_ability,
        "path_planning_hints": draft.path_planning_hints,
        "evidence_refs": list(draft.evidence_refs),
    }


def test_profile_route_builds_pi_client_without_backend_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = get_profile_analysis_service()
    assert isinstance(service, LLMProfileAnalysisService)
    assert isinstance(service._client, PiCompletionClient)  # type: ignore[attr-defined]


def test_profile_analysis_complete_json_returns_llm_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return _text_response(json.dumps(_profile_payload(), ensure_ascii=False))

    monkeypatch.setattr(
        pi_completion_client, "_http_transport", _mock_transport(handler)
    )

    service = get_profile_analysis_service()
    result = service.create_initial_profile(
        student_id="pi-profile-student",
        learning_session_id=UUID("00000000-0000-0000-0000-000000000001"),
        evidence=_profile_evidence(),
        evidence_ref="profiling_submission:pi",
    )

    assert result.analysis_provider == "llm"
    assert result.draft.summary == "这是 pi runtime 生成的画像摘要。"
    assert len(captured) == 1
    body = json.loads(captured[0].content)
    assert body["responseFormat"] == "json"
    assert captured[0].url == "http://runtime.test:8080/v1/completions"


def test_profile_analysis_runtime_error_falls_back_to_rule_based() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"error": "provider failed"})

    service = LLMProfileAnalysisService(
        fallback_service=RuleBasedProfileAnalysisService(),
        strict=False,
        llm_client=_pi_client(handler),
    )
    result = service.create_initial_profile(
        student_id="pi-profile-student",
        learning_session_id=UUID("00000000-0000-0000-0000-000000000001"),
        evidence=_profile_evidence(),
        evidence_ref="profiling_submission:pi",
    )

    assert result.analysis_provider == "llm_fallback_rule_based"
    assert "学生自述薄弱模块" in result.draft.summary


# ── Material study: complete_text paths ─────────────────────────


def test_material_route_builds_pi_client_without_backend_api_key() -> None:
    client = material_session_route._get_llm_client()
    assert isinstance(client, PiCompletionClient)


def test_material_summary_uses_pi_complete_text(db: Session) -> None:
    session = _seed_material(db)
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return _text_response("pi 摘要")

    result = MaterialStudyAgentService().generate_summary(
        db, session.id, llm_client=_pi_client(handler)
    )

    assert result["summaryProvider"] == "llm"
    assert result["summary"] == "pi 摘要"
    assert len(captured) == 1
    assert json.loads(captured[0].content)["responseFormat"] == "text"


def test_material_qa_uses_pi_complete_text(db: Session) -> None:
    session = _seed_material(db)
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return _text_response("pi 回答")

    result = MaterialStudyAgentService().answer_question(
        db,
        session.id,
        "数组和链表有什么区别？",
        llm_client=_pi_client(handler),
    )

    assert result["answerProvider"] == "llm"
    assert result["answer"] == "pi 回答"
    assert result["sourceRefs"]
    assert len(captured) == 1
    assert json.loads(captured[0].content)["responseFormat"] == "text"


def test_material_local_resource_uses_pi_complete_text(db: Session) -> None:
    session = _seed_material(db)
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return _text_response("pi 局部资源正文")

    result = MaterialStudyAgentService().generate_local_resource(
        db,
        session.id,
        "summary_card",
        llm_client=_pi_client(handler),
    )

    local_resource = result["localResource"]
    assert local_resource["provider"] == "llm"
    assert local_resource["content"] == {"body": "pi 局部资源正文"}
    assert len(captured) == 1
    assert json.loads(captured[0].content)["responseFormat"] == "text"


def test_material_fallbacks_keep_rule_based_semantics_on_runtime_error(
    db: Session,
) -> None:
    session = _seed_material(db)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"error": "provider failed"})

    client = _pi_client(handler)
    agent = MaterialStudyAgentService()

    summary = agent.generate_summary(db, session.id, llm_client=client)
    assert summary["summaryProvider"] == "rule_fallback"
    assert summary["summary"]

    answer = agent.answer_question(
        db, session.id, "数组和链表有什么区别？", llm_client=client
    )
    assert answer["answerProvider"] == "rule_fallback"
    assert "材料中与您问题相关的段落摘录" in answer["answer"]
    assert answer["sourceRefs"]

    resource = agent.generate_local_resource(
        db, session.id, "summary_card", llm_client=client
    )
    assert resource["localResource"]["provider"] == "rule_fallback"
    assert resource["localResource"]["resourceType"] == "source_excerpt_card"


# ── Material study: suggested prompts (complete_json path) ──────


def test_material_suggested_prompts_parse_fenced_json(db: Session) -> None:
    session = _seed_material(db)
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return _text_response(
            '```json\n{"prompts": ["数组和链表有什么区别？", "栈和队列的应用场景是什么？"]}\n```'
        )

    result = MaterialStudyAgentService().generate_suggested_prompts(
        db, session.id, llm_client=_pi_client(handler)
    )

    assert result["prompts"] == [
        "数组和链表有什么区别？",
        "栈和队列的应用场景是什么？",
    ]
    assert len(captured) == 1
    assert json.loads(captured[0].content)["responseFormat"] == "json"


def test_material_suggested_prompts_invalid_json_returns_empty(db: Session) -> None:
    session = _seed_material(db)

    def handler(request: httpx.Request) -> httpx.Response:
        return _text_response("这不是 JSON")

    result = MaterialStudyAgentService().generate_suggested_prompts(
        db, session.id, llm_client=_pi_client(handler)
    )

    assert result == {"prompts": []}


def test_material_suggested_prompts_runtime_error_returns_empty(db: Session) -> None:
    session = _seed_material(db)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"error": "provider failed"})

    result = MaterialStudyAgentService().generate_suggested_prompts(
        db, session.id, llm_client=_pi_client(handler)
    )

    assert result == {"prompts": []}
