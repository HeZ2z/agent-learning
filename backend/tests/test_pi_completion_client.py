"""Unit tests for the pi runtime completion client.

All HTTP is served by ``httpx.MockTransport``; no runtime sidecar or LLM
provider is required.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator

import httpx
import pytest

from app.core.config import settings
from app.services.pi_completion_client import (
    PiCompletionClient,
    PiCompletionConfigError,
    PiCompletionError,
)


@pytest.fixture(autouse=True)
def _runtime_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "agent_runtime_base_url", "http://runtime.test:8080/")
    monkeypatch.setattr(settings, "agent_runtime_token", "service-token")


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> PiCompletionClient:
    return PiCompletionClient(transport=httpx.MockTransport(handler))


def _stream_response(*frames: bytes) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=b"".join(frames),
    )


def _delta_frame(text: str) -> bytes:
    return f"event: delta\ndata: {json.dumps({'text': text}, ensure_ascii=False)}\n\n".encode()


def _done_frame(finish_reason: str = "stop") -> bytes:
    return (
        f"event: done\ndata: {json.dumps({'finishReason': finish_reason})}\n\n".encode()
    )


class _TrackingStream(httpx.SyncByteStream):
    """Byte stream that records when the runtime response is closed."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        yield from self._chunks

    def close(self) -> None:
        self.closed = True


# ── complete_text / complete_json ───────────────────────────────


def test_complete_text_posts_messages_and_returns_text() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"text": "回答", "finishReason": "stop"})

    result = _client(handler).complete_text(
        "问题",
        system_prompt="系统提示",
        temperature=0.3,
        max_tokens=64,
    )

    assert result == "回答"
    request = captured[0]
    assert request.url == "http://runtime.test:8080/v1/completions"
    assert request.headers["Authorization"] == "Bearer service-token"
    assert json.loads(request.content) == {
        "messages": [
            {"role": "system", "content": "系统提示"},
            {"role": "user", "content": "问题"},
        ],
        "responseFormat": "text",
        "temperature": 0.3,
        "maxTokens": 64,
    }


def test_complete_text_requires_text_in_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"finishReason": "stop"})

    with pytest.raises(PiCompletionError, match="missing text"):
        _client(handler).complete_text("问题")


@pytest.mark.parametrize(
    "text",
    [
        '```json\n{"prompts": ["先说结论"]}\n```',
        '```\n{"prompts": ["先说结论"]}\n```',
        '{"prompts": ["先说结论"]}',
    ],
)
def test_complete_json_accepts_fenced_and_plain_json(text: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": text, "finishReason": "stop"})

    assert _client(handler).complete_json("问题") == {"prompts": ["先说结论"]}


@pytest.mark.parametrize(
    "text",
    [
        "这不是 JSON",
        '["数组不是对象"]',
        "```json\nnot json\n```",
    ],
)
def test_complete_json_rejects_invalid_or_non_object_json(text: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": text, "finishReason": "stop"})

    with pytest.raises(PiCompletionError):
        _client(handler).complete_json("问题")


# ── Configuration and transport errors ──────────────────────────


def test_missing_token_raises_explicit_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "agent_runtime_token", "")

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request must be sent without a token")

    with pytest.raises(PiCompletionConfigError, match="AGENT_RUNTIME_TOKEN"):
        _client(handler).complete_text("问题")


def test_missing_base_url_raises_explicit_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "agent_runtime_base_url", "")

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request must be sent without a base URL")

    with pytest.raises(PiCompletionConfigError, match="AGENT_RUNTIME_BASE_URL"):
        _client(handler).complete_text("问题")


@pytest.mark.parametrize("status_code", [400, 401, 502])
def test_non_success_status_maps_to_completion_error(status_code: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": "nope"})

    with pytest.raises(PiCompletionError, match=f"HTTP {status_code}"):
        _client(handler).complete_text("问题")


@pytest.mark.parametrize(
    "exception",
    [
        httpx.ConnectError("connection refused"),
        httpx.ReadTimeout("read timed out"),
    ],
)
def test_transport_errors_map_to_completion_error(exception: httpx.RequestError) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exception

    with pytest.raises(PiCompletionError, match="request failed"):
        _client(handler).complete_text("问题")


# ── Streaming ───────────────────────────────────────────────────


def test_iter_text_stream_yields_deltas_until_done() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return _stream_response(
            _delta_frame("多段"),
            _delta_frame(""),
            _delta_frame("回答"),
            _done_frame(),
        )

    chunks = list(
        _client(handler).iter_text_stream(
            [
                {"role": "system", "content": "系统提示"},
                {"role": "user", "content": "问题"},
            ],
            temperature=0.7,
            max_tokens=2048,
        )
    )

    assert chunks == ["多段", "回答"]
    request = captured[0]
    assert request.url == "http://runtime.test:8080/v1/completions/stream"
    assert request.headers["Authorization"] == "Bearer service-token"
    assert request.headers["Accept"] == "text/event-stream"
    assert json.loads(request.content) == {
        "messages": [
            {"role": "system", "content": "系统提示"},
            {"role": "user", "content": "问题"},
        ],
        "responseFormat": "text",
        "temperature": 0.7,
        "maxTokens": 2048,
    }


def test_iter_text_stream_raises_on_error_frame() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _stream_response(
            _delta_frame("前半段"),
            b'event: error\ndata: {"code": "provider_error", "message": "provider request failed"}\n\n',
        )

    stream = _client(handler).iter_text_stream([{"role": "user", "content": "问题"}])

    assert next(stream) == "前半段"
    with pytest.raises(PiCompletionError, match="provider_error"):
        next(stream)


def test_iter_text_stream_raises_when_response_ends_without_done() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _stream_response(_delta_frame("没有结束帧"))

    with pytest.raises(PiCompletionError, match="without a done event"):
        list(_client(handler).iter_text_stream([{"role": "user", "content": "问题"}]))


@pytest.mark.parametrize("status_code", [400, 502])
def test_iter_text_stream_maps_http_error(status_code: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code)

    with pytest.raises(PiCompletionError, match=f"HTTP {status_code}"):
        list(_client(handler).iter_text_stream([{"role": "user", "content": "问题"}]))


@pytest.mark.parametrize(
    "exception",
    [
        httpx.ConnectError("connection refused"),
        httpx.ReadError("connection reset"),
    ],
)
def test_iter_text_stream_maps_transport_error(exception: httpx.RequestError) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exception

    with pytest.raises(PiCompletionError, match="request failed"):
        list(_client(handler).iter_text_stream([{"role": "user", "content": "问题"}]))


def test_iter_text_stream_rejects_invalid_messages() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("invalid messages must fail before sending")

    with pytest.raises(PiCompletionError, match="messages are invalid"):
        list(_client(handler).iter_text_stream([{"role": "tool", "content": "x"}]))


def test_iter_text_stream_closes_response_when_generator_is_closed() -> None:
    runtime_stream = _TrackingStream(
        [
            _delta_frame("第一段"),
            _delta_frame("第二段"),
            _done_frame(),
        ]
    )
    runtime_response = httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        stream=runtime_stream,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return runtime_response

    stream = _client(handler).iter_text_stream([{"role": "user", "content": "问题"}])
    assert next(stream) == "第一段"
    assert runtime_stream.closed is False

    stream.close()

    assert runtime_stream.closed is True
    assert runtime_response.is_closed is True
