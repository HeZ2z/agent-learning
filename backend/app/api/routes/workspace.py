"""Learning workspace API: workspace projection and learning completion."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.error_codes import ErrorCode
from app.api.schemas import COMMON_ERROR_RESPONSES, WorkspaceResponse
from app.db.session import get_db_session
from app.services.workspace import (
    complete_learning,
    get_workspace,
)

router = APIRouter()


# ── Request / Response models ──


class LearningCompletionRequest(BaseModel):
    """Request body for confirming learning completion."""
    learning_path_node_id: UUID = Field(alias="learningPathNodeId")


# ── Endpoints ──


@router.get("/learning-sessions/{session_id}/workspace", response_model=WorkspaceResponse, responses=COMMON_ERROR_RESPONSES)
def read_workspace(
    session_id: UUID,
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Return the full workspace projection for the learning page.

    Includes session state, knowledge panel, resource panel, and derived action state.
    """
    try:
        return get_workspace(db, session_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)}) from exc


@router.post(
    "/learning-sessions/{session_id}/learning-completions",
    status_code=status.HTTP_201_CREATED,
    responses=COMMON_ERROR_RESPONSES,
)
def create_learning_completion(
    session_id: UUID,
    payload: LearningCompletionRequest,
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Mark the current learning node as completed (student-triggered).

    Does NOT introduce a new persisted session state.
    Records completion in orchestrator_context so the workspace can reflect
    that learning is complete.
    """
    try:
        return complete_learning(db, session_id, payload.learning_path_node_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)}) from exc
