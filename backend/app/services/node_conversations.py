"""Node-scoped learning page conversation services."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deprecation import warn_legacy_openai_llm
from app.db.session import session_factory
from app.models.runtime import (
    LearningPack,
    LearningPathNode,
    LearningSession,
    NodeConversation,
    NodeConversationMessage,
    NodeConversationMessageRole,
    NodeConversationMessageStatus,
    NodeConversationTurn,
    ResourceItem,
    ResourceType,
)
from app.services.pi_completion_client import PiCompletionClient, PiCompletionError

logger = logging.getLogger(__name__)

MAX_SUGGESTED_PROMPT_LENGTH = 36


class ConversationUnavailableError(Exception):
    """Raised when the conversation LLM capability is temporarily unavailable."""


def generate_suggested_prompts(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    *,
    count: int = 4,
) -> list[str]:
    """Generate node-scoped suggested student questions with the LLM."""
    pack = _get_pack_for_node(db, session_id, node_id)
    conversation = get_or_create_node_conversation(db, session_id, node_id)
    if settings.llm_backend == "openai":
        warn_legacy_openai_llm()
    if settings.llm_backend == "openai" and not settings.llm_api_key:
        return []

    system_prompt = _build_suggested_prompts_system_prompt(db, pack, count)
    history = _node_messages_for_llm(conversation)[-6:]
    if history:
        user_prompt = (
            "下面是学生与学习向导最近的对话历史。请基于当前学习节点和历史上下文，"
            "生成下一步最值得学生点击追问的问题。\n\n"
            f"{json.dumps(history, ensure_ascii=False)}"
        )
    else:
        user_prompt = "当前还没有对话历史。请生成适合学生开始学习当前节点的真实追问。"

    if settings.llm_backend == "pi":
        try:
            parsed = PiCompletionClient().complete_json(
                user_prompt,
                system_prompt=system_prompt,
                temperature=0.8,
                max_tokens=512,
            )
        except Exception as exc:
            logger.warning("pi suggested prompt generation failed: %s", exc)
            return []
    else:
        client = OpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url or None,
            timeout=20.0,
        )
        try:
            response = client.chat.completions.create(
                model=settings.llm_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.8,
                max_tokens=512,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or "{}"
            parsed = json.loads(content)
        except Exception as exc:
            logger.warning("LLM suggested prompt generation failed: %s", exc)
            return []

    raw_prompts = parsed.get("prompts") if isinstance(parsed, dict) else None
    if not isinstance(raw_prompts, list):
        return []

    prompts: list[str] = []
    seen: set[str] = set()
    for item in raw_prompts:
        prompt = str(item).strip() if item is not None else ""
        if not prompt:
            continue
        if not prompt.endswith(("？", "?")):
            prompt = f"{prompt}？"
        prompt = _shorten_suggested_prompt(prompt)
        if prompt in seen:
            continue
        seen.add(prompt)
        prompts.append(prompt)
        if len(prompts) >= count:
            break
    return prompts


def _shorten_suggested_prompt(prompt: str) -> str:
    clean = prompt.strip().rstrip("？?")
    if len(clean) > MAX_SUGGESTED_PROMPT_LENGTH - 1:
        clean = clean[: MAX_SUGGESTED_PROMPT_LENGTH - 1].rstrip("，。；：、,.;: ")
    return f"{clean}？"


def get_node_conversation_view(
    db: Session,
    session_id: UUID,
    node_id: UUID,
) -> dict[str, Any]:
    conversation = get_or_create_node_conversation(db, session_id, node_id)
    return {
        "conversationId": str(conversation.id),
        "learningSessionId": str(session_id),
        "learningPathNodeId": str(node_id),
        "messages": [_message_view(message) for message in conversation.messages],
    }


def create_conversation_turn(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    message: str,
) -> dict[str, Any]:
    conversation = get_or_create_node_conversation(db, session_id, node_id)
    turn = NodeConversationTurn(
        conversation_id=conversation.id,
        learning_session_id=session_id,
        learning_path_node_id=node_id,
        status="pending",
        user_message=message,
        assistant_content="",
        answer_status=None,
        finish_reason=None,
        stop_requested=False,
        persisted=False,
    )
    db.add(turn)
    db.commit()
    db.refresh(turn)
    return {
        "turnId": str(turn.id),
        "status": turn.status,
        "eventsUrl": (
            f"/api/v1/learning-sessions/{session_id}/path-nodes/{node_id}"
            f"/conversation/turns/{turn.id}/events"
        ),
    }


def get_conversation_turn(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    turn_id: UUID,
) -> NodeConversationTurn:
    turn = db.get(NodeConversationTurn, turn_id)
    if (
        turn is None
        or turn.learning_session_id != session_id
        or turn.learning_path_node_id != node_id
    ):
        raise LookupError("conversation turn not found")
    return turn


def stop_conversation_turn(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    turn_id: UUID,
) -> dict[str, Any]:
    turn = get_conversation_turn(db, session_id, node_id, turn_id)
    if turn.status in {"completed", "partial", "failed"}:
        return _turn_status_view(turn)

    turn.stop_requested = True
    turn.status = "stopping"
    db.commit()
    db.refresh(turn)
    return _turn_status_view(turn)


def iter_conversation_turn_events(
    session_id: UUID,
    node_id: UUID,
    turn_id: UUID,
):
    turn_key = str(turn_id)

    with session_factory() as db:
        existing_turn = get_conversation_turn(db, session_id, node_id, turn_id)
        if existing_turn.status in {"completed", "partial", "failed"}:
            yield from _replay_terminal_conversation_turn(existing_turn)
            return
        turn = _mark_conversation_turn_streaming(db, session_id, node_id, turn_id)
        message = turn.user_message

    yield _sse("turn.created", {
        "turnId": turn_key,
        "sequence": 0,
        "eventType": "turn.created",
        "agentId": "primary",
        "agentName": "AI 学习向导",
        "role": "assistant",
        "stage": "thinking",
        "turnStatus": "streaming",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    })
    yield _sse("turn.stage", {
        "turnId": turn_key,
        "sequence": 1,
        "eventType": "turn.stage",
        "agentId": "primary",
        "agentName": "AI 学习向导",
        "role": "assistant",
        "stage": "answering",
        "turnStatus": "streaming",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    })

    accumulated = ""
    sequence = 2
    try:
        with session_factory() as db:
            deltas = _iter_conversation_answer_deltas(db, session_id, node_id, message)
            try:
                for chunk in deltas:
                    if not chunk:
                        continue

                    with session_factory() as stop_db:
                        if _is_conversation_turn_stop_requested(stop_db, session_id, node_id, turn_id):
                            _persist_conversation_turn(
                                stop_db,
                                session_id,
                                node_id,
                                turn_id,
                                accumulated,
                                status="partial",
                                answer_status="partial",
                                finish_reason="user_stopped",
                            )
                            yield _sse("turn.partial", {
                                "turnId": turn_key,
                                "sequence": sequence,
                                "eventType": "turn.partial",
                                "agentId": "primary",
                                "agentName": "AI 学习向导",
                                "role": "assistant",
                                "stage": "finalizing",
                                "turnStatus": "partial",
                                "answerStatus": "partial",
                                "finishReason": "user_stopped",
                                "createdAt": datetime.now(timezone.utc).isoformat(),
                            })
                            return

                    accumulated += chunk
                    yield _sse("message.delta", {
                        "turnId": turn_key,
                        "sequence": sequence,
                        "eventType": "message.delta",
                        "agentId": "primary",
                        "agentName": "AI 学习向导",
                        "role": "assistant",
                        "stage": "answering",
                        "contentDelta": chunk,
                        "sourceRefs": [],
                        "turnStatus": "streaming",
                        "createdAt": datetime.now(timezone.utc).isoformat(),
                    })
                    sequence += 1
            finally:
                _close_answer_deltas(deltas)
    except Exception as exc:
        logger.warning("Node conversation turn generation failed: %s", exc)
        with session_factory() as db:
            _mark_conversation_turn_failed(db, session_id, node_id, turn_id, str(exc))
        yield _sse("turn.failed", {
            "turnId": turn_key,
            "sequence": sequence,
            "eventType": "turn.failed",
            "agentId": "primary",
            "agentName": "AI 学习向导",
            "role": "assistant",
            "stage": "finalizing",
            "turnStatus": "failed",
            "answerStatus": "failed",
            "finishReason": "upstream_error",
            "message": "回答生成失败，请稍后重试。",
            "createdAt": datetime.now(timezone.utc).isoformat(),
        })
        return

    with session_factory() as db:
        _persist_conversation_turn(
            db,
            session_id,
            node_id,
            turn_id,
            accumulated,
            status="completed",
            answer_status="completed",
            finish_reason="completed",
        )

    yield _sse("turn.completed", {
        "turnId": turn_key,
        "sequence": sequence,
        "eventType": "turn.completed",
        "agentId": "primary",
        "agentName": "AI 学习向导",
        "role": "assistant",
        "stage": "finalizing",
        "turnStatus": "completed",
        "answerStatus": "completed",
        "finishReason": "completed",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    })


def get_or_create_node_conversation(
    db: Session,
    learning_session_id: UUID,
    learning_path_node_id: UUID,
) -> NodeConversation:
    _get_pack_for_node(db, learning_session_id, learning_path_node_id)
    conversation = db.scalar(
        select(NodeConversation).where(
            NodeConversation.learning_session_id == learning_session_id,
            NodeConversation.learning_path_node_id == learning_path_node_id,
        )
    )
    if conversation is not None:
        return conversation

    conversation = NodeConversation(
        learning_session_id=learning_session_id,
        learning_path_node_id=learning_path_node_id,
        status="active",
    )
    db.add(conversation)
    db.flush()
    return conversation


def _get_pack_for_node(
    db: Session,
    session_id: UUID,
    node_id: UUID,
) -> LearningPack:
    session = db.get(LearningSession, session_id)
    if session is None:
        raise LookupError("learning session not found")
    node = db.get(LearningPathNode, node_id)
    if node is None or node.learning_path_id != session.current_learning_path_id:
        raise LookupError("learning path node not found")
    pack = db.scalar(
        select(LearningPack).where(
            LearningPack.learning_session_id == session_id,
            LearningPack.learning_path_node_id == node_id,
        )
    )
    if pack is None:
        raise LookupError("learning pack not found")
    return pack


def _build_system_prompt(
    db: Session,
    pack: LearningPack,
) -> str:
    node = db.get(LearningPathNode, pack.learning_path_node_id)
    node_title = node.title if node else "unknown"
    node_module = node.module if node else "unknown"
    node_type = node.node_type if node else "unknown"

    cards = list(
        db.scalars(
            select(ResourceItem).where(
                ResourceItem.learning_pack_id == pack.id,
                ResourceItem.type == ResourceType.KNOWLEDGE_CARD,
            ).order_by(ResourceItem.position)
        ).all()
    )

    card_summaries = []
    for card in cards:
        content = card.content or {}
        concepts = content.get("concepts", [])
        pitfalls = content.get("commonPitfalls", [])
        summary_parts = [f"## {card.title}"]
        if concepts:
            concepts_text = "\n".join(f"- {c}" if isinstance(c, str) else str(c) for c in concepts)
            summary_parts.append(f"### 核心概念\n{concepts_text}")
        if pitfalls:
            pitfalls_text = "\n".join(f"- {p}" if isinstance(p, str) else str(p) for p in pitfalls)
            summary_parts.append(f"### 常见易错点\n{pitfalls_text}")
        card_summaries.append("\n\n".join(summary_parts))

    cards_block = "\n\n---\n\n".join(card_summaries) if card_summaries else "（暂无知识卡片）"

    return f"""你是 408 数据结构备考学习助手。

