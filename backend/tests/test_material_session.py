"""Tests for the Material Session service: activate, close, view, switch."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import session_factory
from app.models.runtime import (
    LearningSession,
    Material,
    MaterialQuestionAnswer,
    MaterialSegment,
    LearningSessionState,
)
from app.services.material_library import (
    MaterialLibraryService,
    MaterialNotFoundError,
    MaterialNotOwnedError,
    MIN_TEXT_LENGTH,
)
from app.services.material_session import MaterialSessionService


@pytest.fixture
def db() -> Session:
    with session_factory() as s:
        yield s


@pytest.fixture
def service() -> MaterialSessionService:
    return MaterialSessionService()


@pytest.fixture
def library() -> MaterialLibraryService:
    return MaterialLibraryService()


_STUDENT_A = f"test_session_student_a_{uuid.uuid4().hex[:8]}"
_STUDENT_B = f"test_session_student_b_{uuid.uuid4().hex[:8]}"


def _make_min_text() -> str:
    base = "面向408数据结构备考。二叉树遍历是重点。"
    repeats = (MIN_TEXT_LENGTH // len(base)) + 2
    paragraphs = []
    for i in range(repeats):
        paragraphs.append(f"第{i+1}部分。{base * 3}")
    return "\n\n".join(paragraphs)


def _create_session(db: Session, student_id: str = _STUDENT_A) -> LearningSession:
    session = LearningSession(student_id=student_id)
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def _create_material(
    db: Session, student_id: str = _STUDENT_A, library: MaterialLibraryService | None = None,
) -> Material:
    svc = library or MaterialLibraryService()
    return svc.create_material(db, student_id, "测试材料", _make_min_text())


class TestActivateMaterial:
    def test_activate_material_success(self, db: Session, service: MaterialSessionService, library: MaterialLibraryService) -> None:
        """Activating a material returns status=active with segments and QA window."""
        sess = _create_session(db)
        mat = _create_material(db, _STUDENT_A, library)

        view = service.activate(db, sess.id, mat.id)

        assert view["status"] == "active"
        assert view["activeMaterial"] is not None
        assert view["activeMaterial"]["materialId"] == str(mat.id)
        assert "segments" in view
        assert len(view["segments"]) > 0
        assert "qaWindow" in view
        assert view["qaWindow"]["total"] >= 0
        assert isinstance(view["qaWindow"]["recent"], list)
        assert view["activeMaterial"]["summaryStatus"] == "not_generated"

    def test_activate_cross_student_rejected(self, db: Session, service: MaterialSessionService, library: MaterialLibraryService) -> None:
        """Activating another student's material raises MaterialNotOwnedError."""
        sess = _create_session(db, _STUDENT_A)
        mat = _create_material(db, _STUDENT_B, library)  # Student B's material

        with pytest.raises(MaterialNotOwnedError):
            service.activate(db, sess.id, mat.id)

    def test_activate_nonexistent_material(self, db: Session, service: MaterialSessionService) -> None:
        """Activating a non-existent material raises MaterialNotFoundError."""
        from uuid import uuid4
        sess = _create_session(db)
        with pytest.raises(MaterialNotFoundError):
            service.activate(db, sess.id, uuid4())


class TestCloseMaterial:
    def test_close_clears_temp_state(self, db: Session, service: MaterialSessionService, library: MaterialLibraryService) -> None:
        """Closing a session clears active_material_id and returns no_active_material status."""
        sess = _create_session(db)
        mat = _create_material(db, _STUDENT_A, library)
        service.activate(db, sess.id, mat.id)

        view = service.close(db, sess.id)

        assert view["status"] == "no_active_material"
        assert view["activeMaterial"] is None

    def test_close_no_active_material(self, db: Session, service: MaterialSessionService) -> None:
        """Closing a session with no active material returns no_active_material."""
        sess = _create_session(db)
        view = service.close(db, sess.id)
        assert view["status"] == "no_active_material"


class TestGetView:
    def test_delete_active_material_returns_no_active(
        self, db: Session, service: MaterialSessionService, library: MaterialLibraryService,
    ) -> None:
        """If the active material was deleted, get_view returns no_active_material."""
        sess = _create_session(db)
        mat = _create_material(db, _STUDENT_A, library)
        service.activate(db, sess.id, mat.id)

        # Delete the material directly (simulating another client)
        db.delete(mat)
        db.commit()

        view = service.get_view(db, sess.id)
        assert view["status"] == "no_active_material"

    def test_switch_material_clears_temp(
        self, db: Session, service: MaterialSessionService, library: MaterialLibraryService,
    ) -> None:
        """Switching to a different material implicitly closes the current one."""
        sess = _create_session(db)
        mat1 = _create_material(db, _STUDENT_A, library)
        mat2 = _create_material(db, _STUDENT_A, library)

        # Activate first material
        view1 = service.activate(db, sess.id, mat1.id)
        assert view1["activeMaterial"]["materialId"] == str(mat1.id)

        # Switch to second material
        view2 = service.activate(db, sess.id, mat2.id)
        assert view2["activeMaterial"]["materialId"] == str(mat2.id)
        assert view2["status"] == "active"

    def test_get_view_includes_non_answered_qa_records(
        self, db: Session, service: MaterialSessionService, library: MaterialLibraryService,
    ) -> None:
        """QA window should include visible non-answered outcomes after refresh."""
        sess = _create_session(db)
        mat = _create_material(db, _STUDENT_A, library)
        service.activate(db, sess.id, mat.id)

        db.add(
            MaterialQuestionAnswer(
                material_id=mat.id,
                question="你好",
                answer="问题太宽泛，请提供更具体的问题（至少10个字符）。",
                answer_status="question_too_broad",
                answer_provider=None,
                source_refs=[],
            )
        )
        db.commit()

        view = service.get_view(db, sess.id)
        assert view["qaWindow"]["total"] >= 1
        assert view["qaWindow"]["recent"][-1]["answerStatus"] == "question_too_broad"
