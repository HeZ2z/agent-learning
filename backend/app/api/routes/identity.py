"""Identity routes — lightweight user identity entry and resume-context."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies import require_current_user
from app.api.error_codes import ErrorCode
from app.api.schemas import COMMON_ERROR_RESPONSES
from app.db.session import get_db_session
from app.services.identity import (
    IdentityConflictError,
    build_resume_context,
    create_or_restore_identity,
    get_user_for_resume,
)

router = APIRouter()


# ── Request models ───────────────────────────────────────────────────


class IdentityRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    pin: str | None = Field(
        None,
        min_length=4,
        max_length=6,
        pattern=r"^\d{4,6}$",
        description="Optional 4-6 digit PIN",
    )


# ── POST /identity ───────────────────────────────────────────────────


@router.post(
    "/identity",
    status_code=status.HTTP_200_OK,
    responses={
        **COMMON_ERROR_RESPONSES,
        200: {"description": "Identity established or restored"},
    },
)
def establish_or_restore_identity(
    payload: IdentityRequest,
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Establish or restore a lightweight user identity.

    Accepts a name and optional PIN. The backend decides:
    - Name unknown → create a new User + Student → return user + resumeContext
    - Name known + correct/missing PIN → restore → return user + resumeContext
    - Name known + PIN conflict → 409 with stable sub-code
    """
    try:
        return create_or_restore_identity(
            db,
            name=payload.name,
            pin=payload.pin,
        )
    except IdentityConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": exc.error_code,
                "message": str(exc),
            },
        ) from exc


# ── GET /users/{userId}/resume-context ───────────────────────────────


@router.get(
    "/users/{userId}/resume-context",
    status_code=status.HTTP_200_OK,
    responses={
        **COMMON_ERROR_RESPONSES,
        200: {"description": "Resume context for the current user"},
        403: {"description": "Identity mismatch"},
    },
)
def read_resume_context(
    userId: UUID,
    db: Session = Depends(get_db_session),
    _: None = Depends(require_current_user),
) -> dict[str, Any]:
    """Return the resume-context projection for the current user.

    Used by the frontend on app boot when a local currentUser exists.
    Returns the same { user, resumeContext } shape as POST /identity.

    - 200: user exists, resumeContext returned
    - 404: user no longer exists → frontend clears local context
    - 403: header userId ≠ path userId → frontend clears local context
    """
    user = get_user_for_resume(db, userId)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": ErrorCode.USER_NOT_FOUND,
                "message": "用户不存在。",
            },
        )

    return {
        "user": {"id": str(user.id), "name": user.name},
        "resumeContext": build_resume_context(db, user),
    }
