"""Integration tests for unified API error envelope.

Expected error envelope: { "error": str, "message": str, "details": dict }
"""
from contextlib import asynccontextmanager
from typing import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from app.db.base import Base
from app.main import create_app


@pytest.fixture(scope="module")
def session_factory() -> Iterator[sessionmaker[Session]]:
    """SQLite in-memory session factory for DB-backed tests."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Create a TestClient with a no-op lifespan for routing/validation tests."""
    app = create_app()

    @asynccontextmanager
    async def _noop_lifespan(_app: FastAPI):
        yield

    app.router.lifespan_context = _noop_lifespan

    with TestClient(app) as tc:
        yield tc


# ── Routing-level tests (no DB) ──────────────────────────────────────

def test_unknown_route_returns_unified_error_envelope(client: TestClient):
    response = client.get("/api/v1/nope")
    assert response.status_code == 404
    body = response.json()
    assert body.keys() == {"error", "message", "details"}
    assert body["error"] == "API_PATH_NOT_FOUND"


def test_request_validation_returns_422_with_error_envelope(client: TestClient):
    response = client.post("/api/v1/learning-sessions", json={})
    assert response.status_code == 422
    body = response.json()
    assert body.keys() == {"error", "message", "details"}
    assert body["error"] == "REQUEST_VALIDATION_FAILED"


def test_nonexistent_path_returns_api_path_not_found(client: TestClient):
    response = client.get("/api/v1/completely-nonexistent-path")
    assert response.status_code == 404
    body = response.json()
    assert body["error"] == "API_PATH_NOT_FOUND"


# ── Resource-level tests (with DB) ───────────────────────────────────

@pytest.fixture(scope="module")
def db_client(session_factory: sessionmaker[Session]) -> TestClient:
    """Create a TestClient with a real DB session for resource-level 404 tests."""
    from app.db.session import get_db_session

    app = create_app()

    @asynccontextmanager
    async def _noop_lifespan(_app: FastAPI):
        yield

    app.router.lifespan_context = _noop_lifespan

    def _override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def test_nonexistent_session_returns_unified_404(db_client: TestClient):
    response = db_client.get("/api/v1/learning-sessions/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    body = response.json()
    assert body.keys() == {"error", "message", "details"}
    assert body["error"] == "LEARNING_SESSION_NOT_FOUND"


def test_nonexistent_task_returns_task_not_found(db_client: TestClient):
    response = db_client.get("/api/v1/tasks/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    body = response.json()
    assert body["error"] == "TASK_NOT_FOUND"
