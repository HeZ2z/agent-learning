"""Agent orchestration module — run lifecycle, state transitions, events.

Public API
----------
* ``create_concept_explanation_run`` — create run + task + async_task
* ``cancel_agent_run`` — cancel run and cascade to in-flight tasks
* ``check_cancelled`` — cooperative cancellation guard for workers
* ``transition_run_to_{running,waiting_for_governance,failed}`` — status transitions
* ``apply_run_transition`` / ``apply_task_transition`` — single-writer helpers
* ``mark_run_completed`` / ``mark_run_partial_failed`` — terminal run helpers
* ``transition_task`` / ``is_task_terminal`` — pure AgentTask state machine
* ``mark_dispatch_result`` — Celery dispatch outcome
* ``append_event`` / ``append_events_bulk`` / ``list_events`` — event log
* ``build_frontend_event`` / ``sse_encode`` — SSE projection
* ``AgentRunCancelledError`` — cooperative cancellation signal
"""

from __future__ import annotations

from app.agent_runtime.orchestration._event_log import (
    append_event,
    append_events_bulk,
    event_exists,
    list_events,
)
from app.agent_runtime.orchestration._events import (
    build_agent_run_events,
    build_frontend_event,
    sse_encode,
)
from app.agent_runtime.orchestration._runs import (
    AgentRunCancelledError,
    apply_run_transition,
    apply_task_transition,
    cancel_agent_run,
    check_cancelled,
    create_concept_explanation_run,
    mark_dispatch_result,
    mark_run_completed,
    mark_run_partial_failed,
    transition_run_to_failed,
    transition_run_to_running,
    transition_run_to_waiting_for_governance,
    transition_task_to_completed,
    transition_task_to_failed,
    transition_task_to_running,
)
from app.agent_runtime.orchestration._state_machine import active_statuses, is_terminal
from app.agent_runtime.orchestration._task_state_machine import (
    is_terminal as is_task_terminal,
    transition_task,
)

__all__ = [
    "AgentRunCancelledError",
    "active_statuses",
    "append_event",
    "append_events_bulk",
    "apply_run_transition",
    "apply_task_transition",
    "build_agent_run_events",
    "build_frontend_event",
    "cancel_agent_run",
    "check_cancelled",
    "create_concept_explanation_run",
    "event_exists",
    "is_task_terminal",
    "is_terminal",
    "mark_dispatch_result",
    "mark_run_completed",
    "list_events",
    "mark_run_partial_failed",
    "sse_encode",
    "transition_run_to_failed",
    "transition_run_to_running",
    "transition_run_to_waiting_for_governance",
    "transition_task",
    "transition_task_to_completed",
    "transition_task_to_failed",
    "transition_task_to_running",
]
