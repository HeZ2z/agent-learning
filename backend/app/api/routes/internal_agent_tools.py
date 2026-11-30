"""Internal Agent runtime tool bridge and event reporting.

These endpoints are called by the pi sidecar, never by browsers.  Every call
is authenticated with a run-scoped credential (``X-Agent-Run-Id`` +
``X-Agent-Run-Token``) and re-checks the tool allowlist against the
persisted ``AgentRun.capability_set``.  The request body is never trusted for
authorization.

The whole router is excluded from the public OpenAPI document and is mounted
at ``/internal`` by ``app.main`` (outside the ``/api/v1`` prefix).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import inspect as sa_inspect, select
from sqlalchemy.orm import Session

from app.agent_runtime import tool_pool
from app.agent_runtime.capabilities import require_capability_set, write_scope_for_tool
from app.agent_runtime.orchestration import append_events_bulk, is_terminal
from app.agent_runtime.run_tokens import RunTokenNotConfiguredError, verify_run_token
from app.db.base import Base
from app.db.session import get_db_session
from app.models.runtime import AgentRun, AgentRunEvent


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal", tags=["internal-agent-runtime"], include_in_schema=False)

RUN_ID_HEADER = "X-Agent-Run-Id"
RUN_TOKEN_HEADER = "X-Agent-Run-Token"

# Runtime canonical event -> backend frontend projection.
CANONICAL_EVENT_TYPES: dict[str, str] = {
    "run_started": "turn_started",
    "agent_step_started": "agent_step_started",
    "agent_step_completed": "agent_step_completed",
    "artifact_created": "artifact_created",
    "run_completed": "turn_completed",
    "run_failed": "turn_failed",
    "run_cancelled": "turn_stopped",
}

# Step completion is runtime-internal; the frontend never consumes it.
INTERNAL_ONLY_EVENTS = frozenset({"agent_step_completed"})

# Only one of each projected event may exist per run.  The local run creation
# already writes ``turn_started``, and a terminal event ends the stream; later
# reports (including a cancellation race) are dropped instead of duplicated.
SINGLETON_PROJECTED_EVENTS = frozenset({
    "turn_started",
    "turn_completed",
    "turn_failed",
    "turn_stopped",
})

TERMINAL_CANONICAL_EVENT_TYPES = frozenset({
    "run_completed",
    "run_failed",
    "run_cancelled",
})


# ── Request schemas (parsed manually so malformed input is 400, not 422) ──


class AgentToolCallRequest(BaseModel):
    runId: str
    args: dict[str, Any] = Field(default_factory=dict)


class AgentRunEventReport(BaseModel):
    eventType: str
    seq: int = Field(ge=0)
    visibility: str | None = None
    status: str | None = None
    message: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    createdAt: datetime | None = None
    # Canonical events also carry runId, which is redundant with the path and
    # header.  createdAt is validated for contract compatibility but the
    # backend stamps the persisted row's created_at server-side.


class AgentRunEventBatch(BaseModel):
    events: list[AgentRunEventReport]


# ── HTTP error helpers ────────────────────────────────────────────


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(
        status_code=401,
        detail={"error": "AGENT_RUN_UNAUTHORIZED", "message": message},
    )


def _forbidden(message: str) -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={"error": "AGENT_TOOL_FORBIDDEN", "message": message},
    )


def _bad_request(error: str, message: str) -> HTTPException:
    return HTTPException(status_code=400, detail={"error": error, "message": message})


def _not_found(error: str, message: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"error": error, "message": message})


# ── Authentication ────────────────────────────────────────────────


def _parse_run_id_header(value: str | None) -> UUID:
    if not value:
        raise _unauthorized("X-Agent-Run-Id header is required")
    try:
        return UUID(value)
    except ValueError as exc:
        raise _unauthorized("X-Agent-Run-Id must be a UUID") from exc


def _authenticate(run_id_header: str | None, run_token: str | None) -> UUID:
    """Validate the run header and run-scoped token; return the run id.

    Authentication happens before the database lookup so unauthenticated
    callers cannot probe which run ids exist.
    """
    run_id = _parse_run_id_header(run_id_header)
    if not run_token:
        raise _unauthorized("X-Agent-Run-Token header is required")
    try:
        valid = verify_run_token(run_id, run_token)
    except RunTokenNotConfiguredError as exc:
        raise HTTPException(
            status_code=503,
            detail={"error": "AGENT_RUN_TOKEN_NOT_CONFIGURED", "message": str(exc)},
        ) from exc
    if not valid:
        raise _unauthorized("invalid run token")
    return run_id


def _load_run(db: Session, run_id: UUID, *, for_update: bool = False) -> AgentRun:
    if for_update:
        # Serialise concurrent event reports for the same run on PostgreSQL so
        # the runtimeSeq idempotency check and the insert stay one decision.
        run = db.get(AgentRun, run_id, with_for_update=True)
    else:
        run = db.get(AgentRun, run_id)
    if run is None:
        raise _not_found("AGENT_RUN_NOT_FOUND", "agent run not found")
    return run


# ── Tool dispatch ─────────────────────────────────────────────────


def _matches_json_type(expected: str, value: Any) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _validate_tool_args(tool: tool_pool.ToolDef, args: Mapping[str, Any]) -> dict[str, Any]:
    """Validate *args* against the registry's input schema.

    Only the small JSON-schema subset used by the tool registry is
    supported: ``type``, ``format: uuid``, ``required`` and the property
    allowlist.  Unknown keys are rejected so a runtime cannot smuggle extra
    kwargs into a handler.  UUID-formatted strings are coerced to ``UUID``
    because handlers receive typed values when called in-process.
    """
    schema = tool.input_schema or {}
    properties: dict[str, Any] = schema.get("properties") or {}
    required: list[str] = list(schema.get("required") or [])

    missing = [name for name in required if name not in args]
    if missing:
        raise _bad_request(
            "INVALID_AGENT_TOOL_ARGUMENTS",
            f"missing required arguments: {', '.join(missing)}",
        )

    unknown = sorted(set(args) - set(properties))
    if unknown:
        raise _bad_request(
            "INVALID_AGENT_TOOL_ARGUMENTS",
            f"unknown arguments: {', '.join(unknown)}",
        )

    coerced = dict(args)
    for name, value in args.items():
        spec = properties.get(name) or {}
        expected_type = spec.get("type")
        if expected_type and not _matches_json_type(expected_type, value):
            raise _bad_request(
                "INVALID_AGENT_TOOL_ARGUMENTS",
                f"argument {name!r} must be {expected_type}",
            )
        if spec.get("format") == "uuid" and isinstance(value, str):
            try:
                coerced[name] = UUID(value)
            except ValueError as exc:
                raise _bad_request(
                    "INVALID_AGENT_TOOL_ARGUMENTS",
                    f"argument {name!r} must be a UUID",
                ) from exc
    return coerced


def _tool_error_code(exc: Exception) -> str:
    """Map known domain-tool failures to stable machine-readable codes."""
    from app.agent_runtime.tools.vector_retrieval import VectorRetrievalError
    from app.services.resource_studio import (
        ResourceStudioGenerationError,
        ResourceStudioNodeNotAccessibleError,
    )

    if isinstance(exc, VectorRetrievalError):
        return "VECTOR_RETRIEVAL_FAILED"
    if isinstance(exc, LookupError):
        return "TOOL_RESOURCE_NOT_FOUND"
    if isinstance(exc, ResourceStudioNodeNotAccessibleError):
        return "TOOL_RESOURCE_NOT_ACCESSIBLE"
    if isinstance(exc, ResourceStudioGenerationError):
        return "TOOL_GENERATION_FAILED"
    return "TOOL_EXECUTION_FAILED"


def _jsonable(value: Any) -> Any:
    """Convert tool results (Pydantic, ORM, dataclass, UUID, ...) to JSON."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Enum):
        return _jsonable(value.value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    if is_dataclass(value) and not isinstance(value, type):
        return _jsonable(asdict(value))
    if isinstance(value, Base):
        mapper = sa_inspect(type(value))
        return {
            attribute.key: _jsonable(getattr(value, attribute.key))
            for attribute in mapper.column_attrs
        }
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(item) for item in value]
    return jsonable_encoder(value)


