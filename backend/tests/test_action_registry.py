"""System action registry contract."""

from __future__ import annotations

import pytest

from app.agent_runtime.action_registry import (
    ACTION_GENERATE_CONCEPT_EXPLANATION,
    require_system_action,
)
from app.agent_runtime.capabilities import LEARNING_PAGE_RESOURCE_ARTIFACT


def test_generate_concept_explanation_is_registered() -> None:
    action = require_system_action(ACTION_GENERATE_CONCEPT_EXPLANATION)

    assert action.action_type == ACTION_GENERATE_CONCEPT_EXPLANATION
    assert "node_conversation_message" in action.trigger_ref_types
    assert action.run_intent == "produce_artifact"
    assert action.mutation_scope == "resource_studio"
    assert action.capability_set == LEARNING_PAGE_RESOURCE_ARTIFACT


def test_unregistered_system_action_is_rejected() -> None:
    with pytest.raises(ValueError, match="not allowed to create agent_run"):
        require_system_action("unregistered_action")
