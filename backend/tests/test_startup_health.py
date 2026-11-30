"""Startup health check tests for database and Piston readiness."""

import asyncio
import logging
from unittest.mock import MagicMock

import pytest


def test_create_app_succeeds_when_db_reachable(monkeypatch) -> None:
    """App factory creates an app when the database connection is healthy."""

    def fake_check(session):
        return True, "ok"

    monkeypatch.setattr(
        "app.db.health.check_database_connection",
        fake_check,
    )
    monkeypatch.setattr(
        "app.db.session.session_factory",
        MagicMock(),
    )
    monkeypatch.setattr(
        "app.services.judge_health.PistonHealthChecker",
        MagicMock(),
    )

    from app.main import create_app

    app = create_app()
    assert app is not None
    assert app.title == "Agent Learning Backend"


def test_startup_exits_when_db_unreachable(monkeypatch) -> None:
    """Process exits when the database is unreachable at startup."""

    def fake_check(session):
        return False, "OperationalError"

    monkeypatch.setattr(
        "app.db.health.check_database_connection",
        fake_check,
    )
    monkeypatch.setattr(
        "app.db.session.session_factory",
        MagicMock(),
    )

    from app.main import lifespan
    from fastapi import FastAPI

    async def drive():
        async with lifespan(FastAPI()):
            pass

    with pytest.raises(SystemExit) as exc_info:
        asyncio.run(drive())

    assert exc_info.value.code == 1


def test_startup_warns_when_piston_unreachable(monkeypatch, caplog) -> None:
    """Startup logs a warning but continues when Piston is unreachable."""

    def fake_check(session):
        return True, "ok"

    monkeypatch.setattr(
        "app.db.health.check_database_connection",
        fake_check,
    )
    monkeypatch.setattr(
        "app.db.session.session_factory",
        MagicMock(),
    )

    from app.services.judge_health import JudgeHealthResult

    class UnreachablePistonChecker:
        def __init__(self, **kwargs):
            pass

        def check(self):
            return JudgeHealthResult(
                status="unavailable",
                piston_reachable=False,
                configured_runtime="3.11.0",
                runtime_installed=False,
                latency_ms=0,
                error="connection refused",
            )

    monkeypatch.setattr(
        "app.services.judge_health.PistonHealthChecker",
        UnreachablePistonChecker,
    )

    from app.main import lifespan
    from fastapi import FastAPI

    caplog.set_level(logging.WARNING)

    async def drive():
        async with lifespan(FastAPI()):
            pass

    asyncio.run(drive())

    warning_messages = [
        r.message for r in caplog.records if r.levelno >= logging.WARNING
    ]
    assert any("not reachable" in msg for msg in warning_messages), (
        f"Expected Piston warning not found in: {warning_messages}"
    )


def test_startup_practice_config_consistency_validated() -> None:
    """Production startup initializes both loaders and validates practice config consistency."""
    import os
    from app.services.practice_config import init_practice_config_loader, reset_practice_config_loader
    from app.services.course_fact_loader import init_course_fact_loader, reset_course_fact_loader

    course_fact_dir = os.path.normpath(
        os.path.join(os.path.dirname(__file__), "..", "course_fact_source")
    )

    reset_practice_config_loader()
    reset_course_fact_loader()
    try:
        practice_loader = init_practice_config_loader(course_fact_dir)
        loader = init_course_fact_loader(course_fact_dir, practice_config_loader=practice_loader)
        assert loader.node_count == 11
    finally:
        reset_practice_config_loader()
        reset_course_fact_loader()


def test_startup_succeeds_when_piston_healthy(monkeypatch, caplog) -> None:
    """Startup logs info when Piston is healthy, no warnings."""

    def fake_check(session):
        return True, "ok"

    monkeypatch.setattr(
        "app.db.health.check_database_connection",
        fake_check,
    )
    monkeypatch.setattr(
        "app.db.session.session_factory",
        MagicMock(),
    )

    from app.services.judge_health import JudgeHealthResult

    class HealthyPistonChecker:
        def __init__(self, **kwargs):
            pass

        def check(self):
            return JudgeHealthResult(
                status="healthy",
                piston_reachable=True,
                configured_runtime="3.11.0",
                runtime_installed=True,
                latency_ms=12,
                piston_version="2.0.0",
            )

    monkeypatch.setattr(
        "app.services.judge_health.PistonHealthChecker",
        HealthyPistonChecker,
    )

    from app.main import lifespan
    from fastapi import FastAPI

    with caplog.at_level(logging.INFO):
        async def drive():
            async with lifespan(FastAPI()):
                pass

        asyncio.run(drive())

    warning_messages = [
        r.message for r in caplog.records if r.levelno >= logging.WARNING
    ]
    assert len(warning_messages) == 0, f"Unexpected warnings: {warning_messages}"
