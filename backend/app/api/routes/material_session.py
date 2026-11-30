"""Material session API: learning-session-scoped material study endpoints."""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.error_codes import ErrorCode
from app.db.session import get_db_session
from app.models.runtime import LearningSession, Material
from app.services.backflow_signal import (
    BackflowSignalService,
    SignalNoLongerAvailableError,
)
from app.services.llm_client_factory import build_llm_client
from app.services.llm_profile_analysis import LLMClient
from app.services.material_library import MaterialNotFoundError, MaterialNotOwnedError
from app.services.material_session import MaterialSessionConflictError, MaterialSessionService
from app.services.material_study_agent import (
    MaterialStudyAgentService,
    MaterialStudyConflictError,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/learning-sessions/{session_id}/material-session",
    tags=["material-session"],
)


class ActivateMaterialRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    material_id: UUID = Field(alias="materialId")


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1)


class SuggestedPromptsRead(BaseModel):
    prompts: list[str]


class LocalResourceRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    resource_type: str = Field(default="summary_card", alias="resourceType")


_COMMON_ERROR_RESPONSES: dict[int, dict[str, object]] = {
    404: {"description": "Resource not found"},
    409: {"description": "Conflict"},
    422: {"description": "Validation failed"},
}


def _get_session_service() -> MaterialSessionService:
    return MaterialSessionService()


def _get_agent_service() -> MaterialStudyAgentService:
    return MaterialStudyAgentService()


def _get_signal_service() -> BackflowSignalService:
    return BackflowSignalService()


def _get_llm_client() -> LLMClient | None:
    """Build the configured LLM client for material-study content generation.

    Delegates to :func:`build_llm_client`: ``openai`` returns ``None`` when no
    API key is configured, while ``pi`` returns a runtime-backed client and
    lets content generation fall back on runtime failures.
    """
    return build_llm_client()


def _infer_module_from_material(material) -> str | None:
    """Try to map material title and leading segment text to a fixed MainPathModule value."""
    MODULE_KEYWORDS = {
        "linear_list": ["线性表", "顺序表", "链表", "线性"],
        "stack_queue": ["栈", "队列", "堆栈"],
        "string": ["字符串", "KMP", "模式匹配", "串"],
        "tree_binary_tree": ["树", "二叉树", "遍历", "递归", "前序", "中序", "后序"],
        "sort": ["排序", "冒泡", "快排", "归并", "堆排", "插入", "选择"],
    }
    title = (material.title + " ").lower()
    for module, keywords in MODULE_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in title:
                return module
    # Title didn't match — try first few segment texts
    try:
        segments = material.segments
        if segments:
            sample = " ".join(s.text for s in sorted(segments, key=lambda s: s.segment_index)[:3]).lower()
            for module, keywords in MODULE_KEYWORDS.items():
                for kw in keywords:
                    if kw.lower() in sample:
                        return module
    except Exception:
        pass
    return None


@router.get("", responses=_COMMON_ERROR_RESPONSES)
def get_material_session_view(
    session_id: UUID,
    db: Session = Depends(get_db_session),
    service: MaterialSessionService = Depends(_get_session_service),
) -> dict[str, object]:
    """Return the current material session projection."""
    try:
        return service.get_view(db, session_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc


@router.post("/activate", status_code=status.HTTP_200_OK, responses=_COMMON_ERROR_RESPONSES)
def activate_material(
    session_id: UUID,
    payload: ActivateMaterialRequest,
    db: Session = Depends(get_db_session),
    service: MaterialSessionService = Depends(_get_session_service),
) -> dict[str, object]:
    """Activate a material in the learning session."""
    try:
        return service.activate(db, session_id, payload.material_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc
    except MaterialNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.MATERIAL_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc
    except MaterialNotOwnedError as exc:
        raise HTTPException(
            status_code=403,
            detail={
                "error": ErrorCode.MATERIAL_NOT_OWNED_BY_STUDENT,
                "message": str(exc),
            },
        ) from exc


@router.post("/close", status_code=status.HTTP_200_OK, responses=_COMMON_ERROR_RESPONSES)
def close_material_session(
    session_id: UUID,
    db: Session = Depends(get_db_session),
    service: MaterialSessionService = Depends(_get_session_service),
) -> dict[str, object]:
    """Close the current material session."""
    try:
        return service.close(db, session_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc


@router.post("/questions", status_code=status.HTTP_200_OK, responses=_COMMON_ERROR_RESPONSES)
def ask_question(
    session_id: UUID,
    payload: QuestionRequest,
    db: Session = Depends(get_db_session),
    agent: MaterialStudyAgentService = Depends(_get_agent_service),
    signal_service: BackflowSignalService = Depends(_get_signal_service),
    llm_client: LLMClient | None = Depends(_get_llm_client),
) -> dict[str, object]:
    """Ask a question about the active material."""
    try:
        result = agent.answer_question(
            db, session_id, payload.question, llm_client=llm_client
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc
    except MaterialStudyConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": ErrorCode.NO_MATERIAL_ACTIVATED,
                "message": str(exc),
            },
        ) from exc

    # After successful QA, trigger backflow signal candidate generation
    if result.get("answerStatus") == "answered":
        try:
            session = db.get(LearningSession, session_id)
            if session and session.active_material_id:
                material = db.get(Material, session.active_material_id)
                if material:
                    inferred_module = _infer_module_from_material(material)
                    if inferred_module is not None:
                        signal_service.update_counters(
                            db, session_id, "suspected_weak_module", inferred_module,
                        )
                        signal_service.check_thresholds_and_create_candidates(
                            db, session_id,
                        )
        except Exception:
            logger.warning("Failed to update backflow signals after QA", exc_info=True)

    return result


@router.get("/suggested-prompts", response_model=SuggestedPromptsRead, responses=_COMMON_ERROR_RESPONSES)
def get_suggested_prompts(
    session_id: UUID,
    db: Session = Depends(get_db_session),
    agent: MaterialStudyAgentService = Depends(_get_agent_service),
    llm_client: LLMClient | None = Depends(_get_llm_client),
) -> SuggestedPromptsRead:
    """Generate material-scoped suggested questions for the active material."""
    try:
        result = agent.generate_suggested_prompts(
            db, session_id, llm_client=llm_client,
        )
        return SuggestedPromptsRead(prompts=list(result.get("prompts", [])))
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc
    except MaterialStudyConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": ErrorCode.NO_MATERIAL_ACTIVATED,
                "message": str(exc),
            },
        ) from exc


