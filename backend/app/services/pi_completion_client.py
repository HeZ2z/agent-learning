"""HTTP client for the pi runtime sidecar completion endpoints.

The runtime sidecar exposes two stateless completion endpoints (ADR-0032):

- ``POST /v1/completions``: returns ``{ text, finishReason, usage? }``
- ``POST /v1/completions/stream``: SSE with ``delta`` / ``done`` / ``error``

Both use the service-level ``AGENT_RUNTIME_TOKEN`` Bearer token. This module
is the shared client for backend features that are being migrated from direct
OpenAI SDK calls to the pi runtime. It only depends on ``httpx`` (already an
OpenAI SDK dependency) and never logs prompts, completions, or tokens.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence

import httpx

from app.core.config import settings

COMPLETIONS_PATH = "/v1/completions"
COMPLETIONS_STREAM_PATH = "/v1/completions/stream"

# Connection setup is bounded; the read timeout applies per read so a long
# stream that keeps producing deltas is not cut off by a total deadline.
DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=10.0)

_ALLOWED_ROLES = frozenset({"system", "user", "assistant"})

_FENCED_JSON_RE = re.compile(
    r"^```[ \t]*(?:json)?[ \t]*\r?\n?(.*?)\r?\n?[ \t]*```$",
    re.IGNORECASE | re.DOTALL,
)

# Tests inject an ``httpx.MockTransport`` here so no runtime sidecar is
# required. Production leaves this as ``None``.
_http_transport: httpx.BaseTransport | None = None


class PiCompletionError(Exception):
    """Raised when the pi runtime completion capability fails.

    ``status_code`` is populated for explicit non-200 runtime responses so
    callers can distinguish permanent 4xx failures from transient 429/5xx
    failures. It stays ``None`` for transport and response-parsing errors.
    """

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class PiCompletionConfigError(PiCompletionError):
    """Raised when the runtime URL or service token is not configured."""


class PiCompletionClient:
    """Client for the pi runtime's stateless completion endpoints.

    ``base_url`` and ``token`` default to the runtime settings. ``transport``
    and ``timeout`` are injectable so tests never need a live sidecar.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout: httpx.Timeout | None = None,
    ) -> None:
        self._base_url = base_url
        self._token = token
        self._transport = transport
        self._timeout = timeout or DEFAULT_TIMEOUT

    # ── Non-streaming completions ────────────────────────────────

    def complete_text(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """Return the model's plain-text completion for *prompt*."""
        result = self._post_completion(
            _build_messages(prompt, system_prompt),
            response_format="text",
            temperature=temperature,
            max_tokens=max_tokens,
        )
        text = result.get("text")
        if not isinstance(text, str):
            raise PiCompletionError("pi runtime completion response is missing text")
        return text

    def complete_json(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, object]:
        """Return a JSON object completion, accepting fenced JSON text.

        The signature is a superset of
        :class:`app.services.llm_profile_analysis.LLMClient` so later features
        can share this client.
        """
        result = self._post_completion(
            _build_messages(prompt, system_prompt),
            response_format="json",
            temperature=temperature,
            max_tokens=max_tokens,
        )
        text = result.get("text")
        if not isinstance(text, str):
            raise PiCompletionError("pi runtime completion response is missing text")
        return _parse_json_object_text(text)

    # ── Streaming completions ───────────────────────────────────

    def iter_text_stream(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Iterator[str]:
        """Yield text deltas from ``POST /v1/completions/stream``.

        The HTTP response is closed when the generator finishes, raises, or is
        closed by the caller (for example when a turn is stopped), which lets
        the runtime abort the upstream provider request.
        """
        normalized = _normalize_messages(messages)
        base_url, token = self._resolve_connection()
        payload: dict[str, object] = {
            "messages": normalized,
            "responseFormat": "text",
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["maxTokens"] = max_tokens

        try:
            with httpx.Client(
                timeout=self._timeout,
                transport=self._transport_for_request(),
            ) as client:
                with client.stream(
                    "POST",
                    f"{base_url}{COMPLETIONS_STREAM_PATH}",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "text/event-stream",
                    },
                ) as response:
                    if response.status_code != 200:
                        # Drain the body so the connection can be released
                        # before surfacing the failure.
                        response.read()
                        raise PiCompletionError(
                            "pi runtime completion stream failed: "
                            f"HTTP {response.status_code}",
                            status_code=response.status_code,
                        )
                    yield from _iter_stream_events(response)
        except PiCompletionError:
            raise
        except httpx.RequestError as exc:
            raise PiCompletionError(
                f"pi runtime completion stream request failed: {exc}"
            ) from exc

    # ── HTTP plumbing ───────────────────────────────────────────

    def _post_completion(
        self,
        messages: list[dict[str, str]],
        *,
        response_format: str,
        temperature: float | None,
        max_tokens: int | None,
    ) -> dict[str, object]:
        base_url, token = self._resolve_connection()
        payload: dict[str, object] = {
            "messages": messages,
            "responseFormat": response_format,
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["maxTokens"] = max_tokens

        try:
            with httpx.Client(
                timeout=self._timeout,
                transport=self._transport_for_request(),
            ) as client:
                response = client.post(
                    f"{base_url}{COMPLETIONS_PATH}",
                    json=payload,
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.RequestError as exc:
            raise PiCompletionError(
                f"pi runtime completion request failed: {exc}"
            ) from exc

        if response.status_code != 200:
            raise PiCompletionError(
                f"pi runtime completion failed: HTTP {response.status_code}",
                status_code=response.status_code,
            )
        return _read_json_object(response.text, context="completion response")

    def _resolve_connection(self) -> tuple[str, str]:
        token = self._token if self._token is not None else settings.agent_runtime_token
        if not token:
            raise PiCompletionConfigError(
                "pi runtime token is not configured (AGENT_RUNTIME_TOKEN)"
            )
        base_url = (
            self._base_url
            if self._base_url is not None
            else settings.agent_runtime_base_url
        )
        if not base_url:
            raise PiCompletionConfigError(
                "pi runtime base URL is not configured (AGENT_RUNTIME_BASE_URL)"
            )
        return base_url.rstrip("/"), token

    def _transport_for_request(self) -> httpx.BaseTransport | None:
        if self._transport is not None:
            return self._transport
        return _http_transport


# ── Request/response helpers ────────────────────────────────────


def _build_messages(
    prompt: str,
    system_prompt: str | None,
) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    return messages


def _normalize_messages(
    messages: Sequence[Mapping[str, str]],
) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for message in messages:
        role = message.get("role")
        content = message.get("content")
        if role not in _ALLOWED_ROLES or not isinstance(content, str):
            raise PiCompletionError("pi runtime completion messages are invalid")
        normalized.append({"role": role, "content": content})
    return normalized


def _iter_stream_events(response: httpx.Response) -> Iterator[str]:
    """Parse the completion SSE stream and yield text deltas."""
    saw_done = False
    for event_name, data in _iter_sse_events(response):
        if event_name == "delta":
            payload = _read_json_object(data, context="delta frame")
            text = payload.get("text")
            if isinstance(text, str) and text:
                yield text
        elif event_name == "done":
            saw_done = True
            break
        elif event_name == "error":
            payload = _read_json_object(data, context="error frame")
            code = payload.get("code") or "provider_error"
            message = payload.get("message") or "provider request failed"
            raise PiCompletionError(
                f"pi runtime completion failed: {code}: {message}"
            )
        # Unknown frames (such as keepalives) are ignored for forward
        # compatibility.
    if not saw_done:
        raise PiCompletionError(
            "pi runtime completion stream ended without a done event"
        )


def _iter_sse_events(response: httpx.Response) -> Iterator[tuple[str, str]]:
    """Yield ``(event, data)`` pairs from an SSE response."""
    event_name = ""
    data_lines: list[str] = []
    for raw_line in response.iter_lines():
        line = raw_line.rstrip("\r")
        if not line:
            if event_name or data_lines:
                yield event_name or "message", "\n".join(data_lines)
            event_name = ""
            data_lines = []
            continue
        if line.startswith(":"):
            # Comment/keepalive line.
            continue
        field, separator, value = line.partition(":")
        if separator and value.startswith(" "):
            value = value[1:]
        if field == "event":
            event_name = value
        elif field == "data":
            data_lines.append(value)
    if event_name or data_lines:
        yield event_name or "message", "\n".join(data_lines)


def _read_json_object(raw: str, *, context: str) -> dict[str, object]:
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise PiCompletionError(
            f"pi runtime returned invalid JSON for {context}"
        ) from exc
    if not isinstance(parsed, dict):
        raise PiCompletionError(
            f"pi runtime returned a non-object JSON payload for {context}"
        )
    return parsed


def _parse_json_object_text(text: str) -> dict[str, object]:
    """Parse JSON text, stripping a single surrounding Markdown code fence."""
    cleaned = text.strip()
    fenced = _FENCED_JSON_RE.match(cleaned)
    if fenced is not None:
        cleaned = fenced.group(1).strip()
    try:
        parsed = json.loads(cleaned)
    except (TypeError, ValueError) as exc:
        raise PiCompletionError(
            "pi runtime completion JSON text is not valid JSON"
        ) from exc
    if not isinstance(parsed, dict):
        raise PiCompletionError(
            "pi runtime completion JSON text is not a JSON object"
        )
    return parsed
