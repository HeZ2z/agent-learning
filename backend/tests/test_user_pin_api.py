"""User PIN API tests — set, change, clear PIN endpoints."""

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

from app.api.routes.users import (
    ChangePinRequest,
    ClearPinRequest,
    SetPinRequest,
    create_user_pin,
    delete_user_pin,
    read_user_profile,
    update_user_pin,
)
from app.db.base import Base
from app.models.runtime import Student, User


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


def _setup_user(session_factory: sessionmaker[Session], name: str, pin_digest: str = "") -> User:
    with session_factory() as db:
        user = User(name=name, pin_digest=pin_digest)
        db.add(user)
        db.flush()
        student = Student(id=user.id)
        db.add(student)
        db.commit()
        db.refresh(user)
        return user


# ── GET /users/{id} ───────────────────────────────────────────────────


def test_get_user_profile_returns_id_name_has_pin(session_factory):
    user = _setup_user(session_factory, "张三")

    with session_factory() as db:
        result = read_user_profile(user.id, db, _=None)

    assert result["id"] == str(user.id)
    assert result["name"] == "张三"
    assert result["hasPin"] is False


def test_get_user_profile_with_pin(session_factory):
    import hashlib
    digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
    user = _setup_user(session_factory, "张三", pin_digest=digest)

    with session_factory() as db:
        result = read_user_profile(user.id, db, _=None)

    assert result["hasPin"] is True


def test_get_user_profile_not_found(session_factory):
    import uuid
    fake_id = uuid.uuid4()

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            read_user_profile(fake_id, db, _=None)
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["error"] == "USER_NOT_FOUND"


# ── POST /users/{id}/pin (set) ────────────────────────────────────────


def test_set_pin_creates_pin_hash(session_factory):
    user = _setup_user(session_factory, "张三")

    with session_factory() as db:
        result = create_user_pin(user.id, SetPinRequest(newPin="123456"), db, _=None)

    assert result["hasPin"] is True
    # Verify hash was set
    with session_factory() as db:
        updated = db.get(User, user.id)
        assert updated.pin_digest != ""
        assert updated.pin_digest != "123456"  # Not plaintext


def test_set_pin_returns_updated_profile(session_factory):
    user = _setup_user(session_factory, "张三")

    with session_factory() as db:
        result = create_user_pin(user.id, SetPinRequest(newPin="123456"), db, _=None)

    assert result["id"] == str(user.id)
    assert result["name"] == "张三"
    assert result["hasPin"] is True


def test_set_pin_already_set_returns_409(session_factory):
    import hashlib
    digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
    user = _setup_user(session_factory, "张三", pin_digest=digest)

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            create_user_pin(user.id, SetPinRequest(newPin="654321"), db, _=None)
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error"] == "PIN_ALREADY_SET"


# ── PUT /users/{id}/pin (change) ──────────────────────────────────────


def test_change_pin_updates_hash(session_factory):
    import hashlib
    old_digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
    user = _setup_user(session_factory, "张三", pin_digest=old_digest)

    with session_factory() as db:
        result = update_user_pin(
            user.id,
            ChangePinRequest(currentPin="123456", newPin="654321"),
            db,
            _=None,
        )

    assert result["hasPin"] is True
    with session_factory() as db:
        updated = db.get(User, user.id)
        assert updated.pin_digest != old_digest


def test_change_pin_wrong_current_pin_returns_409(session_factory):
    import hashlib
    digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
    user = _setup_user(session_factory, "张三", pin_digest=digest)

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            update_user_pin(
                user.id,
                ChangePinRequest(currentPin="999999", newPin="654321"),
                db,
                _=None,
            )
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error"] == "PIN_MISMATCH"


def test_change_pin_not_set_returns_409(session_factory):
    user = _setup_user(session_factory, "张三")  # No PIN

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            update_user_pin(
                user.id,
                ChangePinRequest(currentPin="123456", newPin="654321"),
                db,
                _=None,
            )
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error"] == "PIN_NOT_SET"


# ── DELETE /users/{id}/pin (clear) ─────────────────────────────────────


def test_clear_pin_empties_hash(session_factory):
    import hashlib
    digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
    user = _setup_user(session_factory, "张三", pin_digest=digest)

    with session_factory() as db:
        result = delete_user_pin(
            user.id,
            ClearPinRequest(currentPin="123456"),
            db,
            _=None,
        )

    assert result["hasPin"] is False
    with session_factory() as db:
        updated = db.get(User, user.id)
        assert updated.pin_digest == ""


