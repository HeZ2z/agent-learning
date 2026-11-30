"""Shared structured-JSON completion helper for governance agents.

Governance policy stays in Python: this module performs exactly one LLM
completion and returns its parsed JSON object. The backend selects the
transport with ``LLM_BACKEND``:

- ``pi`` (default): the same request through the pi runtime
  ``POST /v1/completions`` endpoint. Provider credentials live in the runtime,
  so ``LLM_API_KEY`` is not required on the backend for this path.
- ``openai``: the historical direct OpenAI-compatible SDK call, kept during
  the bake window as a deprecation-only rollback. It logs one deprecation
  warning per process.

Callers keep their own structured-field validation, timeout choice, and
failure semantics. Prompts, payloads, and completions are never logged here.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.core.config import settings
from app.core.deprecation import warn_legacy_openai_llm
from app.services.pi_completion_client import (
    PiCompletionClient,
    PiCompletionConfigError,
    PiCompletionError,
)


class LLMCompletionTransientError(PiCompletionError):
    """Retryable governance LLM failure (transport, 429, 5xx, bad JSON).

    Raised only for the pi path; the OpenAI path keeps the SDK's native
    exception types so existing retry classification is unchanged. It
    subclasses :class:`PiCompletionError` so callers can still catch runtime
    completion failures with one type.
    """


def call_json_completion(
    *,
    system_prompt: str,
    user_payload: str,
    temperature: float,
    max_tokens: int,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Run one structured JSON completion on the configured backend.

    ``user_payload`` must already be serialized JSON so both transports send
    byte-for-byte the same message content. The returned object is parsed but
    not schema-validated; callers own field-level validation.
    """
    if settings.llm_backend == "pi":
        return _call_pi_json_completion(
            system_prompt=system_prompt,
            user_payload=user_payload,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout_seconds=timeout_seconds,
        )

    warn_legacy_openai_llm()
    return _call_openai_json_completion(
        system_prompt=system_prompt,
        user_payload=user_payload,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout_seconds=timeout_seconds,
    )


def _call_pi_json_completion(
    *,
    system_prompt: str,
    user_payload: str,
    temperature: float,
    max_tokens: int,
    timeout_seconds: float | None,
) -> dict[str, Any]:
    timeout = httpx.Timeout(timeout_seconds) if timeout_seconds is not None else None
    client = PiCompletionClient(timeout=timeout)
    try:
        return client.complete_json(
            user_payload,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except PiCompletionError as exc:
        # Mirror the OpenAI path's retry taxonomy: configuration errors and
        # 4xx responses are permanent; transport errors, 429, 5xx, and
        # malformed JSON are transient. Governance workers retry the latter
        # through their existing Celery policy.
        if _is_retryable_pi_error(exc):
            raise LLMCompletionTransientError(
                f"pi runtime completion failed: {exc}",
                status_code=exc.status_code,
            ) from exc
        raise


def _is_retryable_pi_error(exc: PiCompletionError) -> bool:
    if isinstance(exc, PiCompletionConfigError):
        return False
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        # Transport failure, malformed response envelope, or invalid JSON.
        return True
    return status_code == 429 or status_code >= 500


def _call_openai_json_completion(
    *,
    system_prompt: str,
    user_payload: str,
    temperature: float,
    max_tokens: int,
    timeout_seconds: float | None,
) -> dict[str, Any]:
    # Imported inside the function so tests can keep patching
    # ``openai.OpenAI`` and so the pi path never needs an OpenAI client.
    from openai import OpenAI

    client = OpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url or None,
        timeout=timeout_seconds,
    )
    response = client.chat.completions.create(
        model=settings.llm_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_payload},
        ],
        temperature=temperature,
        max_tokens=max_tokens,
        response_format={"type": "json_object"},
    )
    raw = response.choices[0].message.content or ""
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("LLM returned non-object JSON")
    return parsed
