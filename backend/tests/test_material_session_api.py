"""Route-level tests for material-session LLM wiring."""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import material_session as material_session_route
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler: Any, **kw: Any) -> str:
    return "JSON"


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)


class _SentinelLLMClient:
    pass


class _RecordingAgent:
    def __init__(self, llm_client: object) -> None:
        self.expected = llm_client

    def generate_summary(self, db: Session, session_id, llm_client=None) -> dict[str, object]:
        assert llm_client is self.expected
        return {
            "summary": "llm summary",
            "summaryStatus": "ready",
            "summaryProvider": "llm",
        }

    def answer_question(self, db: Session, session_id, question: str, llm_client=None) -> dict[str, object]:
        assert llm_client is self.expected
        return {
            "answerStatus": "answered",
            "answer": "llm answer",
            "answerProvider": "llm",
            "sourceRefs": ["material:test:segment:0"],
        }

    def generate_local_resource(
        self,
        db: Session,
        session_id,
        resource_type: str,
        llm_client=None,
    ) -> dict[str, object]:
        assert llm_client is self.expected
        return {
            "localResource": {
                "resourceType": resource_type,
                "content": {"body": "llm body"},
                "provider": "llm",
            }
        }


@pytest.fixture()
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    app = create_app()

    def _override_db() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    sentinel = _SentinelLLMClient()
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[material_session_route._get_llm_client] = lambda: sentinel
    app.dependency_overrides[material_session_route._get_agent_service] = (
        lambda: _RecordingAgent(sentinel)
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_summary_route_passes_llm_client(client: TestClient) -> None:
    response = client.post(f"/api/v1/learning-sessions/{uuid4()}/material-session/summary")
    assert response.status_code == 200
    assert response.json()["summaryProvider"] == "llm"


def test_question_route_passes_llm_client(client: TestClient) -> None:
    response = client.post(
        f"/api/v1/learning-sessions/{uuid4()}/material-session/questions",
        json={"question": "请总结数组和链表的差异"},
    )
    assert response.status_code == 200
    assert response.json()["answerProvider"] == "llm"


def test_local_resource_route_passes_llm_client(client: TestClient) -> None:
    response = client.post(
        f"/api/v1/learning-sessions/{uuid4()}/material-session/local-resources",
        json={"resourceType": "summary_card"},
    )
    assert response.status_code == 200
    assert response.json()["localResource"]["provider"] == "llm"
