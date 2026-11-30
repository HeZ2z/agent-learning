"""Node-scoped learning page conversation history."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.error_codes import ErrorCode
from app.api.schemas import COMMON_ERROR_RESPONSES
from app.api.schemas_agent_runtime import NodeConversationRead
from app.db.session import get_db_session
from app.services.node_conversations import (
    create_conversation_turn,
    generate_suggested_prompts,
    get_conversation_turn,
    get_node_conversation_view,
    iter_conversation_turn_events,
    stop_conversation_turn,
)


router = APIRouter(
    prefix="/learning-sessions/{session_id}/path-nodes/{node_id}/conversation",
    tags=["node-conversation"],
)


class ConversationTurnRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class SuggestedPromptsRead(BaseModel):
    prompts: list[str]


@router.get("", response_model=NodeConversationRead, responses=COMMON_ERROR_RESPONSES)
def get_node_conversation(
    session_id: UUID,
    node_id: UUID,
    db: Session = Depends(get_db_session),
) -> NodeConversationRead:
    try:
        return NodeConversationRead.model_validate(
            get_node_conversation_view(db, session_id, node_id)
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)},
        ) from exc


@router.get("/suggested-prompts", response_model=SuggestedPromptsRead, responses=COMMON_ERROR_RESPONSES)
def get_node_conversation_suggested_prompts(
    session_id: UUID,
    node_id: UUID,
    db: Session = Depends(get_db_session),
) -> SuggestedPromptsRead:
    try:
        return SuggestedPromptsRead(
            prompts=generate_suggested_prompts(db, session_id, node_id)
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)},
        ) from exc


@router.post("/turns", status_code=status.HTTP_201_CREATED, responses=COMMON_ERROR_RESPONSES)
def create_node_conversation_turn(
    session_id: UUID,
    node_id: UUID,
    payload: ConversationTurnRequest,
    db: Session = Depends(get_db_session),
) -> dict[str, str]:
    try:
        return create_conversation_turn(db, session_id, node_id, payload.message)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)},
        ) from exc


@router.get("/turns/{turn_id}/events", responses=COMMON_ERROR_RESPONSES)
def stream_node_conversation_turn_events(
    session_id: UUID,
    node_id: UUID,
    turn_id: UUID,
    db: Session = Depends(get_db_session),
) -> StreamingResponse:
    try:
        get_conversation_turn(db, session_id, node_id, turn_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)},
        ) from exc

    return StreamingResponse(
        iter_conversation_turn_events(session_id, node_id, turn_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/turns/{turn_id}/stop", status_code=status.HTTP_200_OK, responses=COMMON_ERROR_RESPONSES)
def stop_node_conversation_turn(
    session_id: UUID,
    node_id: UUID,
    turn_id: UUID,
    db: Session = Depends(get_db_session),
) -> dict[str, str | None]:
    try:
        return stop_conversation_turn(db, session_id, node_id, turn_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"error": ErrorCode.LEARNING_SESSION_NOT_FOUND, "message": str(exc)},
        ) from exc