@router.post("/agent-tools/{tool_name}", include_in_schema=False)
def call_agent_tool(
    tool_name: str,
    payload: Any = Body(default=None),
    x_agent_run_id: str | None = Header(default=None, alias=RUN_ID_HEADER),
    x_agent_run_token: str | None = Header(default=None, alias=RUN_TOKEN_HEADER),
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Authenticate, enforce the run capability set, and dispatch one tool."""
    header_run_id = _authenticate(x_agent_run_id, x_agent_run_token)

    try:
        request = AgentToolCallRequest.model_validate(payload)
    except ValidationError as exc:
        raise _bad_request("INVALID_AGENT_TOOL_REQUEST", _validation_message(exc)) from exc

    try:
        body_run_id = UUID(request.runId)
    except ValueError as exc:
        raise _bad_request("INVALID_AGENT_TOOL_REQUEST", "runId must be a UUID") from exc
    if body_run_id != header_run_id:
        raise _bad_request("AGENT_RUN_ID_MISMATCH", "body runId does not match X-Agent-Run-Id")

    run = _load_run(db, header_run_id)

    if tool_name not in tool_pool.TOOL_REGISTRY:
        raise _not_found("AGENT_TOOL_NOT_FOUND", f"unknown tool: {tool_name!r}")
    tool = tool_pool.TOOL_REGISTRY[tool_name]

    try:
        capability_set = require_capability_set(run.capability_set)
    except ValueError as exc:
        raise _forbidden(f"agent run capability set is not registered: {run.capability_set}") from exc

    if tool_name not in capability_set.allowed_tools:
        raise _forbidden(f"capability set {run.capability_set!r} does not allow tool {tool_name!r}")

    write_scope = write_scope_for_tool(tool_name)
    if write_scope is not None and write_scope in capability_set.denied_writes:
        raise _forbidden(
            f"capability set {run.capability_set!r} denies the {write_scope!r} write"
        )

    tool_args = _validate_tool_args(tool, request.args)

    try:
        result = tool_pool.execute(run.capability_set, tool_name, db=db, **tool_args)
    except PermissionError as exc:
        # Defence in depth: the dispatch guard rejected the call.
        raise _forbidden(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - tool failures are a 200 envelope
        logger.exception("Agent tool %s failed for run %s", tool_name, run.id)
        return {
            "ok": False,
            "error": {
                "code": _tool_error_code(exc),
                "message": str(exc) or type(exc).__name__,
            },
        }

    return {"ok": True, "result": _jsonable(result)}


# ── Event reporting ───────────────────────────────────────────────


def _validation_message(exc: ValidationError) -> str:
    first = exc.errors()[0] if exc.errors() else {}
    location = ".".join(str(part) for part in first.get("loc", ()))
    reason = str(first.get("msg") or "invalid request")
    return f"{location}: {reason}" if location else reason


def _existing_runtime_seqs(db: Session, run_id: UUID) -> set[int]:
    """Return runtime sequence numbers already persisted for *run_id*."""
    payloads = db.scalars(
        select(AgentRunEvent.payload).where(AgentRunEvent.agent_run_id == run_id)
    ).all()
    seqs: set[int] = set()
    for payload in payloads:
        if not isinstance(payload, Mapping):
            continue
        runtime_seq = payload.get("runtimeSeq")
        if isinstance(runtime_seq, int) and not isinstance(runtime_seq, bool):
            seqs.add(runtime_seq)
    return seqs


def _existing_projected_types(db: Session, run_id: UUID) -> set[str]:
    """Return frontend event types already persisted for *run_id*."""
    return set(
        db.scalars(
            select(AgentRunEvent.event_type).where(
                AgentRunEvent.agent_run_id == run_id
            )
        ).all()
    )


def _converge_after_events(db: Session, run_id: UUID, events: list[Any]) -> None:
    """Apply a reported terminal event to backend run/task state.

    Runs after the event batch has been committed, so the frontend event is
    never lost if convergence fails.  Convergence is idempotent and must not
    turn a successfully ingested batch into a 500.
    """
    from app.agent_runtime.pi_completion import converge_pi_terminal_events

    try:
        converge_pi_terminal_events(db, run_id, events)
    except Exception:
        db.rollback()
        logger.exception("failed to converge pi run %s after event ingest", run_id)


@router.post("/agent-runs/{run_id}/events", include_in_schema=False)
def report_agent_run_events(
    run_id: UUID,
    payload: Any = Body(default=None),
    x_agent_run_id: str | None = Header(default=None, alias=RUN_ID_HEADER),
    x_agent_run_token: str | None = Header(default=None, alias=RUN_TOKEN_HEADER),
    db: Session = Depends(get_db_session),
) -> dict[str, int]:
    """Report canonical runtime events, idempotent by ``(run_id, seq)``.

    The event batch commits on its own; terminal convergence then happens in
    the same request on top of that committed log, so a convergence error is
    logged but never loses accepted events or returns 500.
    """
    header_run_id = _authenticate(x_agent_run_id, x_agent_run_token)
    if header_run_id != run_id:
        raise _bad_request("AGENT_RUN_ID_MISMATCH", "path run id does not match X-Agent-Run-Id")

    run = _load_run(db, run_id, for_update=True)

    try:
        batch = AgentRunEventBatch.model_validate(payload)
    except ValidationError as exc:
        raise _bad_request("INVALID_AGENT_EVENT_BATCH", _validation_message(exc)) from exc

    existing = _existing_runtime_seqs(db, run_id)
    existing_types = _existing_projected_types(db, run_id)
    seen: set[int] = set()
    accepted: list[dict[str, Any]] = []
    skipped = 0
    run_is_terminal = is_terminal(run.status) or bool(
        existing_types
        & {"turn_completed", "turn_failed", "turn_stopped"}
    )
    terminal_seen = False

    for event in batch.events:
        projected_type = CANONICAL_EVENT_TYPES.get(event.eventType)
        if projected_type is None:
            raise _bad_request(
                "UNKNOWN_AGENT_EVENT_TYPE",
                f"unknown canonical event type: {event.eventType!r}",
            )
        if event.seq in existing or event.seq in seen:
            skipped += 1
            continue
        seen.add(event.seq)

        # A terminal run accepts no new events.  Within a batch, nothing may
        # follow the terminal event either.
        if run_is_terminal or terminal_seen:
            skipped += 1
            continue

        if projected_type in SINGLETON_PROJECTED_EVENTS and (
            projected_type in existing_types
        ):
            # The local run creation already wrote turn_started, and duplicated
            # terminal events must not create a second outcome for the run.
            skipped += 1
            terminal_seen = event.eventType in TERMINAL_CANONICAL_EVENT_TYPES
            continue

        event_payload = dict(event.payload)
        event_payload["runtimeSeq"] = event.seq
        visibility = "internal" if event.eventType in INTERNAL_ONLY_EVENTS else (event.visibility or "student")
        accepted.append(
            {
                "eventType": projected_type,
                "visibility": visibility,
                "status": event.status,
                "message": event.message or "",
                "payload": event_payload,
            }
        )
        existing_types.add(projected_type)
        if event.eventType in TERMINAL_CANONICAL_EVENT_TYPES:
            terminal_seen = True

    if accepted:
        append_events_bulk(db, run_id, accepted)
        db.commit()

    if any(
        event.eventType in TERMINAL_CANONICAL_EVENT_TYPES for event in batch.events
    ):
        _converge_after_events(db, run_id, list(batch.events))

    return {"accepted": len(accepted), "skipped": skipped}
