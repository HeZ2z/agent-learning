"""Lightweight identity establishment and restoration.

Orchestrates the five-branch create-or-restore decision for POST /identity
and builds the resume-context projection for GET /users/{id}/resume-context.
"""

import hashlib
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.runtime import LearningSession, Student, User


class IdentityConflictError(Exception):
    """Raised when identity restoration conflicts with the target user's PIN state."""

    def __init__(self, error_code: str, message: str) -> None:
        self.error_code = error_code
        super().__init__(message)


def _hash_pin(pin: str) -> str:
    return hashlib.sha256(pin.encode("utf-8")).hexdigest()


def _find_user_by_name(db: Session, name: str) -> User | None:
    return db.scalar(select(User).where(User.name == name))


def _find_active_session(db: Session, student_id: str) -> LearningSession | None:
    return db.scalar(
        select(LearningSession)
        .where(LearningSession.student_id == student_id)
        .order_by(LearningSession.created_at.desc())
        .limit(1)
    )


def build_resume_context(
    db: Session, user: User
) -> dict:
    """Build the minimal resume-context projection for a user.

    Returns { hasSession, sessionId, nextAction, nextActionTargetNodeId }.
    When hasSession is false, the three nullable fields are all null.
    """
    active_session = _find_active_session(db, str(user.id))
    if active_session is None:
        return {
            "hasSession": False,
            "sessionId": None,
            "nextAction": None,
            "nextActionTargetNodeId": None,
        }

    from app.services.learning_sessions import (
        compute_next_action,
        get_learning_session_view,
    )

    view = get_learning_session_view(db, active_session.id)
    if view is None:
        return {
            "hasSession": False,
            "sessionId": None,
            "nextAction": None,
            "nextActionTargetNodeId": None,
        }

    return {
        "hasSession": True,
        "sessionId": str(active_session.id),
        "nextAction": view.get("nextAction"),
        "nextActionTargetNodeId": view.get("nextActionTargetNodeId"),
    }


def create_or_restore_identity(
    db: Session, name: str, pin: str | None
) -> dict:
    """Establish or restore lightweight identity.

    Five-branch decision matrix:
    1. Name not found → create User + Student
    2. Name found + user has no PIN + none submitted → restore
    3. Name found + user has PIN + none submitted → 409 PIN_REQUIRED
    4. Name found + user has PIN + wrong PIN → 409 PIN_MISMATCH
    5. Name found + user has no PIN + PIN submitted → 409 PIN_NOT_EXPECTED

    Also implicit: Name found + user has PIN + correct PIN → restore (branch 2 variant).
    """
    existing = _find_user_by_name(db, name)

    if existing is None:
        return _create_identity(db, name, pin)

    return _restore_identity(db, existing, pin)


def _create_identity(db: Session, name: str, pin: str | None) -> dict:
    """Branch 1: create a new User and Student with shared ID."""
    user = User(
        name=name,
        pin_digest=_hash_pin(pin) if pin else "",
    )
    db.add(user)
    db.flush()

    student = Student(id=user.id)
    db.add(student)
    db.commit()
    db.refresh(user)

    return {
        "user": {"id": str(user.id), "name": user.name},
        "resumeContext": {
            "hasSession": False,
            "sessionId": None,
            "nextAction": None,
            "nextActionTargetNodeId": None,
        },
    }


def _restore_identity(db: Session, user: User, pin: str | None) -> dict:
    """Branches 2–5: restore an existing user after PIN gate checks."""
    has_pin = bool(user.pin_digest)

    if has_pin and not pin:
        raise IdentityConflictError(
            "PIN_REQUIRED",
            "该用户已设置 PIN，请输入 PIN 恢复。",
        )

    if has_pin and pin and _hash_pin(pin) != user.pin_digest:
        raise IdentityConflictError(
            "PIN_MISMATCH",
            "PIN 不匹配，请重试。",
        )

    if not has_pin and pin:
        raise IdentityConflictError(
            "PIN_NOT_EXPECTED",
            "该用户未设置 PIN，无需 PIN 即可恢复。如需设置 PIN，请进入后前往个人资料页。",
        )

    # Branch 2: restore (no PIN + no PIN, or has PIN + correct PIN)
    resume_ctx = build_resume_context(db, user)
    return {
        "user": {"id": str(user.id), "name": user.name},
        "resumeContext": resume_ctx,
    }


def get_user_for_resume(db: Session, user_id: UUID) -> User | None:
    """Look up a user by ID for resume-context, returning None if not found."""
    return db.get(User, user_id)
