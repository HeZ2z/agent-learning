"""Celery worker tasks for the resource_generation_agent."""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from openai import APIStatusError, BadRequestError, OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.celery_app import celery_app
from app.agent_runtime.governance_start import start_governance_review
from app.agent_runtime.orchestration import (
    AgentRunCancelledError,
    append_event,
    check_cancelled,
    transition_run_to_failed,
    transition_run_to_running,
    transition_task_to_completed,
    transition_run_to_waiting_for_governance,
)
import app.agent_runtime.tool_pool as tool_pool
from app.core.config import settings
from app.db.session import session_factory
from app.models.resource_studio import ResourceStudioItemType
from app.models.runtime import (
    AgentRun,
    AgentTask,
    AgentTrace,
    AsyncTask,
    LearningPathNode,
    NodeConversationMessage,
    NodeConversationMessageRole,
    NodeConversationMessageStatus,
    TaskStatus,
)
from app.services.resource_studio import ResourceStudioGenerationError

from app.agent_runtime.tools.vector_retrieval import VectorRetrievalError

logger = logging.getLogger(__name__)


@celery_app.task(
    name="resource_generation_agent.generate_concept_explanation",
    bind=True,
    autoretry_for=(TimeoutError,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=settings.agent_task_max_retries,
)
def generate_concept_explanation(self, agent_task_id: str) -> dict[str, Any]:
    """Celery entry point. Business state is loaded by agent_task_id."""
    with session_factory() as db:
        return run_generate_concept_explanation(db, UUID(agent_task_id), celery_request=self.request)


def run_generate_concept_explanation(
    db: Session,
    agent_task_id: UUID,
    celery_request: Any = None,
) -> dict[str, Any]:
    task = db.get(AgentTask, agent_task_id)
    if task is None:
        raise LookupError("agent task not found")
    run = db.get(AgentRun, task.agent_run_id)
    async_task = db.get(AsyncTask, task.async_task_id) if task.async_task_id else None
    if run is None:
        raise LookupError("agent run not found")
    check_cancelled(run, task, async_task)

    transition_run_to_running(db, run, task, async_task)
    try:
        result = _generate_and_persist(db, run, task)
    except AgentRunCancelledError:
        # Cooperative cancellation: keep cancelled status, never mark as failed
        raise
    except Exception as exc:
        # Skip marking as failed for transient errors that Celery will retry
        if not _should_skip_failure_marking(exc, celery_request):
            failure_type = _failure_type(exc)
            transition_run_to_failed(db, run, task, async_task, exc, failure_type=failure_type)
        raise

    # Complete the generation task but NOT the run — governance takes over.
    # Events are written only when completion is real, so a concurrent cancel
    # cannot leave artifact/completed events behind a turn_stopped event.
    if transition_task_to_completed(db, task, async_task, result):
        # The version row was committed by the tool before this point.
        _record_generation_events(db, run, result)
    transition_run_to_waiting_for_governance(db, run)

    # P1-1/P0-1: Unconditionally start governance review if resource version exists.
    # The shared helper is also used by the pi convergence path so the review
    # snapshot and failure handling cannot drift between executors.
    start_governance_review(db, run=run, task=task, result=result)
    return result


def _record_generation_events(db: Session, run: AgentRun, result: dict[str, Any]) -> None:
    """Append artifact/completion events for a successful generation."""
    version_id = result.get("resourceStudioVersionId")
    append_event(
        db,
        run.id,
        "artifact_created",
        message="已生成补充讲解卡",
        status=run.status.value,
        payload={
            "resourceStudioVersionId": version_id,
            "resourceType": result.get("resourceType"),
            "title": result.get("title"),
        },
    )
    append_event(
        db,
        run.id,
        "turn_completed",
        message="补充讲解卡生成完成",
        status=run.status.value,
    )
    db.commit()


def _record_agent_step(db: Session, run: AgentRun, message: str) -> None:
    """Append and commit one student-visible agent step event."""
    append_event(
        db,
        run.id,
        "agent_step_started",
        message=message,
        status=run.status.value,
    )
    db.commit()


def _generate_and_persist(db: Session, run: AgentRun, task: AgentTask) -> dict[str, Any]:
    task_input = task.input or {}
    session_id = UUID(task_input["learningSessionId"])
    node_id = UUID(task_input["learningPathNodeId"])
    prompt = str(task_input.get("prompt") or "").strip()
    source_message_id = task_input.get("sourceMessageId")
    source_message: NodeConversationMessage | None = None
    if source_message_id:
        source_message = db.get(NodeConversationMessage, UUID(source_message_id))
        if source_message is None:
            raise ResourceStudioGenerationError("source assistant message not found")
        if source_message.role != NodeConversationMessageRole.ASSISTANT:
            raise ResourceStudioGenerationError("source message must be an assistant message")

    check_cancelled(run, task, db.get(AsyncTask, task.async_task_id) if task.async_task_id else None)
    _record_agent_step(db, run, "正在检索当前节点相关知识源")
    check_cancelled(run, task, db.get(AsyncTask, task.async_task_id) if task.async_task_id else None)
    query_text = "\n".join(part for part in [prompt, source_message.content if source_message else ""] if part).strip()
    citation_objects = tool_pool.execute(
        "learning_page_resource_artifact",
        "vector_retrieval_tool",
        db=db,
        learning_path_node_id=node_id,
        query_text=query_text,
        top_k=5,
        allow_one_hop=True,
    )
    studio_citations = [c.to_studio_citation() for c in citation_objects]
    check_cancelled(run, task, db.get(AsyncTask, task.async_task_id) if task.async_task_id else None)
    _record_agent_step(db, run, "正在生成补充讲解卡")
    check_cancelled(run, task, db.get(AsyncTask, task.async_task_id) if task.async_task_id else None)
    content_title, content = _generate_content_with_llm(
        db,
        session_id=session_id,
        node_id=node_id,
        prompt=prompt,
        source_message=source_message,
        citations=[c.__dict__ for c in citation_objects],
    )
    title = content.get("title") or content_title or "补充讲解卡"
    check_cancelled(run, task, db.get(AsyncTask, task.async_task_id) if task.async_task_id else None)
    version = tool_pool.execute(
        "learning_page_resource_artifact",
        "create_resource_studio_version",
        db=db,
        learning_session_id=session_id,
        learning_path_node_id=node_id,
        agent_run_id=run.id,
        title=title,
        content=content,
        citations=studio_citations,
        generation_input={
            "agentRunId": str(run.id),
            "agentTaskId": str(task.id),
            "promptPreview": prompt[:200],
            "sourceMessageId": source_message_id,
            "citationIds": [c["citationId"] for c in studio_citations],
        },
    )
    trace = AgentTrace(
        learning_session_id=session_id,
        agent="resource_generation_agent",
        action="major_agent_result",
        evidence_summary=f"引用 {len(studio_citations)} 条当前节点知识源生成补充讲解卡",
        output_summary=f"已生成「{version.title}」",
        adopted=True,
    )
    db.add(trace)
    db.flush()
    return {
        "resourceStudioVersionId": version.version_id,
        "resourceType": ResourceStudioItemType.CONCEPT_EXPLANATION.value,
        "title": version.title,
    }


def _generate_content_with_llm(
    db: Session,
    *,
    session_id: UUID,
    node_id: UUID,
    prompt: str,
    source_message: NodeConversationMessage | None,
    citations: list[dict[str, Any]],
) -> tuple[str | None, dict[str, Any]]:
    if not settings.llm_api_key:
        raise ResourceStudioGenerationError("LLM API key is not configured")
    node = db.get(LearningPathNode, node_id)
    source_text = source_message.content if source_message is not None else ""
    system_prompt = (
        "你是一位 408 数据结构备考概念讲解专家。生成一张 Resource Studio 补充讲解卡。"
        "必须返回严格 JSON：title 和 content。content 必须包含 title、summary、explanation、key_points，"
        "可选 example、common_misconceptions、next_step。不得包含 quiz、mastery_delta、profile_patch、"
        "path_change、completion_gate、difficulty_score。必须基于给定 citations，不要编造课程事实。"
    )
    user_payload = {
        "nodeTitle": node.title if node else "",
        "nodeModule": node.module if node else "",
        "studentPrompt": prompt,
        "sourceAssistantMessage": source_text,
        "citations": citations,
    }
    client = OpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url or None,
        timeout=float(settings.agent_task_timeout_seconds),
    )
    completion_kwargs: dict[str, Any] = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        "temperature": 0.2,
        "max_tokens": 4096,
        "response_format": {"type": "json_object"},
    }
    try:
        response = client.chat.completions.create(**completion_kwargs)
    except (BadRequestError, APIStatusError) as exc:
        if not _looks_like_unsupported_response_format(exc):
            raise
        completion_kwargs.pop("response_format", None)
        response = client.chat.completions.create(**completion_kwargs)
    raw = response.choices[0].message.content or ""
    parsed = _parse_json(raw)
    title = str(parsed.get("title", "")).strip()[:80] or None
    content = parsed.get("content", parsed)
    if not isinstance(content, dict):
        raise ResourceStudioGenerationError("concept_explanation content must be an object")
    if "title" not in content and title:
        content["title"] = title
    return title, content


