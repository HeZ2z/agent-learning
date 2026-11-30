"""Learning session and code-lab resource APIs."""

import uuid
from enum import StrEnum
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.error_codes import ErrorCode
from app.api.schemas import (
    CodeLabSubmissionView,
    COMMON_ERROR_RESPONSES,
    DiagnosisQuestionsResponse,
    LearningSessionView,
    OpenPathNodeResponse,
    TaskView,
)
from app.core.config import settings
from app.db.session import get_db_session
from app.models.runtime import AsyncTask, CodeLabSubmission
from app.services.code_lab import (
    CodeLabConflictError,
    CodeLabJudgeAdapter,
    PistonJudgeAdapter,
    submit_code_lab,
)
from app.services.diagnosis import (
    DiagnosisService,
    RuleBasedDiagnosisService,
)
from app.services.learning_sessions import (
    DiagnosisSubmissionInput,
    LearningSessionConflictError,
    NodeFeedbackInput,
    ResourceFeedbackInput,
    complete_resource,
    get_learning_session_view,
    open_path_node,
    select_and_persist_diagnosis_questions,
    submit_diagnosis,
    submit_node_feedback,
    submit_profiling,
    ProfilingSubmissionInput,
    _create_session as _svc_create_session,
)
import logging

from app.services.llm_client_factory import build_llm_client
from app.services.llm_profile_analysis import (
    LLMProfileAnalysisService,
    OpenAILLMClient,
)
from app.services.path_planning import (
    PathPlanningService,
    RuleBasedPathPlanningService,
)
from app.services.profile_analysis import (
    ProfileAnalysisService,
    RuleBasedProfileAnalysisService,
)
from app.services.resource_generation import (
    LLMResourceGenerationService,
    ResourceGenerationService,
    StaticResourceGenerationService,
)

logger = logging.getLogger(__name__)

router = APIRouter()


class CreateLearningSessionRequest(BaseModel):
    """Create request for the v0.1 starter learning session."""

    student_id: str = Field(alias="studentId", min_length=1, max_length=128)


class CodeLabSubmissionRequest(BaseModel):
    """Create request for a code-lab submission resource."""

    resource_item_id: UUID = Field(alias="resourceItemId")
    raw_code: str = Field(alias="rawCode", min_length=1)


class ResourceFeedbackItem(BaseModel):
    resource_item_id: UUID = Field(alias="resourceItemId")
    usefulness: str | None = Field(None, max_length=64)
    perceived_difficulty: str | None = Field(None, max_length=64, alias="perceivedDifficulty")
    quality_issues: list[str] = Field(default_factory=list, alias="qualityIssues")
    comment: str = ""


class NodeFeedbackRequest(BaseModel):
    learning_path_node_id: UUID = Field(alias="learningPathNodeId")
    self_assessed_mastery: str = Field(min_length=1, max_length=64, alias="selfAssessedMastery")
    help_request: str | None = Field(None, max_length=255, alias="helpRequest")
    time_spent_seconds: int | None = Field(None, alias="timeSpentSeconds")
    resource_completion: dict[str, object] = Field(default_factory=dict, alias="resourceCompletion")
    resource_feedback: list[ResourceFeedbackItem] = Field(default_factory=list, alias="resourceFeedback")


# ── Profiling enums ──

class MainPathModule(StrEnum):
    LINEAR_LIST = "linear_list"
    STACK_QUEUE = "stack_queue"
    STRING = "string"
    TREE_BINARY_TREE = "tree_binary_tree"
    SORTING = "sorting"


class StuckPointType(StrEnum):
    CODE_IMPLEMENTATION = "code_implementation"
    RECURSION_UNDERSTANDING = "recursion_understanding"
    STEP_DERIVATION = "step_derivation"


class PreferredResourceType(StrEnum):
    PERSONALIZED_NOTE = "personalized_note"
    KNOWLEDGE_CARD = "knowledge_card"
    PRACTICE_QUIZ = "practice_quiz"
    CODE_LAB = "code_lab"


# ── Profiling request models ──

class ProfilingGoal(BaseModel):
    exam: str = Field("408", max_length=32)
    target_stage: str = Field("data_structure_review", alias="targetStage", max_length=64)
    target_date: str | None = Field(None, alias="targetDate", max_length=32)


class ProfilingSelfAssessment(BaseModel):
    weak_modules: list[MainPathModule] = Field(alias="weakModules", min_length=1)
    comfortable_modules: list[MainPathModule] = Field(default_factory=list, alias="comfortableModules")
    stuck_point_types: list[StuckPointType] = Field(default_factory=list, alias="stuckPointTypes")


