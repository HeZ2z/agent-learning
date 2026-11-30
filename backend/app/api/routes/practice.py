"""Practice submission routes — submit, list, and retrieve practice results."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.error_codes import ErrorCode
from app.api.schemas import COMMON_ERROR_RESPONSES
from app.db.session import get_db_session
from app.api.routes.learning_sessions import get_resource_generation_service
from app.services.practice_config import PracticeConfigLoader, get_practice_config_loader
from app.services.resource_generation import ResourceGenerationService
from app.services.practice_runs import (
    PracticeItemNotFoundError,
    PracticeItemTypeMismatchError,
    PracticeRunNotAvailableError,
    PracticeRunValidationError,
    run_practice_examples,
)
from app.services.practice_submissions import (
    PracticeItemAnswer,
    PracticeSubmissionInput,
    PracticeSubmissionResult,
    PracticeValidationError,
    get_submission as _get_submission,
    list_submissions as _list_submissions,
    submit_practice as _submit_practice,
)

router = APIRouter()


# ── Request / Response models ───────────────────────────────────────


class PracticeItemAnswerRequest(BaseModel):
    """One item in a practice submission request."""

    item_id: str = Field(alias="itemId")
    type: str
    answers: list[dict[str, str]] | None = None
    code: str | None = None


class PracticeSubmissionRequest(BaseModel):
    """Practice submission payload from the student."""

    items: list[PracticeItemAnswerRequest]


class PracticeSubmissionView(BaseModel):
    """Single practice submission projection."""

    submission_id: str = Field(alias="submissionId")
    status: str
    total_score: int | None = Field(None, alias="totalScore")
    breakdown: list[dict[str, Any]] | None = None
    created_at: str | None = Field(None, alias="createdAt")


class PracticeSubmissionDetailView(BaseModel):
    """Detailed practice submission view with full results."""

    submission_id: str = Field(alias="submissionId")
    status: str
    total_score: int | None = Field(None, alias="totalScore")
    breakdown: list[dict[str, Any]] | None = None
    next_action: str | None = Field(None, alias="nextAction")
    next_action_target_node_id: str | None = Field(None, alias="nextActionTargetNodeId")


class PracticeSubmissionCreateResponse(BaseModel):
    """Response returned after creating a practice submission."""

    submission_id: str = Field(alias="submissionId")
    status: str
    total_score: int | None = Field(None, alias="totalScore")
    breakdown: list[dict[str, Any]] | None = None
    next_action: str = Field(alias="nextAction")
    next_action_target_node_id: str | None = Field(None, alias="nextActionTargetNodeId")
    session: dict[str, Any] | None = None


class PracticeSubmissionListResponse(BaseModel):
    """Paginated list of practice submissions."""

    items: list[PracticeSubmissionView]
    total: int
    page: int
    page_size: int = Field(alias="pageSize")
    pages: int


class PracticeQuestionView(BaseModel):
    """A single question in the practice view (student-facing, no correctAnswer)."""

    question_id: str = Field(alias="questionId")
    prompt: str
    options: list[dict[str, str]] | None = None


class PracticeItemView(BaseModel):
    """A single practice item in the practice view (read-only projection)."""

    id: str
    type: str
    max_score: int = Field(alias="maxScore")
    questions: list[PracticeQuestionView] | None = None  # for practice_quiz
    stub: str | None = None  # for code_case
    spec: dict[str, Any] | None = None  # for code_lab
    # New optional fields for code_lab
    prompt: str | None = None
    description: str | None = None
    language_options: list[str] | None = Field(None, alias="languageOptions")
    starter_code: str | None = Field(None, alias="starterCode")
    examples: list[dict[str, Any]] | None = None
    constraints: list[str] | None = None


class NodePracticeView(BaseModel):
    """Practice view for a path node — frontend read model."""

    node_id: str = Field(alias="nodeId")
    title: str
    items: list[PracticeItemView]
    passing_score: int = Field(alias="passingScore")


class PracticeRunRequest(BaseModel):
    """Request body for practice run."""
    practice_item_id: str = Field(alias="practiceItemId")
    code: str


class PracticeRunCaseResult(BaseModel):
    """A single case result in the practice run response."""
    name: str
    passed: bool
    actual: str
    expected: str
    explanation: str | None = None


class PracticeRunResponse(BaseModel):
    """Response after executing practice examples."""
    run_id: str = Field(alias="runId")
    status: str  # "passed" | "failed" | "rejected" | "judge_error"
    duration_ms: int = Field(alias="durationMs")
    stdout: str
    stderr: str | None = None
    message: str | None = None
    case_results: list[PracticeRunCaseResult] = Field(alias="caseResults")


# ── Routes ─────────────────────────────────────────────────────────


@router.get(
    "/learning-sessions/{session_id}/path-nodes/{node_id}/practice",
    status_code=status.HTTP_200_OK,
    response_model=NodePracticeView,
    responses=COMMON_ERROR_RESPONSES,
)
def get_node_practice(
    session_id: UUID,
    node_id: UUID,
    db: Session = Depends(get_db_session),
    practice_config_loader: PracticeConfigLoader = Depends(get_practice_config_loader),
) -> dict[str, Any]:
    """Return the practice definition for a path node.

    Returns the items (quiz, code_case, code_lab) and their configurations
    that the frontend should render and submit.
    """
    from app.services.course_fact_loader import get_course_fact_loader
    from app.services.practice_submissions import get_node_practice_view

    try:
        return get_node_practice_view(
            db, session_id, node_id,
            practice_config_loader=practice_config_loader,
            course_fact_loader=get_course_fact_loader(),
        )
    except LookupError as exc:
        msg = str(exc)
        if "session not found" in msg:
            error_code = ErrorCode.LEARNING_SESSION_NOT_FOUND
        elif "path node not found" in msg or "does not belong" in msg:
            error_code = ErrorCode.PATH_NODE_NOT_FOUND
        elif "practice config not found" in msg or "course fact" in msg:
            error_code = ErrorCode.INTERNAL_SERVER_ERROR
        else:
            error_code = ErrorCode.LEARNING_SESSION_NOT_FOUND
        raise HTTPException(status_code=404, detail={"error": error_code, "message": msg}) from exc


@router.post(
    "/learning-sessions/{session_id}/path-nodes/{node_id}/practice-submissions",
    status_code=status.HTTP_201_CREATED,
    response_model=PracticeSubmissionCreateResponse,
    responses=COMMON_ERROR_RESPONSES,
)
def create_practice_submission(
    session_id: UUID,
    node_id: UUID,
    payload: PracticeSubmissionRequest,
    db: Session = Depends(get_db_session),
    practice_config_loader: PracticeConfigLoader = Depends(get_practice_config_loader),
    resource_generation: ResourceGenerationService = Depends(get_resource_generation_service),
) -> dict[str, Any]:
    """Submit a practice attempt for a learning path node.

    Validates the submission against the course fact source practice config,
    grades synchronously, and returns the score breakdown with the next
    recommended learning action.
    """
    try:
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id=item.item_id,
                    type=item.type,
                    answers=item.answers,
                    code=item.code,
                )
                for item in payload.items
            ]
        )
        result: PracticeSubmissionResult = _submit_practice(
            db,
            session_id=session_id,
            node_id=node_id,
            input_data=input_data,
            practice_config_loader=practice_config_loader,
            resource_generation=resource_generation,
        )
    except PracticeValidationError as exc:
        _raise_http_from_validation_error(exc)

    return {
        "submissionId": str(result.submission_id),
        "status": result.status,
        "totalScore": result.total_score,
        "breakdown": result.breakdown,
        "nextAction": result.next_action,
        "nextActionTargetNodeId": result.next_action_target_node_id,
        "session": result.session,
    }


@router.get(
    "/learning-sessions/{session_id}/path-nodes/{node_id}/practice-submissions",
    response_model=PracticeSubmissionListResponse,
    responses=COMMON_ERROR_RESPONSES,
)
def list_practice_submissions(
    session_id: UUID,
    node_id: UUID,
    page: int = 1,
    page_size: int = 10,
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Return a paginated list of practice submissions for a path node."""
    # Clamp pagination
    page = max(1, page)
    page_size = max(1, min(50, page_size))

    submissions, total = _list_submissions(db, session_id, node_id, page, page_size)

    return {
        "items": [
            {
                "submissionId": str(s.id),
                "status": s.status,
                "totalScore": s.total_score,
                "breakdown": s.breakdown,
                "createdAt": (
                    s.created_at.isoformat() if s.created_at else None
                ),
            }
            for s in submissions
        ],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "pages": max(1, (total + page_size - 1) // page_size) if total > 0 else 0,
    }


@router.get(
    "/learning-sessions/{session_id}/path-nodes/{node_id}/practice-submissions/{submission_id}",
    response_model=PracticeSubmissionDetailView,
    responses=COMMON_ERROR_RESPONSES,
)
def get_practice_submission(
    session_id: UUID,
    node_id: UUID,
    submission_id: UUID,
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Return the detail of a single practice submission."""
    submission = _get_submission(db, submission_id)
    if submission is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.PRACTICE_SUBMISSION_NOT_FOUND,
                "message": "练习提交不存在。",
                "details": {"submissionId": str(submission_id)},
            },
        )
    if submission.learning_session_id != session_id:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.PRACTICE_SUBMISSION_NOT_FOUND,
                "message": "练习提交不属于当前学习会话。",
                "details": {"submissionId": str(submission_id)},
            },
        )
    if submission.learning_path_node_id != node_id:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.PRACTICE_SUBMISSION_NOT_FOUND,
                "message": "练习提交不属于当前节点。",
                "details": {"submissionId": str(submission_id)},
            },
        )

    return {
        "submissionId": str(submission.id),
        "status": submission.status,
        "totalScore": submission.total_score,
        "breakdown": submission.breakdown,
    }


@router.post(
    "/learning-sessions/{session_id}/path-nodes/{node_id}/practice-runs",
    status_code=status.HTTP_200_OK,
    response_model=PracticeRunResponse,
    responses=COMMON_ERROR_RESPONSES,
)
def create_practice_run(
    session_id: UUID,
    node_id: UUID,
    payload: PracticeRunRequest,
    db: Session = Depends(get_db_session),
    practice_config_loader: PracticeConfigLoader = Depends(get_practice_config_loader),
) -> dict[str, Any]:
    """Run practice examples for a code_lab item without side effects.

    Executes student code against the sample examples declared in practice.yaml
    and returns per-case pass/fail with actual vs expected output.
    This endpoint does NOT create a PracticeSubmission, update node status,
    or affect student profile.
    """
    from app.core.config import settings
    from app.services.course_fact_loader import get_course_fact_loader

    try:
        return run_practice_examples(
            db=db,
            session_id=session_id,
            node_id=node_id,
            practice_item_id=payload.practice_item_id,
            raw_code=payload.code,
            practice_config_loader=practice_config_loader,
            course_fact_loader=get_course_fact_loader(),
            piston_base_url=settings.piston_base_url,
            piston_timeout_seconds=settings.piston_timeout_seconds,
            piston_language_version=settings.piston_python_version,
        )
    except LookupError as exc:
        msg = str(exc)
        if "session not found" in msg:
            error_code = ErrorCode.LEARNING_SESSION_NOT_FOUND
        elif "path node not found" in msg or "does not belong" in msg:
            error_code = ErrorCode.PATH_NODE_NOT_FOUND
        elif "practice config not found" in msg or "course fact" in msg:
            error_code = ErrorCode.INTERNAL_SERVER_ERROR
        else:
            error_code = ErrorCode.LEARNING_SESSION_NOT_FOUND
        raise HTTPException(
            status_code=404, detail={"error": error_code, "message": msg}
        ) from exc
    except PracticeItemNotFoundError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "error": ErrorCode.PRACTICE_SUBMISSION_VALIDATION_FAILED,
                "message": str(exc),
            },
        ) from exc
    except PracticeItemTypeMismatchError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "error": ErrorCode.PRACTICE_ITEM_TYPE_MISMATCH,
                "message": str(exc),
            },
        ) from exc
    except PracticeRunNotAvailableError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "error": ErrorCode.PRACTICE_RUN_NOT_AVAILABLE,
                "message": str(exc),
            },
        ) from exc
    except PracticeRunValidationError as exc:
        msg = str(exc)
        if "locked" in msg.lower():
            raise HTTPException(
                status_code=409,
                detail={
                    "error": ErrorCode.PATH_NODE_LOCKED,
                    "message": msg,
                },
            ) from exc
        raise HTTPException(
            status_code=422,
            detail={
                "error": ErrorCode.PRACTICE_SUBMISSION_VALIDATION_FAILED,
                "message": msg,
            },
        ) from exc


# ── Error mapping ──────────────────────────────────────────────────


def _raise_http_from_validation_error(exc: PracticeValidationError) -> None:
    """Map a ``PracticeValidationError`` to the appropriate HTTP exception."""
    status_map = {
        "LEARNING_SESSION_NOT_FOUND": 404,
        "PATH_NODE_NOT_FOUND": 404,
        "PATH_NODE_LOCKED": 409,
        "PRACTICE_SUBMISSION_VALIDATION_FAILED": 422,
        "PRACTICE_ITEM_TYPE_MISMATCH": 422,
    }
    http_status = status_map.get(exc.error, 422)
    raise HTTPException(
        status_code=http_status,
        detail={
            "error": exc.error,
            "message": exc.message,
            "details": exc.details,
        },
    ) from exc
