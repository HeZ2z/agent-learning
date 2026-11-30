"""Tests for Material Study Agent: QA gating, summary, local resource."""

import uuid
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import session_factory
from app.models.runtime import (
    LearningSession,
    Material,
    MaterialQuestionAnswer,
    MaterialSegment,
)
from app.services.material_library import MaterialLibraryService, MIN_TEXT_LENGTH
from app.services.material_study_agent import (
    MaterialStudyAgentService,
    MaterialStudyConflictError,
    _build_source_refs,
)

# A test-only LLM client that simulates successful/failed LLM calls


class _FakeLLMClient:
    def __init__(self, should_fail: bool = False) -> None:
        self._should_fail = should_fail
        self.last_prompt: str | None = None

    def complete_json(self, prompt: str, **kwargs: Any) -> dict[str, object]:
        self.last_prompt = prompt
        if self._should_fail:
            raise RuntimeError("LLM simulation failure")
        return {"answer": "这是一个基于LLM的测试回答。"}


class _FakeLLMClientText:
    def __init__(self, should_fail: bool = False) -> None:
        self._should_fail = should_fail

    def complete_json(self, prompt: str, **kwargs: Any) -> dict[str, object]:
        if self._should_fail:
            raise RuntimeError("LLM simulation failure")
        return {}


class _FakeLLMClientPrompts:
    """Fake LLM client that returns prompts for generate_suggested_prompts."""

    def __init__(self) -> None:
        self.last_prompt: str | None = None

    def complete_json(self, prompt: str, **kwargs: Any) -> dict[str, object]:
        self.last_prompt = prompt
        return {"prompts": ["数组和链表有什么区别？", "栈和队列的应用场景是什么？"]}


@pytest.fixture
def db() -> Session:
    with session_factory() as s:
        yield s


@pytest.fixture
def agent() -> MaterialStudyAgentService:
    return MaterialStudyAgentService()


@pytest.fixture
def library() -> MaterialLibraryService:
    return MaterialLibraryService()


_STUDENT = f"test_agent_student_{uuid.uuid4().hex[:8]}"


