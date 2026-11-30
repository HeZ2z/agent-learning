"""PIN lifecycle management: set, change, clear.

Three distinct actions, each with its own precondition checks and
stable 409 sub-codes so the User Profile page can show inline
messages without parsing message strings.
"""

import hashlib
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.runtime import User


class PinConflictError(Exception):
    """Raised when a PIN action cannot be completed due to state conflict."""

    def __init__(self, error_code: str, message: str) -> None:
        self.error_code = error_code
        super().__init__(message)


def _hash_pin(pin: str) -> str:
    return hashlib.sha256(pin.encode("utf-8")).hexdigest()


def _get_user(db: Session, user_id: UUID) -> User:
    """Fetch a user or raise PinConflictError if not found."""
    user = db.get(User, user_id)
    if user is None:
        raise PinConflictError("USER_NOT_FOUND", "用户不存在。")
    return user


def _user_profile_dict(user: User) -> dict:
    return {
        "id": str(user.id),
        "name": user.name,
        "hasPin": bool(user.pin_digest),
    }


def set_pin(db: Session, user_id: UUID, new_pin: str) -> dict:
    """Set PIN for a user who currently has no PIN.

    Raises PinConflictError(PIN_ALREADY_SET) when the user already has a PIN.
    """
    user = _get_user(db, user_id)

    if bool(user.pin_digest):
        raise PinConflictError(
            "PIN_ALREADY_SET",
            "已设置 PIN，如需更改请使用修改功能。",
        )

    user.pin_digest = _hash_pin(new_pin)
    db.commit()
    return _user_profile_dict(user)


def change_pin(db: Session, user_id: UUID, current_pin: str, new_pin: str) -> dict:
    """Change PIN for a user who currently has a PIN.

    Raises PinConflictError(PIN_NOT_SET) when the user has no PIN.
    Raises PinConflictError(PIN_MISMATCH) when current_pin is wrong.
    """
    user = _get_user(db, user_id)

    if not user.pin_digest:
        raise PinConflictError(
            "PIN_NOT_SET",
            "当前未设置 PIN，请先设置 PIN。",
        )

    if _hash_pin(current_pin) != user.pin_digest:
        raise PinConflictError(
            "PIN_MISMATCH",
            "当前 PIN 不匹配，请重试。",
        )

    user.pin_digest = _hash_pin(new_pin)
    db.commit()
    return _user_profile_dict(user)


def clear_pin(db: Session, user_id: UUID, current_pin: str) -> dict:
    """Clear PIN for a user who currently has a PIN.

    Raises PinConflictError(PIN_NOT_SET) when the user has no PIN.
    Raises PinConflictError(PIN_MISMATCH) when current_pin is wrong.
    """
    user = _get_user(db, user_id)

    if not user.pin_digest:
        raise PinConflictError(
            "PIN_NOT_SET",
            "当前未设置 PIN，请先设置 PIN。",
        )

    if _hash_pin(current_pin) != user.pin_digest:
        raise PinConflictError(
            "PIN_MISMATCH",
            "当前 PIN 不匹配，请重试。",
        )

    user.pin_digest = ""
    db.commit()
    return _user_profile_dict(user)
