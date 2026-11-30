"""Shared test fixtures for backend tests."""
import os

import pytest


@pytest.fixture(autouse=True)
def _pin_legacy_backends(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the pre-cutover backends for the existing behavioral suite.

    Production defaults are now ``pi`` for both the run dispatcher and the LLM
    transport. Existing tests assert the legacy ``python``/``openai`` behavior
    (and the rollback contract), so they opt in explicitly here. pi-specific
    tests override these attributes inside the test body.
    """
    from app.core.config import settings

    monkeypatch.setattr(settings, "agent_runtime_backend", "python")
    monkeypatch.setattr(settings, "llm_backend", "openai")


@pytest.fixture(autouse=True)
def _init_course_fact_loader() -> None:
    """Initialize the CourseFactLoader singleton once per test session.

    Called automatically before any test that depends on path planning,
    resource generation, or any code path that reads course fact nodes.
    """
    from app.services.course_fact_loader import (
        init_course_fact_loader,
        reset_course_fact_loader,
    )
    from app.services.knowledge_source_loader import (
        init_knowledge_source_loader,
        reset_knowledge_source_loader,
    )

    course_fact_dir = os.path.normpath(
        os.path.join(os.path.dirname(__file__), "..", "course_fact_source")
    )
    reset_course_fact_loader()
    reset_knowledge_source_loader()
    course_fact_loader = init_course_fact_loader(course_fact_dir)
    init_knowledge_source_loader(
        course_fact_dir, course_fact_loader=course_fact_loader
    )
    yield
    reset_course_fact_loader()
    reset_knowledge_source_loader()