def test_clear_pin_wrong_current_pin_returns_409(session_factory):
    import hashlib
    digest = hashlib.sha256("123456".encode("utf-8")).hexdigest()
    user = _setup_user(session_factory, "张三", pin_digest=digest)

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            delete_user_pin(
                user.id,
                ClearPinRequest(currentPin="999999"),
                db,
                _=None,
            )
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error"] == "PIN_MISMATCH"


def test_clear_pin_not_set_returns_409(session_factory):
    user = _setup_user(session_factory, "张三")  # No PIN

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            delete_user_pin(
                user.id,
                ClearPinRequest(currentPin="123456"),
                db,
                _=None,
            )
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error"] == "PIN_NOT_SET"


# ── Non-existent user → 404 (not 409) ─────────────────────────────────


def test_set_pin_nonexistent_user_returns_404(session_factory):
    import uuid
    fake_id = uuid.uuid4()

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            create_user_pin(fake_id, SetPinRequest(newPin="123456"), db, _=None)
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["error"] == "USER_NOT_FOUND"


def test_change_pin_nonexistent_user_returns_404(session_factory):
    import uuid
    fake_id = uuid.uuid4()

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            update_user_pin(
                fake_id,
                ChangePinRequest(currentPin="123456", newPin="654321"),
                db,
                _=None,
            )
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["error"] == "USER_NOT_FOUND"


def test_clear_pin_nonexistent_user_returns_404(session_factory):
    import uuid
    fake_id = uuid.uuid4()

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            delete_user_pin(fake_id, ClearPinRequest(currentPin="123456"), db, _=None)
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["error"] == "USER_NOT_FOUND"


# ── Invalid currentPin format → 422 (Pydantic) ────────────────────────


def test_change_pin_current_pin_too_short_raises_validation_error():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ChangePinRequest(currentPin="12", newPin="123456")


def test_change_pin_current_pin_too_long_raises_validation_error():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ChangePinRequest(currentPin="1234567", newPin="123456")


def test_change_pin_current_pin_with_letters_raises_validation_error():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ChangePinRequest(currentPin="ab1234", newPin="123456")


def test_clear_pin_current_pin_too_short_raises_validation_error():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ClearPinRequest(currentPin="12")


def test_clear_pin_current_pin_with_letters_raises_validation_error():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ClearPinRequest(currentPin="ab1234")


# ── require_current_user dependency ───────────────────────────────────


def test_require_current_user_header_not_uuid():
    from unittest.mock import MagicMock
    from app.api.dependencies import require_current_user

    request = MagicMock()
    request.path_params = {"userId": "7e7f4c2e-2a9f-4fb7-98f0-a928f0e9d0b3"}

    with pytest.raises(HTTPException) as exc_info:
        require_current_user(request, x_current_user_id="not-a-uuid")
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["error"] == "USER_IDENTITY_MISMATCH"


def test_require_current_user_mismatch():
    from unittest.mock import MagicMock
    from app.api.dependencies import require_current_user

    request = MagicMock()
    request.path_params = {"userId": "7e7f4c2e-2a9f-4fb7-98f0-a928f0e9d0b3"}

    with pytest.raises(HTTPException) as exc_info:
        require_current_user(
            request,
            x_current_user_id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
        )
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["error"] == "USER_IDENTITY_MISMATCH"


# ── ORM metadata alignment with migration target ──────────────────────


def test_user_model_name_has_unique_constraint():
    """Verify the ORM model declares name as globally unique."""
    from sqlalchemy import UniqueConstraint
    table_args = User.__table_args__
    assert table_args is not None
    # Find the UniqueConstraint on name
    uq = next(
        (arg for arg in table_args if isinstance(arg, UniqueConstraint) and "name" in arg.name),
        None,
    )
    assert uq is not None, "User model must have a UniqueConstraint on name"
    # Should be single-column on name, not composite
    cols = [c.name for c in uq.columns]
    assert cols == ["name"], f"Expected [name], got {cols}"


def test_user_model_pin_digest_nullable():
    """Verify pin_digest is nullable in the ORM model."""
    pin_col = User.__table__.c.pin_digest
    assert pin_col.nullable is True, "pin_digest must be nullable"
