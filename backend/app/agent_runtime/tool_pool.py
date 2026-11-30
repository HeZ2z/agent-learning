"""Agent tool registry, capability precheck, and unified dispatch.

Structure
---------
* ``ToolDef`` — immutable spec referencing a handler by module + name.
* ``TOOL_REGISTRY`` — all known tools, keyed by name.
* ``register()`` / ``get()`` — registry lifecycle.
* ``check_allowed()`` — whether a capability set permits a tool.
* ``execute()`` — lazy-resolve handler and call it.

Every tool name in a ``CapabilitySet.allowed_tools`` must appear in
``TOOL_REGISTRY`` and have a wired handler.  No "allowed but not yet
wired" gap.
"""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from typing import Any

from app.agent_runtime.capabilities import require_capability_set

logger = logging.getLogger(__name__)


# ── Tool definition ───────────────────────────────────────────────


@dataclass(frozen=True)
class ToolDef:
    """Immutable spec for a registered tool.

    The handler is resolved lazily via ``handler_module.handler_name``
    so that import of heavy dependencies does not happen at startup
    for every tool.  The resolved callable must accept ``**kwargs``.
    """

    name: str
    description: str
    handler_module: str
    handler_name: str
    input_schema: dict[str, Any] | None = None


# ── Global registry ───────────────────────────────────────────────

TOOL_REGISTRY: dict[str, ToolDef] = {}


def register(tool: ToolDef) -> None:
    """Add *tool* to the global registry.

    Raises ``ValueError`` if a tool with the same name already exists.
    """
    if tool.name in TOOL_REGISTRY:
        raise ValueError(f"tool already registered: {tool.name!r}")
    TOOL_REGISTRY[tool.name] = tool
    logger.debug("Registered tool %r", tool.name)


def get(name: str) -> ToolDef:
    """Look up a tool by name; raises ``KeyError`` on miss."""
    if name not in TOOL_REGISTRY:
        raise KeyError(f"unknown tool: {name!r}")
    return TOOL_REGISTRY[name]


# ── Permission / dispatch ─────────────────────────────────────────


def check_allowed(capability_set_name: str, tool_name: str) -> bool:
    """Return ``True`` when *tool_name* is permitted by the capability set."""
    cs = require_capability_set(capability_set_name)
    return tool_name in cs.allowed_tools


def _resolve(tool: ToolDef) -> Any:
    """Lazy-import and return the handler callable."""
    mod = importlib.import_module(tool.handler_module)
    return getattr(mod, tool.handler_name)


def execute(
    capability_set_name: str | None,
    tool_name: str,
    /,
    **kwargs: Any,
) -> Any:
    """Dispatch *tool_name* through its registered handler.

    Parameters
    ----------
    capability_set_name:
        When provided, a capability pre-check is performed before
        execution.  When ``None`` the pre-check is skipped (for
        internal/system callers).
    """
    # 1. Resolve tool spec
    tool = get(tool_name)

    # 2. Capability guard (dispatch-time)
    if capability_set_name is not None and not check_allowed(capability_set_name, tool_name):
        raise PermissionError(
            f"capability set {capability_set_name!r} does not allow tool {tool_name!r}"
        )

    # 3. Lazy-resolve and call handler
    handler = _resolve(tool)
    return handler(**kwargs)


# ── Tool registrations ────────────────────────────────────────────
# Each tool name listed in a CapabilitySet.allowed_tools must appear
# here with a wired handler.  Registrations run at module-import time
# (app startup).
#
# Handlers that already have a suitable shape in domain services point
# directly there.  Tools that need a thin adapter reference local
# module-level wrappers in this file.

register(ToolDef(
    name="vector_retrieval_tool",
    description="Retrieve trusted learning source citations anchored at the current node.",
    handler_module="app.agent_runtime.tools.vector_retrieval",
    handler_name="retrieve_learning_source_citations",
    input_schema={
        "type": "object",
        "properties": {
            "learning_path_node_id": {"type": "string", "format": "uuid"},
            "query_text": {"type": "string"},
            "top_k": {"type": "integer", "default": 5},
            "allow_one_hop": {"type": "boolean", "default": True},
        },
        "required": ["learning_path_node_id"],
    },
))

register(ToolDef(
    name="read_learning_session",
    description="Read a learning session by ID.",
    handler_module="app.agent_runtime.tool_pool",
    handler_name="_handler_read_learning_session",
    input_schema={
        "type": "object",
        "properties": {
            "learning_session_id": {"type": "string", "format": "uuid"},
        },
        "required": ["learning_session_id"],
    },
))

register(ToolDef(
    name="read_student_profile",
    description="Read a student profile by ID.",
    handler_module="app.agent_runtime.tool_pool",
    handler_name="_handler_read_student_profile",
    input_schema={
        "type": "object",
        "properties": {
            "profile_id": {"type": "string", "format": "uuid"},
        },
        "required": ["profile_id"],
    },
))

register(ToolDef(
    name="read_learning_path_node",
    description="Read a learning path node by ID.",
    handler_module="app.agent_runtime.tool_pool",
    handler_name="_handler_read_learning_path_node",
    input_schema={
        "type": "object",
        "properties": {
            "node_id": {"type": "string", "format": "uuid"},
        },
        "required": ["node_id"],
    },
))