def _make_min_text() -> str:
    base = "面向408数据结构备考。二叉树遍历是重点内容。"
    repeats = (MIN_TEXT_LENGTH // len(base)) + 2
    paragraphs = []
    for i in range(repeats):
        paragraphs.append(f"第{i+1}部分。{base * 3}")
    return "\n\n".join(paragraphs)


def _make_rich_text() -> str:
    """Create a text with many segments for meaningful QA.

    Each paragraph is ~300 chars, separated by double newlines.
    With 10 paragraphs, total ~3000 chars. After segment merging
    (target 800-1200, min standalone 300), this yields at least 3 segments.
    """
    base = "数据结构基础知识点。数组和链表的基本操作。栈和队列的应用场景。树和图的遍历。排序算法的时间复杂度分析。递归和迭代的比较分析。空间换时间的基本思路。"
    segments = [f"第{i+1}节: {base * 4}。" for i in range(10)]
    return "\n\n".join(segments)


def _create_session(db: Session) -> LearningSession:
    sess = LearningSession(student_id=_STUDENT)
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return sess


def _create_material(
    db: Session, text: str | None = None, library: MaterialLibraryService | None = None,
) -> Material:
    svc = library or MaterialLibraryService()
    return svc.create_material(db, _STUDENT, "测试材料", text or _make_rich_text())


def _activate_material(db: Session, session: LearningSession, material: Material) -> None:
    from app.services.material_session import MaterialSessionService
    svc = MaterialSessionService()
    svc.activate(db, session.id, material.id)


def test_source_refs_format() -> None:
    """_build_source_refs formats material_id and segment indices correctly."""
    refs = _build_source_refs("mat_001", [2, 5])
    assert refs == ["material:mat_001:segments:2,5"]

    refs_single = _build_source_refs("mat_001", [3])
    assert refs_single == ["material:mat_001:segment:3"]


class TestQA:
    def test_qa_answered(self, db: Session, agent: MaterialStudyAgentService, library: MaterialLibraryService) -> None:
        """When retrieval hits, answer with answered status and sourceRefs."""
        sess = _create_session(db)
        mat = _create_material(db, _make_rich_text(), library)
        _activate_material(db, sess, mat)

        llm = _FakeLLMClient()
        result = agent.answer_question(db, sess.id, "关于数组和链表有什么特点？", llm_client=llm)
        assert result["answerStatus"] == "answered"
        assert result["answerProvider"] in ("llm", "rule_fallback")
        assert len(result["sourceRefs"]) > 0

    def test_qa_unrelated_question_still_returns_answered(self, db: Session, agent: MaterialStudyAgentService, library: MaterialLibraryService) -> None:
        """Even unrelated questions should still get an answered response from fallback context."""
        sess = _create_session(db)
        mat = _create_material(db, _make_rich_text(), library)
        _activate_material(db, sess, mat)

        # Ask about something unrelated
        result = agent.answer_question(db, sess.id, "量子力学和相对论的关系是什么？")
        assert result["answerStatus"] == "answered"
        assert result["answerProvider"] in ("llm", "rule_fallback")
        assert len(result["sourceRefs"]) > 0

        qas = list(
            db.scalars(
                select(MaterialQuestionAnswer)
                .where(MaterialQuestionAnswer.material_id == mat.id)
            ).all()
        )
        answered = [qa for qa in qas if qa.answer_status == "answered"]
        assert len(answered) == 1

    def test_qa_short_material_still_returns_answered(self, db: Session, agent: MaterialStudyAgentService, library: MaterialLibraryService) -> None:
        """Short material still answers using the available material segments."""
        sess = _create_session(db)
        # Create material with >= 500 chars but no paragraph breaks (1 segment)
        long_line = "数据结构基础知识点。数组和链表是线性结构。栈和队列是受限结构。树和图是非线性结构。" * 30
        mat = library.create_material(db, _STUDENT, "短材料", long_line)
        _activate_material(db, sess, mat)

        result = agent.answer_question(db, sess.id, "你有什么特点？")
        assert result["answerStatus"] == "answered"
        assert result["answerProvider"] in ("llm", "rule_fallback")
        assert len(result["sourceRefs"]) > 0

    def test_qa_short_question_still_returns_answered(self, db: Session, agent: MaterialStudyAgentService, library: MaterialLibraryService) -> None:
        """Short questions should still be answered instead of being rejected."""
        sess = _create_session(db)
        mat = _create_material(db, _make_rich_text(), library)
        _activate_material(db, sess, mat)

        result = agent.answer_question(db, sess.id, "你好")
        assert result["answerStatus"] == "answered"
        qas = list(
            db.scalars(
                select(MaterialQuestionAnswer)
                .where(MaterialQuestionAnswer.material_id == mat.id)
                .order_by(MaterialQuestionAnswer.created_at.desc())
            ).all()
        )
        assert qas[0].answer_status == "answered"

    def test_qa_fallback_on_llm_failure(self, db: Session, agent: MaterialStudyAgentService, library: MaterialLibraryService) -> None:
        """When LLM fails, answer uses rule fallback with answered status and sourceRefs."""
        sess = _create_session(db)
        mat = _create_material(db, _make_rich_text(), library)
        _activate_material(db, sess, mat)

        failing_llm = _FakeLLMClient(should_fail=True)
        result = agent.answer_question(db, sess.id, "关于栈和队列有什么特点？", llm_client=failing_llm)
        assert result["answerStatus"] == "answered"
        assert result["answerProvider"] == "rule_fallback"
        assert len(result["sourceRefs"]) > 0

    def test_qa_no_active_material(self, db: Session, agent: MaterialStudyAgentService) -> None:
        """Asking a question without active material raises ConflictError."""
        sess = _create_session(db)
        with pytest.raises(MaterialStudyConflictError):
            agent.answer_question(db, sess.id, "关于数据结构有什么问题？")

    def test_suggested_prompts_scoped_to_active_material(
        self, db: Session, agent: MaterialStudyAgentService, library: MaterialLibraryService
    ) -> None:
        """Suggested prompts must only include QA history from the active material,
        not from other materials under the same learning session."""
        sess = _create_session(db)
        mat_a = _create_material(db, _make_rich_text(), library)
        mat_b = _create_material(db, _make_rich_text(), library)

        # Activate material A, ask a question (creates QA for A)
        _activate_material(db, sess, mat_a)
        agent.answer_question(db, sess.id, "关于数组和链表有什么特点？")

        # Activate material B, ask a question (creates QA for B)
        _activate_material(db, sess, mat_b)
        agent.answer_question(db, sess.id, "关于栈和队列有什么特点？")

        # Switch back to material A
        _activate_material(db, sess, mat_a)

        # Generate suggested prompts — should only see QA from material A
        llm = _FakeLLMClientPrompts()
        result = agent.generate_suggested_prompts(db, sess.id, llm_client=llm)
        assert "prompts" in result
        assert len(result["prompts"]) > 0

        # Verify the LLM prompt includes QA from material A but not material B
        assert llm.last_prompt is not None
        import json
        prompt_data = json.loads(llm.last_prompt)
        recent_qa = prompt_data.get("recentQa", [])
        # QA from material A (asked about 数组和链表) should be present
        qa_questions = [qa["question"] for qa in recent_qa]
        assert any("数组" in q or "链表" in q for q in qa_questions)
        # QA from material B (asked about 栈和队列) should NOT be present
        assert not any("栈" in q or "队列" in q for q in qa_questions)

    def test_qa_answered_is_persisted_for_refresh_when_retrieval_is_weak(
        self, db: Session, agent: MaterialStudyAgentService, library: MaterialLibraryService
    ) -> None:
        """Weak retrieval still persists an answered QA item for refresh."""
        sess = _create_session(db)
        mat = _create_material(db, _make_rich_text(), library)
        _activate_material(db, sess, mat)

        result = agent.answer_question(db, sess.id, "量子力学和相对论的关系是什么？")
        assert result["answerStatus"] == "answered"

        qas = list(
            db.scalars(
                select(MaterialQuestionAnswer)
                .where(MaterialQuestionAnswer.material_id == mat.id)
                .order_by(MaterialQuestionAnswer.created_at.desc())
            ).all()
        )
        assert qas[0].answer_status == "answered"


class TestSummary:
    def test_summary_fallback(self, db: Session, agent: MaterialStudyAgentService, library: MaterialLibraryService) -> None:
        """Summary falls back to first 200 chars when LLM is unavailable."""
        sess = _create_session(db)
        mat = _create_material(db, _make_rich_text(), library)
        _activate_material(db, sess, mat)

        result = agent.generate_summary(db, sess.id)
        assert result["summaryStatus"] == "ready"
        assert result["summaryProvider"] == "rule_fallback"
        assert len(result["summary"]) > 0


class TestLocalResource:
    def test_local_resource_fallback(self, db: Session, agent: MaterialStudyAgentService, library: MaterialLibraryService) -> None:
        """Local resource falls back to source_excerpt_card when LLM is unavailable."""
        sess = _create_session(db)
        mat = _create_material(db, _make_rich_text(), library)
        _activate_material(db, sess, mat)

        result = agent.generate_local_resource(db, sess.id, "summary_card")
        assert "localResource" in result
        lr = result["localResource"]
        assert lr["provider"] == "rule_fallback"
        assert lr["resourceType"] == "source_excerpt_card"
