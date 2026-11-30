"""Shared API error envelope and exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.error_codes import ErrorCode
from app.api.schemas import ErrorResponse
from app.services.code_lab import CodeLabSubmissionValidationError
from app.services.learning_sessions import ProfilingSubmissionValidationError
from app.services.llm_profile_analysis import LLMProfileAnalysisError
from app.services.node_conversations import ConversationUnavailableError


def error_body(error: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return ErrorResponse(
        error=error,
        message=message,
        details=details or {},
    ).model_dump(mode="json")


def error_response(
    *,
    status_code: int,
    error: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=error_body(error, message, details),
    )


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail
    status_code = exc.status_code

    # ── Framework-level routing errors (Starlette router default 404/405) ──
    # Starlette's router raises HTTPException(status_code=404) or HTTPException(status_code=405)
    # with default string detail "Not Found" / "Method Not Allowed".
    if status_code in (404, 405) and isinstance(detail, str) and detail in ("Not Found", "Method Not Allowed"):
        error_code = ErrorCode.API_PATH_NOT_FOUND if status_code == 404 else ErrorCode.METHOD_NOT_ALLOWED
        return error_response(
            status_code=status_code,
            error=error_code,
            message=detail,
            details={},
        )

    # ── Resource-level errors from route handlers ──
    if isinstance(detail, dict):
        error = str(detail.get("error") or _default_error(status_code))
        message = str(detail.get("message") or error)
        raw_details = detail.get("details")
        details = raw_details if isinstance(raw_details, dict) else {}
    else:
        error = _default_error(status_code)
        message = str(detail)
        details = {}

    return error_response(
        status_code=status_code,
        error=error,
        message=message,
        details=details,
    )


async def request_validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    return error_response(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        error=ErrorCode.REQUEST_VALIDATION_FAILED,
        message="请求参数不符合 API 契约。",
        details={"violations": exc.errors()},
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    return error_response(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        error=ErrorCode.INTERNAL_SERVER_ERROR,
        message="后端服务处理请求失败。",
        details={},
    )


async def profiling_submission_validation_handler(request: Request, exc: ProfilingSubmissionValidationError) -> JSONResponse:
    body = exc.to_response_body()
    raw_details = body.get("details")
    details = raw_details if isinstance(raw_details, dict) else {}
    raw_error = body.get("error")
    error_code = raw_error if raw_error in ErrorCode.__members__.values() else ErrorCode.PROFILING_SUBMISSION_VALIDATION_FAILED
    return error_response(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, error=error_code, message=str(body.get("message") or exc), details=details)


async def code_lab_submission_validation_handler(request: Request, exc: CodeLabSubmissionValidationError) -> JSONResponse:
    body = exc.to_response_body()
    raw_details = body.get("details")
    details = raw_details if isinstance(raw_details, dict) else {}
    attempt_id = body.get("attemptId")
    if attempt_id is not None:
        details["attemptId"] = str(attempt_id)
    message = str(body.get("message") or exc)
    return error_response(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, error=ErrorCode.CODE_LAB_SUBMISSION_VALIDATION_FAILED, message=message, details=details)


async def profile_analysis_unavailable_handler(request: Request, exc: LLMProfileAnalysisError) -> JSONResponse:
    return error_response(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, error=ErrorCode.PROFILE_ANALYSIS_UNAVAILABLE, message=str(exc), details={})


async def conversation_unavailable_handler(request: Request, exc: ConversationUnavailableError) -> JSONResponse:
    return error_response(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, error=ErrorCode.CONVERSATION_UNAVAILABLE, message=str(exc), details={})


def _default_error(status_code: int) -> str:
    return {
        400: "BAD_REQUEST",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: ErrorCode.LEARNING_SESSION_NOT_FOUND,
        409: ErrorCode.PROFILING_ALREADY_COMPLETED,
        422: ErrorCode.REQUEST_VALIDATION_FAILED,
        500: ErrorCode.INTERNAL_SERVER_ERROR,
    }.get(status_code, f"HTTP_{status_code}")
