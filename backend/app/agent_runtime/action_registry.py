"""Trigger/action registry for Agent runtime entry points.

``SYSTEM_ACTIONS`` is the allow-list of actions that may create an AgentRun.
``create_concept_explanation_run`` resolves its run intent, mutation scope,
trigger ref and capability set through this registry so a declared action is
always an exercised action.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.agent_runtime.capabilities import LEARNING_PAGE_RESOURCE_ARTIFACT


ACTION_GENERATE_CONCEPT_EXPLANATION = "generate_concept_explanation"


@dataclass(frozen=True)
class SystemActionDefinition:
    action_type: str
    trigger_ref_types: frozenset[str]
    run_intent: str
    mutation_scope: str
    capability_set: str


SYSTEM_ACTIONS: dict[str, SystemActionDefinition] = {
    ACTION_GENERATE_CONCEPT_EXPLANATION: SystemActionDefinition(
        action_type=ACTION_GENERATE_CONCEPT_EXPLANATION,
        trigger_ref_types=frozenset({"learning_path_node", "node_conversation_message"}),
        run_intent="produce_artifact",
        mutation_scope="resource_studio",
        capability_set=LEARNING_PAGE_RESOURCE_ARTIFACT,
    )
}


def require_system_action(action_type: str) -> SystemActionDefinition:
    try:
        return SYSTEM_ACTIONS[action_type]
    except KeyError as exc:
        raise ValueError(f"system action is not allowed to create agent_run: {action_type}") from exc
