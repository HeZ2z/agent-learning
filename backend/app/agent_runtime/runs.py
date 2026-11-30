"""Deprecated — delegated to ``app.agent_runtime.orchestration``.

All public symbols are re-exported from the ``orchestration`` facade.
New code should import from ``app.agent_runtime.orchestration`` directly.
This shim will be removed once all call sites are migrated.
"""

from __future__ import annotations

from app.agent_runtime.orchestration import (  # noqa: F401
    AgentRunCancelledError,
    active_statuses,
    apply_run_transition,
    apply_task_transition,
    build_agent_run_events,
    cancel_agent_run,
    check_cancelled,
    create_concept_explanation_run,
    is_task_terminal,
    is_terminal,
    mark_dispatch_result,
    mark_run_completed,
    mark_run_partial_failed,
    sse_encode,
    transition_run_to_failed,
    transition_run_to_running,
    transition_task,
)
