"""Default backend cutover and legacy rollback tests.

The production defaults are ``pi`` for both run dispatch and LLM transport.
``tests/conftest.py`` pins the legacy backends for the historical behavioral
suite; this module verifies the new defaults, the explicit rollback values, and
the once-per-process deprecation warnings.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Iterator
from uuid import uuid4

import pytest

from app.agent_runtime import dispatch, llm_call
from app.core import deprecation
from app.core.config import Settings, settings
from app.services.llm_client_factory import build_llm_client
from app.services.llm_profile_analysis import OpenAILLMClient
from app.services.pi_completion_client import PiCompletionClient

_BACKEND_ENV_VARS = (
    "LLM_BACKEND",
    "AGENT_RUNTIME_BACKEND",
    "AGENT_RUNTIME_ACTION_BACKENDS",
)


@pytest.fixture(autouse=True)
def _reset_deprecation_guards() -> Iterator[None]:
    deprecation.reset_deprecation_warnings()
    yield
    deprecation.reset_deprecation_warnings()


def _clear_backend_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _BACKEND_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


# ── Defaults ─────────────────────────────────────────────────────


def test_settings_class_defaults_use_pi_backends() -> None:
    assert Settings.model_fields["llm_backend"].default == "pi"
    assert Settings.model_fields["agent_runtime_backend"].default == "pi"


def test_settings_default_to_pi_without_env_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_backend_env(monkeypatch)

    resolved = Settings(_env_file=None)

    assert resolved.llm_backend == "pi"
    assert resolved.agent_runtime_backend == "pi"
    assert resolved.agent_runtime_action_backends == {}
    assert resolved.agent_runtime_dispatch_fallback is True

    monkeypatch.setattr(
        settings, "agent_runtime_backend", resolved.agent_runtime_backend
    )
    monkeypatch.setattr(
        settings,
        "agent_runtime_action_backends",
        resolved.agent_runtime_action_backends,
    )
    assert dispatch.resolve_backend("generate_concept_explanation") == "pi"


# ── Rollback overrides ───────────────────────────────────────────


def test_default_dispatch_selects_pi(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        settings,
        "agent_runtime_backend",
        Settings.model_fields["agent_runtime_backend"].default,
    )
    monkeypatch.setattr(settings, "agent_runtime_action_backends", {})
    dispatched: list[str] = []
    monkeypatch.setattr(
        dispatch,
        "_dispatch_pi",
        lambda *args, **kwargs: dispatched.append("pi"),
    )
    monkeypatch.setattr(
        dispatch,
        "_dispatch_python",
        lambda *args, **kwargs: pytest.fail("default dispatch must use pi"),
    )

    run = SimpleNamespace(id=uuid4(), action_type="generate_concept_explanation")
    task = SimpleNamespace(
        id=uuid4(),
        task_name="generate_concept_explanation",
    )

    dispatch.dispatch_agent_task(None, run=run, task=task, async_task=None)

    assert dispatched == ["pi"]


def test_explicit_python_backend_rollback_uses_python(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "python")
    monkeypatch.setattr(settings, "agent_runtime_action_backends", {})

    assert dispatch.resolve_backend("generate_concept_explanation") == "python"
    assert dispatch.resolve_backend("anything_else") == "python"


def test_action_override_still_wins_over_python_rollback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "python")
    monkeypatch.setattr(
        settings,
        "agent_runtime_action_backends",
        {"generate_concept_explanation": "pi"},
    )

    assert dispatch.resolve_backend("generate_concept_explanation") == "pi"
    assert dispatch.resolve_backend("anything_else") == "python"


def test_action_override_can_roll_one_action_back_to_python(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "pi")
    monkeypatch.setattr(
        settings,
        "agent_runtime_action_backends",
        {"generate_concept_explanation": "python"},
    )

    assert dispatch.resolve_backend("generate_concept_explanation") == "python"
    assert dispatch.resolve_backend("anything_else") == "pi"


# ── LLM client factory ───────────────────────────────────────────


def test_default_llm_client_is_pi(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        settings,
        "llm_backend",
        Settings.model_fields["llm_backend"].default,
    )

    assert isinstance(build_llm_client(), PiCompletionClient)


def test_openai_rollback_requires_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "llm_backend", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "")

    assert build_llm_client() is None

    monkeypatch.setattr(settings, "llm_api_key", "sk-test")

    assert isinstance(build_llm_client(), OpenAILLMClient)


# ── Deprecation warnings ─────────────────────────────────────────


def test_python_dispatch_logs_deprecation_once(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(settings, "agent_runtime_backend", "python")
    monkeypatch.setattr(settings, "agent_runtime_action_backends", {})
    monkeypatch.setattr(dispatch, "_dispatch_python", lambda *args, **kwargs: None)
    run = SimpleNamespace(id=uuid4(), action_type="generate_concept_explanation")
    task = SimpleNamespace(
        id=uuid4(),
        task_name="generate_concept_explanation",
    )
    caplog.set_level(logging.WARNING)

    dispatch.dispatch_agent_task(None, run=run, task=task, async_task=None)
    dispatch.dispatch_agent_task(None, run=run, task=task, async_task=None)

    messages = [
        record.message
        for record in caplog.records
        if "legacy python agent worker path is deprecated" in record.message
    ]
    assert messages == [
        "legacy python agent worker path is deprecated; scheduled for removal "
        "after the pi bake window"
    ]


def test_openai_llm_logs_deprecation_once_across_construction_points(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(settings, "llm_backend", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(
        llm_call,
        "_call_openai_json_completion",
        lambda **kwargs: {"ok": True},
    )
    caplog.set_level(logging.WARNING)

    build_llm_client()
    build_llm_client()
    llm_call.call_json_completion(
        system_prompt="system",
        user_payload="{}",
        temperature=0.0,
        max_tokens=16,
    )

    messages = [
        record.message
        for record in caplog.records
        if "LLM_BACKEND=openai is deprecated" in record.message
    ]
    assert len(messages) == 1
    assert messages[0].startswith("LLM_BACKEND=openai is deprecated; default is pi")
