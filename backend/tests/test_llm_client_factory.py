"""Unit tests for the LLM client backend factory."""

from __future__ import annotations

import httpx
import pytest

from app.core.config import settings
from app.services import llm_client_factory
from app.services.llm_client_factory import (
    build_llm_client,
    get_llm_client_dependency,
)
from app.services.llm_profile_analysis import OpenAILLMClient
from app.services.pi_completion_client import PiCompletionClient


@pytest.fixture(autouse=True)
def _runtime_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "agent_runtime_base_url", "http://runtime.test:8080/")
    monkeypatch.setattr(settings, "agent_runtime_token", "service-token")


@pytest.mark.parametrize("api_key", ["", "sk-configured"])
def test_pi_backend_returns_runtime_client_without_backend_key(
    monkeypatch: pytest.MonkeyPatch,
    api_key: str,
) -> None:
    monkeypatch.setattr(settings, "llm_backend", "pi")
    monkeypatch.setattr(settings, "llm_api_key", api_key)

    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"text": "pi text", "finishReason": "stop"})

    client = build_llm_client(transport=httpx.MockTransport(handler))

    assert isinstance(client, PiCompletionClient)
    assert client.complete_text("hello") == "pi text"
    assert len(captured) == 1
    assert captured[0].url == "http://runtime.test:8080/v1/completions"


def test_openai_backend_returns_openai_client_when_key_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "llm_backend", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "sk-test")
    monkeypatch.setattr(settings, "llm_model", "test-model")

    client = build_llm_client()

    assert isinstance(client, OpenAILLMClient)
    assert client._model == "test-model"  # type: ignore[reportPrivateUsage]


def test_openai_backend_returns_none_without_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "llm_backend", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "")

    assert build_llm_client() is None


def test_dependency_delegates_to_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = object()
    monkeypatch.setattr(llm_client_factory, "build_llm_client", lambda: sentinel)

    assert get_llm_client_dependency() is sentinel