class ProfilingPreferences(BaseModel):
    preferred_resource_types: list[PreferredResourceType] = Field(
        default_factory=list,
        alias="preferredResourceTypes",
    )
    pace: str = Field("normal", max_length=32)
    explanation_style: str = Field("step_by_step", alias="explanationStyle", max_length=64)


class ProfilingConstraints(BaseModel):
    daily_minutes: int | None = Field(None, alias="dailyMinutes", ge=0, le=600)


class ProfilingSubmissionRequest(BaseModel):
    goal: ProfilingGoal
    self_assessment: ProfilingSelfAssessment = Field(alias="selfAssessment")
    preferences: ProfilingPreferences = Field(default_factory=ProfilingPreferences)
    constraints: ProfilingConstraints = Field(default_factory=ProfilingConstraints)
    notes: str = Field("", max_length=1000)


class DiagnosisSubmissionRequest(BaseModel):
    answers: dict[str, str] = Field(min_length=1)


def _node_feedback_input(payload: NodeFeedbackRequest) -> NodeFeedbackInput:
    """Map route-layer Pydantic model to service-layer dataclass."""
    return NodeFeedbackInput(
        learning_path_node_id=payload.learning_path_node_id,
        self_assessed_mastery=payload.self_assessed_mastery,
        help_request=payload.help_request,
        time_spent_seconds=payload.time_spent_seconds,
        resource_completion=dict(payload.resource_completion),
        resource_feedback=[
            ResourceFeedbackInput(
                resource_item_id=item.resource_item_id,
                usefulness=item.usefulness,
                perceived_difficulty=item.perceived_difficulty,
                quality_issues=list(item.quality_issues),
                comment=item.comment,
            )
            for item in payload.resource_feedback
        ],
    )


def _profiling_submission_input(payload: ProfilingSubmissionRequest) -> ProfilingSubmissionInput:
    """Map route-layer Pydantic model to service-layer dataclass."""
    data = payload.model_dump(mode="json", by_alias=True)
    return ProfilingSubmissionInput(
        goal=data["goal"],
        self_assessment=data["selfAssessment"],
        preferences=data["preferences"],
        constraints=data["constraints"],
        notes=data["notes"],
    )


def get_judge_adapter() -> CodeLabJudgeAdapter:
    """Build the configured isolated judge adapter."""
    return PistonJudgeAdapter(
        base_url=settings.piston_base_url,
        timeout_seconds=settings.piston_timeout_seconds,
        language_version=settings.piston_python_version,
    )


def get_profile_analysis_service() -> ProfileAnalysisService:
    provider = settings.profile_analysis_provider
    strict = provider == "llm_strict"

    return LLMProfileAnalysisService(
        fallback_service=RuleBasedProfileAnalysisService(),
        strict=strict,
        llm_client=build_llm_client(),
    )


def get_resource_generation_service() -> ResourceGenerationService:
    provider = settings.resource_generation_provider

    if provider == "static":
        return StaticResourceGenerationService()

    llm_client = None
    if settings.llm_api_key:
        try:
            llm_client = OpenAILLMClient(
                api_key=settings.llm_api_key,
                model=settings.llm_model,
                base_url=settings.llm_base_url,
            )
        except ValueError as exc:
            logger.warning("LLM client init failed for resource generation: %s", exc)

    if llm_client is None:
        logger.warning(
            "LLM client not available, falling back to static resource generation"
        )
        return StaticResourceGenerationService()

    return LLMResourceGenerationService(
        llm_client=llm_client,
        fallback_service=StaticResourceGenerationService(),
    )


def get_diagnosis_service() -> DiagnosisService:
    return RuleBasedDiagnosisService()


def get_path_planning_service() -> PathPlanningService:
    return RuleBasedPathPlanningService()