## 当前学习节点

- **标题**：{node_title}
- **模块**：{node_module}
- **节点类型**：{node_type}

## 知识卡片参考

以下是当前节点的知识卡片内容，请基于这些材料回答学生的问题：

{cards_block}

## 回答规范

1. 围绕当前学习节点 {node_title}（{node_module}）进行回答，不要偏离到其他模块。
2. 基于知识卡片中的核心概念和易错点组织回答，不要编造知识卡片没有覆盖的内容。
3. 回答应简洁、准确，包含清晰的步骤说明。
4. 可以补充代码示例辅助说明，但示例必须正确且符合 408 考试规范。
5. 如果学生提出不属于当前节点的问题，应温和地引导学生回到当前学习主题。
6. 使用中文回答。"""


def _build_suggested_prompts_system_prompt(
    db: Session,
    pack: LearningPack,
    count: int,
) -> str:
    node = db.get(LearningPathNode, pack.learning_path_node_id)
    node_title = node.title if node else "unknown"
    node_module = node.module if node else "unknown"

    cards = list(
        db.scalars(
            select(ResourceItem).where(
                ResourceItem.learning_pack_id == pack.id,
                ResourceItem.type == ResourceType.KNOWLEDGE_CARD,
            ).order_by(ResourceItem.position)
        ).all()
    )
    card_summaries: list[str] = []
    for card in cards:
        content = card.content or {}
        concepts = content.get("concepts", [])
        pitfalls = content.get("commonPitfalls", [])
        card_summaries.append(json.dumps({
            "title": card.title,
            "concepts": concepts[:6] if isinstance(concepts, list) else [],
            "commonPitfalls": pitfalls[:6] if isinstance(pitfalls, list) else [],
        }, ensure_ascii=False))

    cards_block = "\n".join(card_summaries) if card_summaries else "[]"

    return f"""你是 408 数据结构备考学习向导，负责生成学生下一步最值得追问的真实问题。