def _looks_like_unsupported_response_format(exc: Exception) -> bool:
    message = str(exc).lower()
    return "response_format" in message and (
        "unsupported" in message
        or "not support" in message
        or "unrecognized" in message
        or "unknown" in message
        or "invalid" in message
    )


def _parse_json(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        import re

        match = re.search(r"```(?:json)?\s*\n(.*?)```", raw, re.DOTALL)
        if not match:
            raise ResourceStudioGenerationError("LLM response is not valid JSON")
        parsed = json.loads(match.group(1))
    if not isinstance(parsed, dict):
        raise ResourceStudioGenerationError("LLM response must be a JSON object")
    return parsed


def _failure_type(exc: Exception) -> str:
    if isinstance(exc, VectorRetrievalError):
        return "semantic"
    if isinstance(exc, ResourceStudioGenerationError):
        return "validation_failed"
    return "transient"


def _should_skip_failure_marking(exc: Exception, celery_request: Any | None) -> bool:
    """Return True only when Celery will auto-retry this exception under current task config.

    The worker task decorator has autoretry_for=(TimeoutError,), so only
    TimeoutError with retries remaining should skip DB failure marking.
    Other exceptions (including unclassified ones that _failure_type labels
    'transient') must be marked failed immediately because Celery will not
    retry them.
    """
    if not isinstance(exc, TimeoutError):
        return False
    if celery_request is None:
        return False
    retries = getattr(celery_request, "retries", 0) or 0
    max_retries = getattr(celery_request, "max_retries", None)
    if max_retries is None:
        max_retries = settings.agent_task_max_retries
    return retries < max_retries
