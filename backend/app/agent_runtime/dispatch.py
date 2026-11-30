"""Dispatch Agent tasks to the Python worker or the pi runtime sidecar.

The backend owns the run/task state machine; this module is the only place
that chooses an executor.  ``agent_runtime_backend`` selects the default
(``pi``; ``python`` remains during the bake window as a deprecated rollback)
and ``agent_runtime_action_backends`` can override it per ``action_type`` so a
single action can be rolled out (or rolled back) independently.

Dispatch is deliberately total: a request handler always gets a committed
run/task state.  Failures are classified per ADR-0032:

- ``not_accepted``: the runtime cannot have accepted the run (connection
  failure/connect timeout, an explicit non-202 such as a 4xx rejection, or a
  local configuration error detected before the request is sent).  These may
  fall back to the Python worker when ``agent_runtime_dispatch_fallback`` is
  enabled; otherwise the task is marked failed.
- ``unknown``: acceptance cannot be confirmed (read/write timeout, remote
  protocol error, any other transport error after the request may have been
  sent, or a 5xx response).  These always converge to a marked failure and
  never fall back, regardless of the fallback flag.

Only a 202 means the runtime accepted the run; later run failures are handled
by the runtime/watchdog path and are never automatically re-run in Python.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

import httpx
from sqlalchemy.orm import Session

from app.agent_runtime.action_registry import ACTION_GENERATE_CONCEPT_EXPLANATION
from app.agent_runtime.capabilities import require_capability_set
from app.agent_runtime.orchestration import mark_dispatch_result
from app.agent_runtime.run_tokens import issue_run_token
from app.core.config import settings
from app.core.deprecation import warn_legacy_python_dispatch
from app.models.runtime import AgentRun, AgentTask, AsyncTask, NodeConversationMessage

logger = logging.getLogger(__name__)

BackendName = Literal["python", "pi"]

DispatchFailureKind = Literal["not_accepted", "unknown"]


@dataclass(frozen=True)
class _DispatchFailure:
    """Classified pi dispatch failure; only ``not_accepted`` may fall back."""

    kind: DispatchFailureKind
    message: str


# Tests inject an ``httpx.MockTransport`` here so dispatch never needs a live
# runtime sidecar.  Production leaves this as ``None``.
_http_transport: httpx.BaseTransport | None = None


# ── Backend selection ─────────────────────────────────────────────


def resolve_backend(action_type: str) -> BackendName:
    """Return the executor for *action_type*.

    An explicit per-action override wins; otherwise the global
    ``agent_runtime_backend`` applies.
    """
    override = settings.agent_runtime_action_backends.get(action_type)
    if override is not None:
        return override
    return settings.agent_runtime_backend


def action_type_for(run: AgentRun, task: AgentTask) -> str:
    """Return the canonical action type for a run/task pair."""
    return run.action_type or task.task_name


# ── Entry point ───────────────────────────────────────────────────


def dispatch_agent_task(
    db: Session,
    *,
    run: AgentRun,
    task: AgentTask,
    async_task: AsyncTask | None,
) -> None:
    """Dispatch *task* to its configured backend and record the outcome.

    Never raises for a normal dispatch failure: the run/task is either queued
    on the selected backend or marked failed through ``mark_dispatch_result``.
    """
    action_type = action_type_for(run, task)
    backend = resolve_backend(action_type)

    if backend == "pi":
        failure = _dispatch_pi(
            db,
            run=run,
            task=task,
            async_task=async_task,
            action_type=action_type,
        )
        if failure is None:
            return
        if failure.kind == "not_accepted" and settings.agent_runtime_dispatch_fallback:
            logger.warning(
                "pi runtime did not accept run %s; falling back to python: %s",
                run.id,
                failure.message,
            )
            _dispatch_python_or_mark_failed(db, task=task, action_type=action_type)
            return
        if failure.kind == "unknown":
            logger.warning(
                "pi dispatch outcome for run %s is unknown; "
                "converging to failure without fallback: %s",
                run.id,
                failure.message,
            )
        else:
            logger.warning(
                "pi runtime did not accept run %s; dispatch fallback disabled: %s",
                run.id,
                failure.message,
            )
        mark_dispatch_result(
            db,
            agent_task_id=task.id,
            celery_task_id=None,
            error=failure.message,
        )
        return

    warn_legacy_python_dispatch()
    _dispatch_python_or_mark_failed(db, task=task, action_type=action_type)


def _dispatch_python_or_mark_failed(
    db: Session,
    *,
    task: AgentTask,
    action_type: str,
) -> None:
    try:
        _dispatch_python(db, task=task, action_type=action_type)
    except Exception as exc:  # worker import/broker failures must not 500 the route
        logger.exception("python dispatch failed for task %s", task.id)
        mark_dispatch_result(
            db,
            agent_task_id=task.id,
            celery_task_id=None,
            error=str(exc),
        )


def _dispatch_python(db: Session, *, task: AgentTask, action_type: str) -> None:
    """Enqueue the existing Celery worker for *task*."""
    worker = _python_worker(action_type)
    celery_result = worker.delay(str(task.id))
    mark_dispatch_result(
        db,
        agent_task_id=task.id,
        celery_task_id=getattr(celery_result, "id", None),
    )


def _python_worker(action_type: str) -> Any:
    if action_type != ACTION_GENERATE_CONCEPT_EXPLANATION:
        raise LookupError(f"no python worker registered for action_type={action_type!r}")
    from app.agent_runtime.workers.resource_generation import generate_concept_explanation

    return generate_concept_explanation


# ── pi backend ────────────────────────────────────────────────────


def _dispatch_pi(
    db: Session,
    *,
    run: AgentRun,
    task: AgentTask,
    async_task: AsyncTask | None,
    action_type: str,
) -> _DispatchFailure | None:
    """POST the run spec to the runtime.

    Returns ``None`` when the runtime accepted the run (HTTP 202).  Otherwise
    returns a classified failure: spec-building/local configuration errors and
    explicit 4xx rejections are ``not_accepted``; transport errors after the
    request may have been sent and 5xx responses are ``unknown``.
    """
    try:
        spec = build_run_spec(db, run=run, task=task, action_type=action_type)
    except Exception as exc:
        # Nothing has been sent yet (for example a missing run-token secret or
        # an unparsable sourceMessageId), so the runtime cannot have accepted
        # the run.  The exception text never contains the source message body.
        return _DispatchFailure(
            "not_accepted",
            f"agent runtime dispatch failed before sending: {exc}",
        )

    try:
        response = _request("POST", "/v1/runs", json=spec)
    except Exception as exc:
        return _classify_request_error(exc)

    if response.status_code != 202:
        return _classify_rejection(response.status_code)

    if async_task is not None:
        _mark_async_task_accepted(db, async_task)
    logger.info("pi runtime accepted run %s (task %s)", run.id, task.id)
    return None


def _classify_request_error(exc: Exception) -> _DispatchFailure:
    """Classify an exception raised while POSTing the run spec.

    A connect error/connect timeout means no connection was established, so
    the runtime cannot have accepted the run.  Read/write timeouts, remote
    protocol errors and every other transport error may happen after the
    request reached the runtime, so acceptance is unknown and must not fall
    back.  The message never includes the request body.
    """
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        kind: DispatchFailureKind = "not_accepted"
    else:
        kind = "unknown"
    return _DispatchFailure(kind, f"agent runtime dispatch failed: {exc}")


def _classify_rejection(status_code: int) -> _DispatchFailure:
    """Classify an explicit non-202 runtime response.

    A 5xx may have been produced after the runtime accepted work for the run,
    so it converges to failure.  Any other explicit response (notably 4xx) is
    a clear rejection and may fall back.
    """
    if status_code >= 500:
        return _DispatchFailure(
            "unknown",
            f"agent runtime rejected run with server error: HTTP {status_code}",
        )
    return _DispatchFailure(
        "not_accepted",
        f"agent runtime rejected run: HTTP {status_code}",
    )


def build_run_spec(
    db: Session,
    *,
    run: AgentRun,
    task: AgentTask,
    action_type: str,
) -> dict[str, Any]:
    """Build the runtime ``POST /v1/runs`` body for *run*/*task*.

    Only the canonical input fields cross the process boundary; the run-scoped
    token is issued per run and is never persisted in ``AsyncTask.payload``.

    When ``sourceMessageId`` resolves to a ``NodeConversationMessage`` its full
    ``content`` is copied to ``input.sourceMessageText`` so the runtime has the
    same retrieval/LLM context as the Python worker.  The field is omitted when
    the id is absent or the message no longer exists, and the text is never
    truncated or logged.
    """
    capability = require_capability_set(run.capability_set)
    task_input = task.input or {}
    source_message_id = task_input.get("sourceMessageId")
    spec_input: dict[str, Any] = {
        "prompt": str(task_input.get("prompt") or ""),
        "learningSessionId": str(
            task_input.get("learningSessionId") or run.learning_session_id
        ),
        "learningPathNodeId": str(
            task_input.get("learningPathNodeId") or run.learning_path_node_id or ""
        ),
        "sourceMessageId": str(source_message_id) if source_message_id else None,
    }
    if source_message_id:
        source_message = db.get(NodeConversationMessage, UUID(str(source_message_id)))
        if source_message is not None:
            spec_input["sourceMessageText"] = source_message.content

    return {
        "runId": str(run.id),
        "taskId": str(task.id),
        "actionType": action_type,
        "capabilitySet": run.capability_set,
        "allowedTools": sorted(capability.allowed_tools),
        "input": spec_input,
        "context": {},
        "toolBridge": {
            "baseUrl": settings.agent_runtime_tool_bridge_base_url.rstrip("/"),
            "runToken": issue_run_token(run.id),
        },
    }


def _mark_async_task_accepted(db: Session, async_task: AsyncTask) -> None:
    async_task.payload = {
        **(async_task.payload or {}),
        "agentRuntime": "pi",
        "runtimeAcceptedAt": datetime.now(timezone.utc).isoformat(),
    }
    db.commit()


# ── Cancellation forwarding ───────────────────────────────────────


def cancel_remote_run(run_id: UUID | str) -> bool:
    """Forward a cancellation to the runtime (best effort).

    Returns ``True`` when the runtime answered 202.  Transport errors and
    non-202 responses are logged and swallowed so cancellation of the backend
    run never depends on the sidecar being reachable.
    """
    path = f"/v1/runs/{quote(str(run_id), safe='')}/cancel"
    try:
        response = _request("POST", path)
    except Exception:
        logger.warning(
            "failed to forward cancel for agent run %s to the runtime",
            run_id,
            exc_info=True,
        )
        return False

    if response.status_code != 202:
        logger.warning(
            "runtime cancel for agent run %s returned HTTP %s",
            run_id,
            response.status_code,
        )
        return False
    logger.info("forwarded cancel for agent run %s to the runtime", run_id)
    return True


# ── Dispatch bookkeeping helpers ──────────────────────────────────


def async_task_uses_pi(async_task: AsyncTask | None) -> bool:
    """Return whether *async_task* was accepted by the pi runtime."""
    if async_task is None:
        return False
    payload = async_task.payload or {}
    return payload.get("agentRuntime") == "pi"


def run_uses_pi_runtime(db: Session, run: AgentRun) -> bool:
    """Return whether any task of *run* was dispatched to the pi runtime."""
    for task in run.tasks:
        if not task.async_task_id:
            continue
        if async_task_uses_pi(db.get(AsyncTask, task.async_task_id)):
            return True
    return False


# ── HTTP plumbing ─────────────────────────────────────────────────


def _request(method: str, path: str, *, json: dict[str, Any] | None = None) -> httpx.Response:
    base_url = settings.agent_runtime_base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {settings.agent_runtime_token}"}
    with httpx.Client(
        timeout=settings.agent_runtime_timeout_seconds,
        transport=_http_transport,
    ) as client:
        return client.request(method, f"{base_url}{path}", json=json, headers=headers)
