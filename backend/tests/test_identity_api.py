"""Identity API tests — lightweight user identity entry and resume-context."""

from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.identity import IdentityRequest, establish_or_restore_identity, read_resume_context
from app.db.base import Base
from app.models.runtime import LearningSession, Student, User


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler: Any, **kw: Any) -> str:
    return "JSON"


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)


# ── Helpers ───────────────────────────────────────────────────────────


def _call_identity(session_factory: sessionmaker[Session], name: str, pin: str | None = None) -> dict:
    with session_factory() as db:
        return establish_or_restore_identity(
            IdentityRequest(name=name, pin=pin),
            db,
        )


def _setup_user(session_factory: sessionmaker[Session], name: str, pin_digest: str = "") -> User:
    """Directly insert a user into the database."""
    with session_factory() as db:
        user = User(name=name, pin_digest=pin_digest)
        db.add(user)
        db.flush()
        student = Student(id=user.id)
        db.add(student)
        db.commit()
        db.refresh(user)
        return user


# ── Branch 1: create new user (name not found) ────────────────────────


def test_create_new_user_returns_user_and_resume_context(session_factory):
    result = _call_identity(session_factory, "张三")

    assert result["user"]["name"] == "张三"
    assert "id" in result["user"]
    assert result["resumeContext"]["hasSession"] is False
    assert result["resumeContext"]["sessionId"] is None
    assert result["resumeContext"]["nextAction"] is None
    assert result["resumeContext"]["nextActionTargetNodeId"] is None


def test_create_new_user_with_pin_saves_hashed_pin(session_factory):
    result = _call_identity(session_factory, "李四", pin="123456")

    assert result["user"]["name"] == "李四"
    # Verify PIN is hashed, not stored in plaintext
    with session_factory() as db:
        import hashlib
        user = db.get(User, UUID(result["user"]["id"]))
        expected_digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
        assert user.pin_digest == expected_digest


def test_create_new_user_creates_student_with_shared_id(session_factory):
    result = _call_identity(session_factory, "王五")

    user_id = UUID(result["user"]["id"])
    with session_factory() as db:
        student = db.get(Student, user_id)
        assert student is not None
        assert student.id == user_id


def test_create_new_user_name_is_persisted(session_factory):
    result = _call_identity(session_factory, "赵六")

    with session_factory() as db:
        user = db.get(User, UUID(result["user"]["id"]))
        assert user.name == "赵六"
        assert user.pin_digest == ""  # No PIN set


# ── Branch 2: restore existing user (no PIN + no PIN) ─────────────────


def test_restore_existing_user_without_pin(session_factory):
    _setup_user(session_factory, "张三")  # No PIN

    result = _call_identity(session_factory, "张三")

    assert result["user"]["name"] == "张三"
    assert result["resumeContext"]["hasSession"] is False


def test_restore_existing_user_with_correct_pin(session_factory):
    import hashlib
    digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
    _setup_user(session_factory, "张三", pin_digest=digest)

    result = _call_identity(session_factory, "张三", pin="123456")

    assert result["user"]["name"] == "张三"
    assert result["resumeContext"]["hasSession"] is False


def test_restore_is_idempotent(session_factory):
    _setup_user(session_factory, "张三")

    r1 = _call_identity(session_factory, "张三")
    r2 = _call_identity(session_factory, "张三")

    assert r1["user"]["id"] == r2["user"]["id"]
    # Verify no duplicate users created
    with session_factory() as db:
        from sqlalchemy import select
        count = db.scalar(select(User).where(User.name == "张三").with_only_columns(User.id).limit(10).offset(0))
        # Actually count properly
        count = len(list(db.scalars(select(User).where(User.name == "张三")).all()))
        assert count == 1


# ── Branch 3: has PIN + no PIN submitted → 409 ────────────────────────


def test_restore_with_pin_required(session_factory):
    import hashlib
    digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
    _setup_user(session_factory, "张三", pin_digest=digest)

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            establish_or_restore_identity(
                IdentityRequest(name="张三"),
                db,
            )
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error"] == "PIN_REQUIRED"