@router.post("/learning-sessions", status_code=status.HTTP_201_CREATED, response_model=LearningSessionView)
def create_learning_session(
        payload: CreateLearningSessionRequest,
        response: Response,
        db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Create a new learning session in IDLE state.

    The session starts with no profile, path, or learning pack.
    The next action recommends profiling to create the initial student profile.
    """
    try:
        new_session = _svc_create_session(db, payload.student_id)
    except LearningSessionConflictError as exc:
        code = exc.error_code if exc.error_code else ErrorCode.PROFILING_ALREADY_COMPLETED
        raise HTTPException(status_code=409, detail={"error": code, "message": str(exc)}) from exc
    response.headers["Location"] = (
        f"{settings.api_v1_prefix}/learning-sessions/{new_session.id}"
    )
    view = get_learning_session_view(db, new_session.id)
    if view is None:
        raise HTTPException(status_code=500, detail="created learning session cannot be loaded")
    return view


@router.post(
    "/learning-sessions/{session_id}/profiling-submissions",
    status_code=status.HTTP_201_CREATED,
    response_model=None,
    responses=COMMON_ERROR_RESPONSES,
)
def create_profiling_submission(
        session_id: UUID,
        payload: ProfilingSubmissionRequest,
        db: Session = Depends(get_db_session),
        profile_analysis: ProfileAnalysisService = Depends(get_profile_analysis_service),
) -> dict[str, object]:
    """Submit profiling evidence and create initial student profile.

    The session transitions to DIAGNOSING; path/pack are deferred until
    diagnosis is completed.
    """
    try:
        return submit_profiling(
            db, session_id, _profiling_submission_input(payload), profile_analysis,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)}) from exc
    except LearningSessionConflictError as exc:
        raise HTTPException(status_code=409, detail={"error": ErrorCode.PROFILING_ALREADY_COMPLETED, "message": str(exc)}) from exc


@router.get(
    "/learning-sessions/{session_id}/diagnosis-questions",
    response_model=DiagnosisQuestionsResponse,
    responses=COMMON_ERROR_RESPONSES,
)
def read_diagnosis_questions(
        session_id: UUID,
        db: Session = Depends(get_db_session),
        diagnosis_service: DiagnosisService = Depends(get_diagnosis_service),
) -> dict[str, list[dict[str, object]]]:
    """Return diagnosis questions selected from the semi-fixed question bank.

    The selected question IDs are persisted to diagnosis_context for stability:
    the POST endpoint evaluates the same set of questions.
    """
    try:
        questions = select_and_persist_diagnosis_questions(db, session_id, diagnosis_service)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)}) from exc
    except LearningSessionConflictError as exc:
        raise HTTPException(status_code=409, detail={"error": ErrorCode.DIAGNOSIS_NOT_AVAILABLE, "message": str(exc)}) from exc
    return {"questions": questions}


@router.post(
    "/learning-sessions/{session_id}/diagnosis-submissions",
    status_code=status.HTTP_201_CREATED,
    response_model=None,
    responses=COMMON_ERROR_RESPONSES,
)
def create_diagnosis_submission(
        session_id: UUID,
        payload: DiagnosisSubmissionRequest,
        db: Session = Depends(get_db_session),
        diagnosis_service: DiagnosisService = Depends(get_diagnosis_service),
        path_planning: PathPlanningService = Depends(get_path_planning_service),
        resource_generation: ResourceGenerationService = Depends(get_resource_generation_service),
) -> dict[str, object]:
    """Submit diagnosis answers.

    Synchronously completes: DiagnosticReport → StudentProfile(v2) →
    PathPlanning → LearningPath → LearningPack.
    Returns nextAction=submit_code_lab.
    """
    try:
        return submit_diagnosis(
            db,
            session_id,
            DiagnosisSubmissionInput(
                selected_question_ids=[],  # derived from persisted diagnosis_context
                answers=payload.answers,
            ),
            diagnosis_service,
            path_planning,
            resource_generation,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)}) from exc
    except LearningSessionConflictError as exc:
        raise HTTPException(status_code=409, detail={"error": ErrorCode.DIAGNOSIS_ALREADY_COMPLETED, "message": str(exc)}) from exc


@router.get("/learning-sessions/{session_id}", response_model=LearningSessionView, responses=COMMON_ERROR_RESPONSES)
def get_learning_session(
        session_id: UUID,
        db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Return the public LearningSessionView projection."""
    view = get_learning_session_view(db, session_id)
    if view is None:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": "learning session not found"})
    return view


@router.post(
    "/learning-sessions/{session_id}/code-lab-submissions",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=None,
    responses=COMMON_ERROR_RESPONSES,
)
def create_code_lab_submission(
        session_id: UUID,
        payload: CodeLabSubmissionRequest,
        db: Session = Depends(get_db_session),
        judge_adapter: CodeLabJudgeAdapter = Depends(get_judge_adapter),
) -> dict[str, str]:
    """Create a code-lab submission and return its async task pointer."""
    try:
        submission, task = submit_code_lab(
            db,
            session_id=session_id,
            resource_item_id=payload.resource_item_id,
            raw_code=payload.raw_code,
            judge_adapter=judge_adapter,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)}) from exc
    except CodeLabConflictError as exc:
        raise HTTPException(status_code=409, detail={"error": ErrorCode.CODE_LAB_SUBMISSION_NOT_AVAILABLE, "message": str(exc)}) from exc

    return {
        "submissionId": str(submission.id),
        "taskId": str(task.id),
        "status": task.status.value,
    }