## 当前学习节点

- 标题：{node_title}
- 模块：{node_module}

## 当前学习包知识卡片摘要

{cards_block}

## 输出要求

1. 只输出 JSON object，格式为 {{"prompts": ["问题1", "问题2"]}}。
2. 生成 {count} 个中文问题，每个问题必须是学生可以直接点击发送的自然语言问题。
3. 每个问题不超过 {MAX_SUGGESTED_PROMPT_LENGTH} 个中文字符，适合放在快捷提问 chip 里。
4. 问题必须围绕当前学习节点、知识卡片、易错点或最近对话推进，不能使用固定模板腔。
5. 每个问题要具体、有学习价值，避免“请解释一下这个知识点”这类泛问。
6. 不要输出答案、解释、编号、Markdown 或额外字段。"""


def _iter_conversation_answer_deltas(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    message: str,
) -> Iterator[str]:
    pack = _get_pack_for_node(db, session_id, node_id)
    if settings.llm_backend == "openai":
        warn_legacy_openai_llm()
    if settings.llm_backend == "openai" and not settings.llm_api_key:
        raise ConversationUnavailableError("LLM API key is not configured")

    conversation = get_or_create_node_conversation(db, session_id, node_id)
    llm_messages: list[dict[str, str]] = [
        {"role": "system", "content": _build_system_prompt(db, pack)},
    ]
    llm_messages.extend(_node_messages_for_llm(conversation))
    llm_messages.append({"role": "user", "content": message})

    if settings.llm_backend == "pi":
        yield from _iter_pi_answer_deltas(llm_messages)
        return

    client = OpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url or None,
        timeout=30.0,
    )
    try:
        stream = client.chat.completions.create(
            model=settings.llm_model,
            messages=llm_messages,
            temperature=0.7,
            max_tokens=2048,
            stream=True,
        )
        for event in stream:
            if not event.choices:
                continue
            delta = event.choices[0].delta
            content = getattr(delta, "content", None)
            if content:
                yield content
    except Exception as exc:
        logger.warning("LLM node conversation stream failed: %s", exc)
        raise ConversationUnavailableError("对话服务暂时不可用，请稍后重试") from exc


def _iter_pi_answer_deltas(messages: list[dict[str, str]]) -> Iterator[str]:
    """Stream node conversation answer deltas from the pi runtime sidecar."""
    client = PiCompletionClient()
    try:
        yield from client.iter_text_stream(
            messages,
            temperature=0.7,
            max_tokens=2048,
        )
    except PiCompletionError as exc:
        logger.warning("pi runtime node conversation stream failed: %s", exc)
        raise ConversationUnavailableError("对话服务暂时不可用，请稍后重试") from exc


def _close_answer_deltas(deltas: object) -> None:
    """Close the delta iterator so the pi runtime aborts the provider stream."""
    close = getattr(deltas, "close", None)
    if callable(close):
        close()


def _node_messages_for_llm(conversation: NodeConversation) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    for message in conversation.messages:
        if message.role not in {NodeConversationMessageRole.USER, NodeConversationMessageRole.ASSISTANT}:
            continue
        if message.status not in {NodeConversationMessageStatus.COMPLETED, NodeConversationMessageStatus.STOPPED}:
            continue
        messages.append({"role": message.role.value, "content": message.content})
    return messages


def _mark_conversation_turn_streaming(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    turn_id: UUID,
) -> NodeConversationTurn:
    turn = get_conversation_turn(db, session_id, node_id, turn_id)
    turn.status = "streaming"
    turn.started_at = turn.started_at or datetime.now(timezone.utc)
    db.commit()
    db.refresh(turn)
    return turn


def _is_conversation_turn_stop_requested(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    turn_id: UUID,
) -> bool:
    turn = get_conversation_turn(db, session_id, node_id, turn_id)
    return bool(turn.stop_requested)


def _mark_conversation_turn_failed(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    turn_id: UUID,
    error_message: str,
) -> None:
    turn = get_conversation_turn(db, session_id, node_id, turn_id)
    turn.status = "failed"
    turn.answer_status = "failed"
    turn.finish_reason = "upstream_error"
    turn.failed_at = datetime.now(timezone.utc)
    turn.error_message = error_message
    db.commit()


def _persist_conversation_turn(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    turn_id: UUID,
    assistant_content: str,
    *,
    status: str,
    answer_status: str,
    finish_reason: str,
) -> None:
    turn = get_conversation_turn(db, session_id, node_id, turn_id)
    conversation = get_or_create_node_conversation(db, session_id, node_id)

    if not turn.persisted:
        db.add(
            NodeConversationMessage(
                conversation_id=conversation.id,
                learning_session_id=session_id,
                learning_path_node_id=node_id,
                role=NodeConversationMessageRole.USER,
                content=turn.user_message,
                status=NodeConversationMessageStatus.COMPLETED,
                source_refs=[],
                message_metadata={"conversationTurnId": str(turn.id)},
            )
        )
        db.add(
            NodeConversationMessage(
                conversation_id=conversation.id,
                learning_session_id=session_id,
                learning_path_node_id=node_id,
                role=NodeConversationMessageRole.ASSISTANT,
                content=assistant_content,
                status=NodeConversationMessageStatus.STOPPED if status == "partial" else NodeConversationMessageStatus.COMPLETED,
                finish_reason=finish_reason,
                source_refs=[],
                message_metadata={
                    "conversationTurnId": str(turn.id),
                    "answerStatus": answer_status,
                },
            )
        )
        turn.persisted = True

    now = datetime.now(timezone.utc)
    turn.status = status
    turn.answer_status = answer_status
    turn.finish_reason = finish_reason
    turn.assistant_content = assistant_content
    if status == "completed":
        turn.completed_at = now
    elif status == "partial":
        turn.stopped_at = now
    db.commit()


def _replay_terminal_conversation_turn(turn: NodeConversationTurn):
    turn_id = str(turn.id)
    status = turn.status or "failed"
    content = turn.assistant_content or ""
    sequence = 0

    if content:
        yield _sse("message.delta", {
            "turnId": turn_id,
            "sequence": sequence,
            "eventType": "message.delta",
            "agentId": "primary",
            "agentName": "AI 学习向导",
            "role": "assistant",
            "stage": "answering",
            "contentDelta": content,
            "sourceRefs": [],
            "turnStatus": status,
            "createdAt": datetime.now(timezone.utc).isoformat(),
        })
        sequence += 1

    terminal_event = {
        "completed": "turn.completed",
        "partial": "turn.partial",
        "failed": "turn.failed",
    }.get(status, "turn.failed")
    yield _sse(terminal_event, {
        "turnId": turn_id,
        "sequence": sequence,
        "eventType": terminal_event,
        "agentId": "primary",
        "agentName": "AI 学习向导",
        "role": "assistant",
        "stage": "finalizing",
        "turnStatus": status,
        "answerStatus": turn.answer_status or ("failed" if status == "failed" else status),
        "finishReason": turn.finish_reason or "upstream_error",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    })


def _message_view(message: NodeConversationMessage) -> dict[str, Any]:
    return {
        "id": str(message.id),
        "role": message.role.value,
        "content": message.content,
        "status": message.status.value,
        "finishReason": message.finish_reason,
        "sourceRefs": message.source_refs or [],
        "agentRunId": str(message.agent_run_id) if message.agent_run_id else None,
        "createdAt": message.created_at,
    }


def _turn_status_view(turn: NodeConversationTurn) -> dict[str, Any]:
    return {
        "turnId": str(turn.id),
        "status": turn.status,
        "answerStatus": turn.answer_status,
        "finishReason": turn.finish_reason,
    }


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