# ── Branch 4: has PIN + wrong PIN → 409 ───────────────────────────────


def test_restore_with_wrong_pin(session_factory):
    import hashlib
    digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
    _setup_user(session_factory, "张三", pin_digest=digest)

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            establish_or_restore_identity(
                IdentityRequest(name="张三", pin="999999"),
                db,
            )
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error"] == "PIN_MISMATCH"


# ── Branch 5: no PIN user + PIN submitted → 409 ───────────────────────


def test_restore_with_unexpected_pin(session_factory):
    _setup_user(session_factory, "张三")  # No PIN

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            establish_or_restore_identity(
                IdentityRequest(name="张三", pin="123456"),
                db,
            )
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error"] == "PIN_NOT_EXPECTED"


# ── Validation: 422 ────────────────────────────────────────────────────


def test_empty_name_is_invalid():
    # Pydantic validation happens at the route layer before the handler
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        IdentityRequest(name="")


def test_pin_too_short_is_invalid():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        IdentityRequest(name="张三", pin="12")


def test_pin_too_long_is_invalid():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        IdentityRequest(name="张三", pin="1234567")


def test_pin_with_letters_is_invalid():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        IdentityRequest(name="张三", pin="ab1234")


# ── resume-context ─────────────────────────────────────────────────────


def test_resume_context_returns_identity_shape(session_factory):
    user = _setup_user(session_factory, "张三")

    with session_factory() as db:
        result = read_resume_context(user.id, db, _=None)

    assert result["user"]["id"] == str(user.id)
    assert result["user"]["name"] == "张三"
    assert result["resumeContext"]["hasSession"] is False
    assert result["resumeContext"]["sessionId"] is None
    assert result["resumeContext"]["nextAction"] is None
    assert result["resumeContext"]["nextActionTargetNodeId"] is None


def test_resume_context_user_not_found(session_factory):
    import uuid
    fake_id = uuid.uuid4()

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            read_resume_context(fake_id, db, _=None)
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["error"] == "USER_NOT_FOUND"


# ── resume-context with active session ─────────────────────────────────


def _make_session(session_factory: sessionmaker[Session], user_id: UUID) -> UUID:
    """Create a minimal IDLE learning session for a user."""
    with session_factory() as db:
        session = LearningSession(
            student_id=str(user_id),
            state="IDLE",
        )
        db.add(session)
        db.commit()
        db.refresh(session)
        return session.id


def test_resume_context_with_active_session(session_factory):
    user = _setup_user(session_factory, "张三")
    session_id = _make_session(session_factory, user.id)

    with session_factory() as db:
        result = read_resume_context(user.id, db, _=None)

    assert result["resumeContext"]["hasSession"] is True
    assert result["resumeContext"]["sessionId"] == str(session_id)
    # IDLE session → nextAction is "submit_profiling"
    assert result["resumeContext"]["nextAction"] == "submit_profiling"
    assert result["resumeContext"]["nextActionTargetNodeId"] is None


# ── Session duplicate creation → 409 ──────────────────────────────────


def test_second_session_creation_returns_409(session_factory):
    """Creating a second learning session for the same student must fail."""
    user = _setup_user(session_factory, "张三")

    with session_factory() as db:
        from app.api.routes.learning_sessions import (
            CreateLearningSessionRequest,
            create_learning_session,
        )
        from fastapi import Response

        # First creation succeeds
        resp = Response()
        result1 = create_learning_session(
            CreateLearningSessionRequest(studentId=str(user.id)),
            resp,
            db,
        )
        assert "sessionId" in result1

    # Second creation must fail
    with session_factory() as db:
        import pytest
        from app.api.routes.learning_sessions import (
            CreateLearningSessionRequest,
            create_learning_session,
        )
        from fastapi import Response

        resp = Response()
        with pytest.raises(HTTPException) as exc_info:
            create_learning_session(
                CreateLearningSessionRequest(studentId=str(user.id)),
                resp,
                db,
            )
        assert exc_info.value.status_code == 409
        assert exc_info.value.detail["error"] == "ACTIVE_LEARNING_SESSION_ALREADY_EXISTS"
