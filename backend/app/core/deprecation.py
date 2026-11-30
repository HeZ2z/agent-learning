"""One-time process-level warnings for the legacy backend paths.

The defaults switched to pi. Operators may still roll back to
``AGENT_RUNTIME_BACKEND=python`` and ``LLM_BACKEND=openai`` during the bake
window, but each legacy path warns at most once per process so a rollback is
visible in the logs without flooding request logs.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_warned_legacy_python_dispatch = False
_warned_legacy_openai_llm = False


def warn_legacy_python_dispatch() -> None:
    """Warn once per process that the python dispatch path is deprecated."""
    global _warned_legacy_python_dispatch
    if _warned_legacy_python_dispatch:
        return
    _warned_legacy_python_dispatch = True
    logger.warning(
        "legacy python agent worker path is deprecated; scheduled for removal "
        "after the pi bake window"
    )


def warn_legacy_openai_llm() -> None:
    """Warn once per process that ``LLM_BACKEND=openai`` is deprecated."""
    global _warned_legacy_openai_llm
    if _warned_legacy_openai_llm:
        return
    _warned_legacy_openai_llm = True
    logger.warning(
        "LLM_BACKEND=openai is deprecated; default is pi. Set LLM_BACKEND=pi to "
        "use the runtime completions path; the openai path is scheduled for "
        "removal after the pi bake window"
    )


def reset_deprecation_warnings() -> None:
    """Reset the once-per-process guards so tests can observe the warnings."""
    global _warned_legacy_python_dispatch, _warned_legacy_openai_llm
    _warned_legacy_python_dispatch = False
    _warned_legacy_openai_llm = False