register(ToolDef(
    name="read_resource_studio_context",
    description="Read the resource studio context for a given node and session.",
    handler_module="app.agent_runtime.tool_pool",
    handler_name="_handler_read_resource_studio_context",
    input_schema={
        "type": "object",
        "properties": {
            "learning_session_id": {"type": "string", "format": "uuid"},
            "learning_path_node_id": {"type": "string", "format": "uuid"},
        },
        "required": ["learning_session_id", "learning_path_node_id"],
    },
))

register(ToolDef(
    name="create_resource_studio_version",
    description="Create a new version (concept_explanation) in Resource Studio.",
    handler_module="app.agent_runtime.tool_pool",
    handler_name="_handler_create_resource_studio_version",
    input_schema={
        "type": "object",
        "properties": {
            "learning_session_id": {"type": "string", "format": "uuid"},
            "learning_path_node_id": {"type": "string", "format": "uuid"},
            "title": {"type": "string"},
            "content": {"type": "object"},
            "citations": {"type": "array"},
            "generation_input": {"type": "object"},
        },
        "required": ["learning_session_id", "learning_path_node_id", "title", "content"],
    },
))


# ── Inline handler adapters for tools without a pre-shaped domain fn ──


def _handler_read_student_profile(**kwargs: Any) -> Any:
    """Thin adapter: read StudentProfile by primary key."""
    from uuid import UUID

    from app.models.runtime import StudentProfile

    db = kwargs.get("db")
    profile_id = kwargs.get("profile_id")
    if not db or not profile_id:
        raise TypeError("_handler_read_student_profile requires db and profile_id")
    return db.get(StudentProfile, UUID(profile_id) if not isinstance(profile_id, UUID) else profile_id)


def _handler_read_learning_path_node(**kwargs: Any) -> Any:
    """Thin adapter: read LearningPathNode by primary key."""
    from uuid import UUID

    from app.models.runtime import LearningPathNode

    db = kwargs.get("db")
    node_id = kwargs.get("node_id")
    if not db or not node_id:
        raise TypeError("_handler_read_learning_path_node requires db and node_id")
    return db.get(LearningPathNode, UUID(node_id) if not isinstance(node_id, UUID) else node_id)


def _handler_read_learning_session(**kwargs: Any) -> Any:
    """Thin adapter: read LearningSession by ID — renames learning_session_id → session_id."""
    from uuid import UUID

    from app.services.learning_sessions import get_learning_session_view

    db = kwargs.get("db")
    session_id = kwargs.get("learning_session_id")
    if not db or not session_id:
        raise TypeError("_handler_read_learning_session requires db and learning_session_id")
    if not isinstance(session_id, UUID):
        session_id = UUID(session_id)
    return get_learning_session_view(db, session_id)


def _handler_read_resource_studio_context(**kwargs: Any) -> Any:
    """Thin adapter: read ResourceStudio context — renames learning_session_id→session_id, learning_path_node_id→node_id."""
    from uuid import UUID

    from app.services.resource_studio import get_resource_studio_view

    db = kwargs.get("db")
    session_id = kwargs.get("learning_session_id")
    node_id = kwargs.get("learning_path_node_id")
    if not db or not session_id or not node_id:
        raise TypeError("_handler_read_resource_studio_context requires db, learning_session_id, learning_path_node_id")
    if not isinstance(session_id, UUID):
        session_id = UUID(session_id)
    if not isinstance(node_id, UUID):
        node_id = UUID(node_id)
    return get_resource_studio_view(db, session_id, node_id)


def _handler_create_resource_studio_version(**kwargs: Any) -> Any:
    """Thin adapter: create concept_explanation version — renames learning_session_id→session_id, learning_path_node_id→node_id."""
    from uuid import UUID

    from app.services.resource_studio import create_concept_explanation_version

    db = kwargs.get("db")
    session_id = kwargs.get("learning_session_id")
    node_id = kwargs.get("learning_path_node_id")
    title = kwargs.get("title")
    content = kwargs.get("content")
    citations = kwargs.get("citations", [])
    generation_input = kwargs.get("generation_input")
    if not db or not session_id or not node_id or not title or not content:
        raise TypeError("_handler_create_resource_studio_version requires db, learning_session_id, learning_path_node_id, title, content")
    if not isinstance(session_id, UUID):
        session_id = UUID(session_id)
    if not isinstance(node_id, UUID):
        node_id = UUID(node_id)

    # Extract agent_run_id from generation_input for cross-version traceability
    agent_run_id: UUID | None = None
    if generation_input and isinstance(generation_input, dict):
        raw = generation_input.get("agentRunId")
        if raw:
            agent_run_id = UUID(raw) if isinstance(raw, str) else raw

    parent_version_id = kwargs.get("parent_version_id")
    if parent_version_id is not None and not isinstance(parent_version_id, UUID):
        parent_version_id = UUID(parent_version_id) if isinstance(parent_version_id, str) else parent_version_id
    revision_number = kwargs.get("revision_number", 0)

    return create_concept_explanation_version(
        db, session_id, node_id,
        title=title, content=content, citations=citations,
        generation_input=generation_input,
        agent_run_id=agent_run_id,
        parent_version_id=parent_version_id,
        revision_number=revision_number,
    )