@router.post("/summary", status_code=status.HTTP_200_OK, responses=_COMMON_ERROR_RESPONSES)
def generate_summary(
    session_id: UUID,
    db: Session = Depends(get_db_session),
    agent: MaterialStudyAgentService = Depends(_get_agent_service),
    llm_client: LLMClient | None = Depends(_get_llm_client),
) -> dict[str, object]:
    """Generate or regenerate a summary of the active material."""
    try:
        return agent.generate_summary(db, session_id, llm_client=llm_client)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc
    except MaterialStudyConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": ErrorCode.NO_MATERIAL_ACTIVATED,
                "message": str(exc),
            },
        ) from exc


@router.post("/local-resources", status_code=status.HTTP_200_OK, responses=_COMMON_ERROR_RESPONSES)
def generate_local_resource(
    session_id: UUID,
    payload: LocalResourceRequest,
    db: Session = Depends(get_db_session),
    agent: MaterialStudyAgentService = Depends(_get_agent_service),
    signal_service: BackflowSignalService = Depends(_get_signal_service),
    llm_client: LLMClient | None = Depends(_get_llm_client),
) -> dict[str, object]:
    """Generate a local resource for the active material."""
    try:
        result = agent.generate_local_resource(
            db, session_id, payload.resource_type, llm_client=llm_client,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc
    except MaterialStudyConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": ErrorCode.NO_MATERIAL_ACTIVATED,
                "message": str(exc),
            },
        ) from exc

    # After successful generation, trigger backflow signal candidate generation
    try:
        signal_service.update_counters(
            db, session_id, "resource_preference", payload.resource_type,
        )
        signal_service.check_thresholds_and_create_candidates(db, session_id)
    except Exception:
        logger.warning("Failed to update backflow signals after local resource generation", exc_info=True)

    return result


@router.get("/backflow-signals", responses=_COMMON_ERROR_RESPONSES)
def list_backflow_signals(
    session_id: UUID,
    db: Session = Depends(get_db_session),
    signal_service: BackflowSignalService = Depends(_get_signal_service),
) -> dict[str, list[dict[str, object]]]:
    """List candidate backflow signals for the current session."""
    try:
        candidates = signal_service.get_candidates(db, session_id)
        return {"candidates": candidates}
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc


@router.post(
    "/backflow-signals/{signal_id}/confirm",
    status_code=status.HTTP_200_OK,
    responses=_COMMON_ERROR_RESPONSES,
)
def confirm_backflow_signal(
    session_id: UUID,
    signal_id: str,
    db: Session = Depends(get_db_session),
    signal_service: BackflowSignalService = Depends(_get_signal_service),
) -> dict[str, object]:
    """Confirm a candidate backflow signal."""
    try:
        session = db.get(LearningSession, session_id)
        material_id = session.active_material_id if session else None
        return signal_service.confirm(db, session_id, signal_id, material_id=material_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.LEARNING_SESSION_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc
    except SignalNoLongerAvailableError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.SIGNAL_NO_LONGER_AVAILABLE,
                "message": str(exc),
            },
        ) from exc
