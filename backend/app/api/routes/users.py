"""User account routes — profile reading and PIN management."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies import require_current_user
from app.api.error_codes import ErrorCode
from app.api.schemas import COMMON_ERROR_RESPONSES
from app.db.session import get_db_session
from app.services.user_pin import PinConflictError, set_pin, change_pin, clear_pin
from app.services.user_profile import get_user_profile_view

router = APIRouter()


def _map_pin_conflict(exc: PinConflictError) -> HTTPException:
    """Map a PinConflictError to the correct HTTP status.

    USER_NOT_FOUND → 404 (target user does not exist).
    PIN_ALREADY_SET / PIN_NOT_SET / PIN_MISMATCH → 409 (state conflict).
    """
    if exc.error_code == ErrorCode.USER_NOT_FOUND:
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": exc.error_code, "message": str(exc)},
        )
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"error": exc.error_code, "message": str(exc)},
    )


# ── Request models ───────────────────────────────────────────────────


class SetPinRequest(BaseModel):
    newPin: str = Field(
        min_length=4,
        max_length=6,
        pattern=r"^\d{4,6}$",
        alias="newPin",
    )


class ChangePinRequest(BaseModel):
    currentPin: str = Field(
        min_length=4,
        max_length=6,
        pattern=r"^\d{4,6}$",
        alias="currentPin",
    )
    newPin: str = Field(
        min_length=4,
        max_length=6,
        pattern=r"^\d{4,6}$",
        alias="newPin",
    )


class ClearPinRequest(BaseModel):
    currentPin: str = Field(
        min_length=4,
        max_length=6,
        pattern=r"^\d{4,6}$",
        alias="currentPin",
    )


# ── GET /users/{userId} ──────────────────────────────────────────────


@router.get(
    "/users/{userId}",
    status_code=status.HTTP_200_OK,
    responses={
        **COMMON_ERROR_RESPONSES,
        200: {"description": "User profile projection"},
        403: {"description": "Identity mismatch"},
    },
)
def read_user_profile(
    userId: UUID,
    db: Session = Depends(get_db_session),
    _: None = Depends(require_current_user),
) -> dict[str, Any]:
    """Return the account-layer user profile.

    - 200: { id, name, hasPin }
    - 404: user not found
    - 403: header userId ≠ path userId
    """
    view = get_user_profile_view(db, userId)
    if view is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": ErrorCode.USER_NOT_FOUND,
                "message": "用户不存在。",
            },
        )
    return view


# ── POST /users/{userId}/pin (set) ────────────────────────────────────


@router.post(
    "/users/{userId}/pin",
    status_code=status.HTTP_200_OK,
    responses={
        **COMMON_ERROR_RESPONSES,
        200: {"description": "PIN set successfully"},
        403: {"description": "Identity mismatch"},
        409: {"description": "PIN already set"},
    },
)
def create_user_pin(
    userId: UUID,
    payload: SetPinRequest,
    db: Session = Depends(get_db_session),
    _: None = Depends(require_current_user),
) -> dict[str, Any]:
    """Set a PIN for a user who currently has none.

    409 PIN_ALREADY_SET — user already has a PIN; use PUT to change.
    """
    try:
        return set_pin(db, userId, payload.newPin)
    except PinConflictError as exc:
        raise _map_pin_conflict(exc) from exc


# ── PUT /users/{userId}/pin (change) ──────────────────────────────────


@router.put(
    "/users/{userId}/pin",
    status_code=status.HTTP_200_OK,
    responses={
        **COMMON_ERROR_RESPONSES,
        200: {"description": "PIN changed successfully"},
        403: {"description": "Identity mismatch"},
        409: {"description": "PIN not set or mismatch"},
    },
)
def update_user_pin(
    userId: UUID,
    payload: ChangePinRequest,
    db: Session = Depends(get_db_session),
    _: None = Depends(require_current_user),
) -> dict[str, Any]:
    """Change the PIN for a user who currently has one.

    409 PIN_NOT_SET — user has no PIN; use POST to set.
    409 PIN_MISMATCH — currentPin is incorrect.
    """
    try:
        return change_pin(db, userId, payload.currentPin, payload.newPin)
    except PinConflictError as exc:
        raise _map_pin_conflict(exc) from exc


# ── DELETE /users/{userId}/pin (clear) ────────────────────────────────


@router.delete(
    "/users/{userId}/pin",
    status_code=status.HTTP_200_OK,
    responses={
        **COMMON_ERROR_RESPONSES,
        200: {"description": "PIN cleared successfully"},
        403: {"description": "Identity mismatch"},
        409: {"description": "PIN not set or mismatch"},
    },
)
def delete_user_pin(
    userId: UUID,
    payload: ClearPinRequest,
    db: Session = Depends(get_db_session),
    _: None = Depends(require_current_user),
) -> dict[str, Any]:
    """Clear the PIN for a user who currently has one.

    After clearing, the user can be recovered by name only.

    409 PIN_NOT_SET — user has no PIN to clear.
    409 PIN_MISMATCH — currentPin is incorrect.
    """
    try:
        return clear_pin(db, userId, payload.currentPin)
    except PinConflictError as exc:
        raise _map_pin_conflict(exc) from exc
