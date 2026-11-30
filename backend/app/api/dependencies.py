"""Shared FastAPI dependencies."""

from uuid import UUID

from fastapi import Header, HTTPException, Request, status

from app.api.error_codes import ErrorCode


def require_current_user(
    request: Request,
    x_current_user_id: str = Header(..., alias="X-Current-User-Id"),
) -> None:
    """Verify that the X-Current-User-Id header matches the path userId.

    All /users/{userId} endpoints use this to enforce the 1.0 minimal
    consistency check: the browser claiming to be a user must match
    the user resource it is accessing. Not a full auth mechanism —
    just prevents accidental cross-user requests.

    Raises 403 USER_IDENTITY_MISMATCH on mismatch or invalid header.
    """
    path_user_id_str = request.path_params.get("userId")
    if path_user_id_str is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": ErrorCode.USER_IDENTITY_MISMATCH,
                "message": "无法从请求路径获取用户标识。",
            },
        )

    if not x_current_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": ErrorCode.USER_IDENTITY_MISMATCH,
                "message": "缺少当前身份标识请求头。",
            },
        )

    try:
        path_user_id = UUID(path_user_id_str)
        header_id = UUID(x_current_user_id)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": ErrorCode.USER_IDENTITY_MISMATCH,
                "message": "当前身份标识格式无效。",
            },
        )

    if header_id != path_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": ErrorCode.USER_IDENTITY_MISMATCH,
                "message": "当前身份与请求资源不一致。",
            },
        )
