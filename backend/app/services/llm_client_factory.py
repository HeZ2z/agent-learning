"""Factory for the configured LLM client backend.

The backend supports two LLM backends (see ADR-0032):

- ``pi``: the default. Route completions through the pi runtime sidecar.
  Provider selection and provider credentials live in the runtime, so the
  backend does not need ``LLM_API_KEY`` for this path.
- ``openai``: the historical direct OpenAI-compatible SDK path, kept during
  the bake window as a deprecation-only rollback. It requires ``LLM_API_KEY``
  and returns ``None`` when no key is configured so callers can degrade to
  their rule-based fallbacks. The path logs one deprecation warning per
  process.

Callers only depend on the ``LLMClient`` protocol (``complete_json`` /
``complete_text``), so switching backends never changes the service code.
"""

from __future__ import annotations

import logging

import httpx

from app.core.config import settings
from app.core.deprecation import warn_legacy_openai_llm
from app.services.llm_profile_analysis import LLMClient, OpenAILLMClient
from app.services.pi_completion_client import PiCompletionClient

logger = logging.getLogger(__name__)


def build_llm_client(
    *,
    transport: httpx.BaseTransport | None = None,
) -> LLMClient | None:
    """Build the LLM client for the configured ``LLM_BACKEND``.

    ``transport`` is forwarded to :class:`PiCompletionClient` so tests can
    inject an ``httpx.MockTransport``. It is ignored on the ``openai`` path.

    Returns ``None`` only for the ``openai`` backend without an API key. The
    ``pi`` backend is usable without ``LLM_API_KEY`` because the runtime owns
    provider credentials; missing runtime configuration fails at call time,
    which preserves each caller's existing fallback semantics.
    """
    if settings.llm_backend == "pi":
        return PiCompletionClient(transport=transport)

    warn_legacy_openai_llm()
    if not settings.llm_api_key:
        return None

    try:
        return OpenAILLMClient(
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            base_url=settings.llm_base_url,
        )
    except ValueError:
        logger.warning("LLM client init failed", exc_info=True)
        return None


def get_llm_client_dependency() -> LLMClient | None:
    """FastAPI dependency that returns the configured LLM client."""
    return build_llm_client()
