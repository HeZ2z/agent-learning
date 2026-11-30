"""Judge health endpoint and Piston runtime readiness tests."""

from __future__ import annotations

import json
import urllib.error
from typing import Any

from fastapi import Response

from app.api.routes.health import judge_health_check
from app.services.judge_health import JudgeHealthResult, PistonHealthChecker
from scripts.check_piston_runtime import main as check_piston_runtime_main


class FakeResponse:
    def __init__(self, payload: Any) -> None:
        self.payload = payload

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self, size: int = -1) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


class FakeChecker:
    def __init__(self, result: JudgeHealthResult) -> None:
        self.result = result

    def check(self) -> JudgeHealthResult:
        return self.result


def test_piston_health_checker_reports_healthy_when_runtime_installed(
        monkeypatch,
) -> None:
    def fake_urlopen(request: object, timeout: float) -> FakeResponse:
        assert timeout == 3.0
        assert "/api/v2/runtimes" in request.full_url
        return FakeResponse(
            [
                {
                    "language": "python",
                    "version": "3.11.0",
                    "aliases": ["py"],
                }
            ]
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    result = PistonHealthChecker(
        base_url="http://piston:2000",
        timeout_seconds=3.0,
        language_version="3.11.0",
    ).check()

    assert result.status == "healthy"
    assert result.piston_reachable is True
    assert result.configured_runtime == "3.11.0"
    assert result.runtime_installed is True
    assert result.latency_ms is not None


def test_piston_health_checker_reports_degraded_when_runtime_missing(
        monkeypatch,
) -> None:
    def fake_urlopen(request: object, timeout: float) -> FakeResponse:
        return FakeResponse(
            [
                {
                    "language": "python",
                    "version": "3.10.0",
                    "aliases": ["py"],
                }
            ]
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    result = PistonHealthChecker(
        base_url="http://piston:2000",
        timeout_seconds=3.0,
        language_version="3.11.0",
    ).check()

    assert result.status == "degraded"
    assert result.piston_reachable is True
    assert result.runtime_installed is False


def test_piston_health_checker_reports_unavailable_when_piston_unreachable(
        monkeypatch,
) -> None:
    def fake_urlopen(request: object, timeout: float) -> FakeResponse:
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    result = PistonHealthChecker(
        base_url="http://piston:2000",
        timeout_seconds=3.0,
        language_version="3.11.0",
    ).check()

    assert result.status == "unavailable"
    assert result.piston_reachable is False
    assert result.runtime_installed is False
    assert "connection refused" in result.error


def test_judge_health_route_returns_200_only_for_healthy() -> None:
    healthy_response = Response()
    healthy = judge_health_check(
        healthy_response,
        FakeChecker(
            JudgeHealthResult(
                status="healthy",
                piston_reachable=True,
                configured_runtime="3.11.0",
                runtime_installed=True,
                latency_ms=12,
            )
        )
    )

    degraded_response = Response()
    degraded = judge_health_check(
        degraded_response,
        FakeChecker(
            JudgeHealthResult(
                status="degraded",
                piston_reachable=True,
                configured_runtime="3.11.0",
                runtime_installed=False,
                latency_ms=12,
            )
        )
    )

    assert healthy_response.status_code == 200
    assert healthy["status"] == "healthy"
    assert degraded_response.status_code == 503
    assert degraded["status"] == "degraded"


def test_check_piston_runtime_script_exits_zero_only_when_healthy(capsys) -> None:
    class HealthyChecker:
        def __init__(self, **kwargs: object) -> None:
            assert kwargs["base_url"] == "http://piston:2000"
            assert kwargs["language_version"] == "3.11.0"

        def check(self) -> JudgeHealthResult:
            return JudgeHealthResult(
                status="healthy",
                piston_reachable=True,
                configured_runtime="3.11.0",
                runtime_installed=True,
                latency_ms=12,
            )

    exit_code = check_piston_runtime_main(
        ["--base-url", "http://piston:2000", "--runtime-version", "3.11.0"],
        checker_factory=HealthyChecker,
    )

    assert exit_code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "healthy"

    class DegradedChecker:
        def __init__(self, **kwargs: object) -> None:
            pass

        def check(self) -> JudgeHealthResult:
            return JudgeHealthResult(
                status="degraded",
                piston_reachable=True,
                configured_runtime="3.11.0",
                runtime_installed=False,
                latency_ms=12,
            )

    exit_code = check_piston_runtime_main([], checker_factory=DegradedChecker)

    assert exit_code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "degraded"
