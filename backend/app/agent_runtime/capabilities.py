"""Capability sets for bounded Agent runtime actions."""

from __future__ import annotations

from dataclasses import dataclass


LEARNING_PAGE_RESOURCE_ARTIFACT = "learning_page_resource_artifact"


@dataclass(frozen=True)
class CapabilitySet:
    name: str
    allowed_task_agents: frozenset[str]
    allowed_tools: frozenset[str]
    denied_writes: frozenset[str]


CAPABILITY_SETS: dict[str, CapabilitySet] = {
    LEARNING_PAGE_RESOURCE_ARTIFACT: CapabilitySet(
        name=LEARNING_PAGE_RESOURCE_ARTIFACT,
        allowed_task_agents=frozenset({"resource_generation_agent"}),
        allowed_tools=frozenset({
            "vector_retrieval_tool",
            "read_learning_session",
            "read_student_profile",
            "read_learning_path_node",
            "read_resource_studio_context",
            "create_resource_studio_version",
        }),
        denied_writes=frozenset({
            "student_profile_mastery",
            "learning_path",
            "learning_path_node_status",
            "backflow_signal",
            "agent_proposal",
        }),
    )
}


# Tools that mutate domain state map to the write scope checked against a
# capability set's ``denied_writes``.  Keep this list in sync with the write
# tools registered in ``tool_pool``.
TOOL_WRITE_SCOPES: dict[str, str] = {
    "create_resource_studio_version": "resource_studio",
}


def write_scope_for_tool(tool_name: str) -> str | None:
    """Return the write scope for *tool_name*, or ``None`` for read tools."""
    return TOOL_WRITE_SCOPES.get(tool_name)


def require_capability_set(name: str) -> CapabilitySet:
    try:
        return CAPABILITY_SETS[name]
    except KeyError as exc:
        raise ValueError(f"unknown capability set: {name}") from exc