@router.post(
    "/learning-sessions/{session_id}/resources/{resource_item_id}/complete",
    status_code=status.HTTP_200_OK,
    responses=COMMON_ERROR_RESPONSES,
)
def complete_resource_item(
        session_id: UUID,
        resource_item_id: UUID,
        db: Session = Depends(get_db_session),
) -> dict[str, str]:
    """Mark a non-code_lab resource item as completed."""
    try:
        result = complete_resource(db, session_id, resource_item_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)}) from exc
    except LearningSessionConflictError as exc:
        raise HTTPException(status_code=409, detail={"error": ErrorCode.CODE_LAB_SUBMISSION_NOT_AVAILABLE, "message": str(exc)}) from exc
    return {"status": result}


@router.post(
    "/learning-sessions/{session_id}/node-feedback",
    status_code=status.HTTP_201_CREATED,
    responses=COMMON_ERROR_RESPONSES,
)
def create_node_feedback(
        session_id: UUID,
        payload: NodeFeedbackRequest,
        db: Session = Depends(get_db_session),
) -> dict[str, object]:
    """Submit node feedback with bundled resource feedback and trigger profile update."""
    try:
        return submit_node_feedback(db, session_id, _node_feedback_input(payload))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)}) from exc
    except LearningSessionConflictError as exc:
        raise HTTPException(status_code=409, detail={"error": ErrorCode.NODE_FEEDBACK_NOT_AVAILABLE, "message": str(exc)}) from exc


@router.post(
    "/learning-sessions/{session_id}/path-nodes/{node_id}/open",
    status_code=status.HTTP_200_OK,
    response_model=OpenPathNodeResponse,
    responses=COMMON_ERROR_RESPONSES,
)
def open_learning_path_node(
        session_id: UUID,
        node_id: UUID,
        db: Session = Depends(get_db_session),
        resource_generation: ResourceGenerationService = Depends(get_resource_generation_service),
) -> dict[str, Any]:
    """Open a path node for learning.

    Transitions the node based on current status:
    - available -> in_progress
    - skipped -> in_progress + review_backfill
    - in_progress -> idempotent
    - completed -> review (no change)
    - locked -> 409 PATH_NODE_LOCKED
    """
    try:
        return open_path_node(db, session_id, node_id, resource_generation)
    except LookupError as exc:
        msg = str(exc)
        if "learning session not found" in msg:
            error_code = ErrorCode.LEARNING_SESSION_NOT_FOUND
        elif "path node not found" in msg or "does not belong" in msg:
            error_code = ErrorCode.PATH_NODE_NOT_FOUND
        else:
            error_code = ErrorCode.LEARNING_SESSION_NOT_FOUND
        raise HTTPException(status_code=404, detail={"error": error_code, "message": msg}) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail={"error": ErrorCode.PATH_NODE_LOCKED, "message": str(exc)},
        ) from exc


@router.get("/tasks/{task_id}", response_model=TaskView, responses=COMMON_ERROR_RESPONSES)
def get_task(
        task_id: UUID,
        db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Return the async task lifecycle and minimal result pointer."""
    task = db.get(AsyncTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.TASK_NOT_FOUND, "message": "task not found"})
    body: dict[str, Any] = {
        "taskId": str(task.id),
        "kind": task.kind.value,
        "status": task.status.value,
        "stage": task.stage,
        "message": task.message,
    }
    if task.result is not None:
        body["result"] = task.result
    if task.error:
        body["error"] = task.error
    return body


@router.get("/code-lab-submissions/{submission_id}", response_model=CodeLabSubmissionView, responses=COMMON_ERROR_RESPONSES)
def get_code_lab_submission(
        submission_id: UUID,
        db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Return the canonical persisted code-lab judge result."""
    submission = db.get(CodeLabSubmission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.CODE_LAB_SUBMISSION_NOT_FOUND, "message": "code-lab submission not found"})
    body: dict[str, Any] = {
        "submissionId": str(submission.id),
        "status": submission.status.value,
        "passed": submission.passed,
        "failedCases": submission.failed_cases,
        "errorModeTags": submission.error_mode_tags,
        "styleHints": submission.style_hints,
        "sourceRefs": submission.source_refs,
    }
    if submission.judge_error:
        body["judgeError"] = submission.judge_error
    return body
