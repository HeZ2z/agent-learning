"""Frontend event projection and SSE encoding for Agent runs.

The event log (``agent_run_events``) is the source of truth.  This module
only maps persisted rows to the frontend payload contract and encodes SSE
frames; it performs no DB work.

``build_agent_run_events`` is retained as a compatibility helper for callers
that only have an ``AgentRun`` instance.  The public SSE endpoint no longer
uses status projection.
"""

from __future__ import annotations

import json
from typing import Any

from app.models.runtime import AgentRun, AgentRunEvent, AgentRunStatus


AGENT_ID = "learning_guide_orchestrator"


def build_frontend_event(event: AgentRunEvent) -> dict[str, Any]:
    """Map one persisted event to the stable frontend payload contract.

    The extra ``seq`` key is consumed by :func:`sse_encode` as the SSE
    ``id:`` line and is not emitted inside ``data:``.
    """
    return {
        "agentRunId": str(event.agent_run_id),
        "agentId": AGENT_ID,
        "eventType": event.event_type,
        "visibility": event.visibility,
        "status": event.status or "",
        "message": event.message,
        "seq": event.seq,
    }


def sse_encode(events: list[dict[str, Any]]) -> str:
    """Encode event dicts as SSE frames, preserving the frontend data schema.

    When an event carries ``seq``, it is written as the SSE ``id:`` field so
    EventSource reconnects can send it back as ``Last-Event-ID``.  ``seq``
    itself is not added to the JSON payload.
    """
    frames: list[str] = []
    for event in events:
        lines: list[str] = []
        seq = event.get("seq")
        if seq is not None:
            lines.append(f"id: {seq}")
        lines.append(f"event: {event['eventType']}")
        payload = {key: value for key, value in event.items() if key != "seq"}
        lines.append(f"data: {json.dumps(payload, ensure_ascii=False)}")
        frames.append("\n".join(lines))
    return "\n\n".join(frames) + "\n\n" if frames else ""


def build_agent_run_events(run: AgentRun) -> list[dict[str, Any]]:
    """Build a status-projected event replay (deprecated compatibility helper).

    New SSE clients must replay ``agent_run_events`` rows via
    :func:`app.agent_runtime.orchestration.list_events`.
    """
    events: list[dict[str, Any]] = [
        _event("turn_started", run, "已开始生成补充讲解卡"),
    ]
    if run.status not in {AgentRunStatus.CREATED, AgentRunStatus.PLANNING}:
        events.append(_event("agent_step_started", run, "正在检索当前节点相关知识源"))
        events.append(_event("agent_step_started", run, "正在生成补充讲解卡"))
    if run.status == AgentRunStatus.COMPLETED:
        events.append(_event("artifact_created", run, "已生成补充讲解卡"))
        events.append(_event("turn_completed", run, "补充讲解卡生成完成"))
    elif run.status == AgentRunStatus.CANCELLED:
        events.append(_event("turn_stopped", run, "已停止生成"))
    elif run.status in {AgentRunStatus.FAILED, AgentRunStatus.PARTIAL_FAILED}:
        events.append(_event("turn_failed", run, run.failure_summary or "补充讲解卡生成失败"))
    return events


def _event(event_type: str, run: AgentRun, message: str) -> dict[str, Any]:
    return {
        "agentRunId": str(run.id),
        "agentId": AGENT_ID,
        "eventType": event_type,
        "visibility": "student",
        "status": run.status.value if hasattr(run.status, "value") else str(run.status),
        "message": message,
    }
