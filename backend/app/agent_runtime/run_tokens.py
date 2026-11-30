"""Run-scoped credentials for the internal Agent runtime API.

The credential is deterministic and stateless::

    token = hex(HMAC-SHA256(secret, str(run_id)))

It is bound to exactly one ``AgentRun`` and is only ever compared against the
run id that arrived with the request.  Deployments that expose the internal
Agent API must configure ``AGENT_RUN_TOKEN_SECRET``; without it both issuing
and verifying raise :class:`RunTokenNotConfiguredError` so the API can answer
503 instead of silently accepting requests.
"""

from __future__ import annotations

import hashlib
import hmac
from uuid import UUID

from app.core.config import settings


class RunTokenNotConfiguredError(RuntimeError):
    """Raised when ``AGENT_RUN_TOKEN_SECRET`` is not configured."""


def _require_secret() -> str:
    secret = settings.agent_run_token_secret
    if not secret:
        raise RunTokenNotConfiguredError(
            "AGENT_RUN_TOKEN_SECRET must be configured to use run-scoped credentials"
        )
    return secret


def issue_run_token(run_id: UUID | str) -> str:
    """Return the run-scoped token for *run_id*.

    Raises :class:`RunTokenNotConfiguredError` when the deployment secret is
    missing.
    """
    secret = _require_secret()
    message = str(run_id).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_run_token(run_id: UUID | str, token: str | None) -> bool:
    """Compare *token* with the expected credential in constant time.

    A missing token is never valid.  Raises
    :class:`RunTokenNotConfiguredError` when the deployment secret is missing
    so callers can distinguish misconfiguration from an invalid credential.
    """
    if not token:
        return False
    expected = issue_run_token(run_id)
    return hmac.compare_digest(expected, token)
