"""Read-only health checks for the isolated judge service."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Literal

JudgeHealthStatus = Literal["healthy", "degraded", "unavailable"]


@dataclass(frozen=True)
class JudgeHealthResult:
    """Read-only readiness facts for code-lab judging."""

    status: JudgeHealthStatus
    piston_reachable: bool
    configured_runtime: str
    runtime_installed: bool
    latency_ms: int
    piston_version: str | None = None
    error: str | None = None

    def to_response_body(self) -> dict[str, Any]:
        """Return the public judge health response payload."""
        body: dict[str, Any] = {
            "status": self.status,
            "piston_reachable": self.piston_reachable,
            "configured_runtime": self.configured_runtime,
            "runtime_installed": self.runtime_installed,
            "piston_version": self.piston_version,
            "latency_ms": self.latency_ms,
        }
        if self.error:
            body["error"] = self.error
        return body


class PistonHealthChecker:
    """Read-only Piston runtime readiness checker."""

    def __init__(
            self,
            base_url: str,
            timeout_seconds: float,
            language_version: str,
            language: str = "python",
            output_limit: int = 100_000,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.language_version = language_version
        self.language = language
        self.output_limit = output_limit

    def check(self) -> JudgeHealthResult:
        """Check Piston reachability and configured runtime availability."""
        configured_runtime = self.language_version
        start = time.monotonic()
        try:
            runtimes = self._fetch_runtimes()
        except (TimeoutError, urllib.error.URLError, urllib.error.HTTPError, ValueError) as exc:
            return JudgeHealthResult(
                status="unavailable",
                piston_reachable=False,
                configured_runtime=configured_runtime,
                runtime_installed=False,
                latency_ms=_elapsed_ms(start),
                error=str(exc)[:500],
            )

        runtime_installed = _runtime_installed(
            runtimes,
            language=self.language,
            version=self.language_version,
        )
        return JudgeHealthResult(
            status="healthy" if runtime_installed else "degraded",
            piston_reachable=True,
            configured_runtime=configured_runtime,
            runtime_installed=runtime_installed,
            latency_ms=_elapsed_ms(start),
            piston_version=_extract_piston_version(runtimes),
        )

    def _fetch_runtimes(self) -> Any:
        request = urllib.request.Request(
            f"{self.base_url}/api/v2/runtimes",
            headers={"Accept": "application/json"},
            method="GET",
        )
        with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
            body = response.read(self.output_limit + 1)
        if len(body) > self.output_limit:
            raise ValueError("Piston runtimes response exceeded limit")
        return json.loads(body.decode("utf-8"))


def _runtime_installed(runtimes: Any, language: str, version: str) -> bool:
    if not isinstance(runtimes, list):
        return False
    for runtime in runtimes:
        if not isinstance(runtime, dict):
            continue
        aliases = runtime.get("aliases") or []
        names = {runtime.get("language")}
        if isinstance(aliases, list):
            names.update(alias for alias in aliases if isinstance(alias, str))
        if language in names and runtime.get("version") == version:
            return True
    return False


def _extract_piston_version(runtimes: Any) -> str | None:
    if isinstance(runtimes, dict):
        version = runtimes.get("piston_version") or runtimes.get("version")
        return version if isinstance(version, str) else None
    return None


def _elapsed_ms(start: float) -> int:
    return max(0, round((time.monotonic() - start) * 1000))
