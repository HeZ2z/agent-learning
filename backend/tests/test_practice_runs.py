"""Practice run route tests — POST /practice-runs.

Tests cover:
- Rejecting code_case items (non-code_lab)
- Nonexistent session / node 404s
- Missing practiceItemId 422
- Side-effect-free execution (no PracticeSubmission created)
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import patch
from uuid import UUID

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app
from app.models.runtime import (
    LearningPack,
    LearningPackStatus,
    LearningPath,
    LearningPathNode,
    LearningPathNodeCompletionMode,
    LearningPathNodeStatus,
    LearningSession,
    LearningSessionState,
    PracticeSubmission,
    StudentProfile,
)
from app.services import practice_runs as practice_runs_module
from app.services.practice_config import (
    init_practice_config_loader,
    reset_practice_config_loader,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler: Any, **kw: Any) -> str:
    return "JSON"


# ── Helpers ─────────────────────────────────────────────────────────


def _make_practice_yaml(tmp_dir: str, rel_dir: str, config: dict[str, Any]) -> str:
    """Write a practice.yaml file and return its absolute path."""
    abs_dir = os.path.join(tmp_dir, "nodes", rel_dir)
    os.makedirs(abs_dir, exist_ok=True)
    path = os.path.join(abs_dir, "practice.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(config, f, default_flow_style=False)
    return path


def _code_lab_practice_config() -> dict[str, Any]:
    """Practice config with a code_lab item that has examples (for practice runs)."""
    return {
        "knowledge_node_id": "KB/tree_binary_tree/preorder_recursive",
        "practice_items": [
            {
                "id": "quiz_01",
                "type": "practice_quiz",
                "max_score": 40,
                "questions": [
                    {
                        "question_id": "q1",
                        "prompt": "1+1=?",
                        "options": [
                            {"value": "A", "label": "2"},
                            {"value": "B", "label": "3"},
                        ],
                        "correct_answer": "A",
                    },
                ],
            },
            {
                "id": "lab_01",
                "type": "code_lab",
                "max_score": 60,
                "spec": {"function_name": "preorder_traversal", "language": "python"},
                "prompt": "Implement preorder traversal",
                "examples": [
                    {
                        "name": "standard_tree",
                        "input": "[1, 2, 3]",
                        "expected": "[1, 2, 3]",
                        "explanation": "Standard binary tree.",
                    },
                ],
            },
        ],
    }


def _code_case_practice_config() -> dict[str, Any]:
    """Practice config with only a code_case item (no code_lab)."""
    return {
        "knowledge_node_id": "KB/tree_binary_tree/preorder_recursive",
        "practice_items": [
            {
                "id": "code_01",
                "type": "code_case",
                "max_score": 100,
                "stub": "",
            },
        ],
    }


def _code_lab_multi_practice_config() -> dict[str, Any]:
    """Practice config with a code_lab item that has 3 examples (for practice runs)."""
    return {
        "knowledge_node_id": "KB/tree_binary_tree/preorder_recursive",
        "practice_items": [
            {
                "id": "quiz_extra",
                "type": "practice_quiz",
                "max_score": 40,
                "questions": [
                    {
                        "question_id": "q1",
                        "prompt": "1+1=?",
                        "options": [
                            {"value": "A", "label": "2"},
                            {"value": "B", "label": "3"},
                        ],
                        "correct_answer": "A",
                    },
                ],
            },
            {
                "id": "lab_multi",
                "type": "code_lab",
                "max_score": 60,
                "spec": {"function_name": "preorder_traversal", "language": "python"},
                "prompt": "Implement preorder traversal",
                "examples": [
                    {
                        "name": "standard_tree",
                        "input": "[1, 2, 3]",
                        "expected": "[1, 2, 3]",
                        "explanation": "Standard binary tree.",
                    },
                    {
                        "name": "empty_tree",
                        "input": "[]",
                        "expected": "[]",
                        "explanation": "Empty tree.",
                    },
                    {
                        "name": "right_skewed_tree",
                        "input": "[1, None, 2, None, None, None, 3]",
                        "expected": "[1, 2, 3]",
                        "explanation": "Right-skewed tree.",
                    },
                ],
            },
        ],
    }


def _code_lab_wrong_func_config() -> dict[str, Any]:
    """Practice config with a code_lab item whose function_name is not preorder_traversal."""
    return {
        "knowledge_node_id": "KB/tree_binary_tree/preorder_recursive",
        "practice_items": [
            {
                "id": "quiz_inorder_extra",
                "type": "practice_quiz",
                "max_score": 40,
                "questions": [
                    {
                        "question_id": "q1",
                        "prompt": "1+1=?",
                        "options": [
                            {"value": "A", "label": "2"},
                            {"value": "B", "label": "3"},
                        ],
                        "correct_answer": "A",
                    },
                ],
            },
            {
                "id": "lab_inorder",
                "type": "code_lab",
                "max_score": 60,
                "spec": {"function_name": "inorder_traversal", "language": "python"},
                "prompt": "Implement inorder traversal",
                "examples": [
                    {
                        "name": "standard_tree",
                        "input": "[1, 2, 3]",
                        "expected": "[2, 1, 3]",
                        "explanation": "Standard binary tree inorder.",
                    },
                ],
            },
        ],
    }


# ── Fixtures ────────────────────────────────────────────────────────


@pytest.fixture()
def db_session() -> Iterator[Session]:
    """Create an in-memory SQLite session for testing."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        yield session
    Base.metadata.drop_all(engine)


@pytest.fixture()
def code_lab_course_fact_dir() -> Iterator[str]:
    """Setup practice config loader with code_lab + examples."""
    tmp_dir = tempfile.mkdtemp()
    _make_practice_yaml(
        tmp_dir, "KB/tree_binary_tree/preorder_recursive", _code_lab_practice_config()
    )
    reset_practice_config_loader()
    init_practice_config_loader(tmp_dir)
    yield tmp_dir
    reset_practice_config_loader()


@pytest.fixture()
def code_case_course_fact_dir() -> Iterator[str]:
    """Setup practice config loader with only code_case (no code_lab)."""
    tmp_dir = tempfile.mkdtemp()
    _make_practice_yaml(
        tmp_dir, "KB/tree_binary_tree/preorder_recursive", _code_case_practice_config()
    )
    reset_practice_config_loader()
    init_practice_config_loader(tmp_dir)
    yield tmp_dir
    reset_practice_config_loader()


@pytest.fixture()
def code_lab_multi_course_fact_dir() -> Iterator[str]:
    """Setup practice config loader with code_lab + 3 examples."""
    tmp_dir = tempfile.mkdtemp()
    _make_practice_yaml(
        tmp_dir,
        "KB/tree_binary_tree/preorder_recursive",
        _code_lab_multi_practice_config(),
    )
    reset_practice_config_loader()
    init_practice_config_loader(tmp_dir)
    yield tmp_dir
    reset_practice_config_loader()


@pytest.fixture()
def code_lab_wrong_func_course_fact_dir() -> Iterator[str]:
    """Setup practice config loader with code_lab item that has wrong function_name."""
    tmp_dir = tempfile.mkdtemp()
    _make_practice_yaml(
        tmp_dir,
        "KB/tree_binary_tree/preorder_recursive",
        _code_lab_wrong_func_config(),
    )
    reset_practice_config_loader()
    init_practice_config_loader(tmp_dir)
    yield tmp_dir
    reset_practice_config_loader()


@pytest.fixture()
def learning_context(db_session: Session) -> dict[str, Any]:
    """Create a minimal session with a learning path and one node."""
    session = LearningSession(
        student_id="test_student",
        state=LearningSessionState.AWAITING_FEEDBACK,
    )
    db_session.add(session)
    db_session.flush()

    profile = StudentProfile(
        student_id="test_student",
        learning_session_id=session.id,
        version=1,
        analysis_provider="rule_based",
    )
    db_session.add(profile)
    db_session.flush()

    path = LearningPath(
        learning_session_id=session.id,
        profile_id=profile.id,
        version=1,
        rationale="test path",
    )
    db_session.add(path)
    db_session.flush()

    node = LearningPathNode(
        learning_path_id=path.id,
        position=1,
        node_type="remedial",
        module="tree_binary_tree",
        title="前序遍历",
        status=LearningPathNodeStatus.AVAILABLE.value,
        completion_mode=LearningPathNodeCompletionMode.MAINLINE.value,
        knowledge_node_refs=["KB/tree_binary_tree/preorder_recursive"],
        course_fact_node_id="KB/tree_binary_tree/preorder_recursive",
        rationale="test node",
    )
    db_session.add(node)
    db_session.flush()

    pack = LearningPack(
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        version=1,
        status=LearningPackStatus.READY,
    )
    db_session.add(pack)
    db_session.flush()

    session.current_profile_id = profile.id
    session.current_learning_path_id = path.id
    session.current_learning_pack_id = pack.id
    db_session.commit()

    return {
        "session_id": session.id,
        "node_id": node.id,
        "path_id": path.id,
        "profile_id": profile.id,
        "pack_id": pack.id,
    }


@pytest.fixture()
def client(db_session: Session) -> Iterator[TestClient]:
    """Create a TestClient with a no-op lifespan and the test DB session injected."""
    app = create_app()

    @asynccontextmanager
    async def _noop_lifespan(_app: FastAPI):
        yield

    app.router.lifespan_context = _noop_lifespan

    def _override() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_db_session] = _override
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


API_PREFIX = "/api/v1"


class TestPracticeRunRoute:
    """Tests for POST /learning-sessions/{session_id}/path-nodes/{node_id}/practice-runs."""

    def _url(self, session_id: UUID, node_id: UUID) -> str:
        return (
            f"{API_PREFIX}/learning-sessions/{session_id}"
            f"/path-nodes/{node_id}/practice-runs"
        )

    def test_practice_run_code_case_rejected(
        self,
        client: TestClient,
        learning_context: dict[str, Any],
        code_case_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """POST with a code_case item (not code_lab) should return 422."""
        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "code_01",
            "code": "def f(): pass",
        }
        response = client.post(url, json=payload)
        assert response.status_code == 422
        body = response.json()
        assert body["error"] == "PRACTICE_ITEM_TYPE_MISMATCH"

    def test_practice_run_nonexistent_session(
        self,
        client: TestClient,
        learning_context: dict[str, Any],
        code_lab_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """POST with a non-existent session_id should return 404."""
        fake_id = UUID("00000000-0000-0000-0000-000000000001")
        url = self._url(fake_id, learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_01",
            "code": "def preorder_traversal(root): return []",
        }
        response = client.post(url, json=payload)
        assert response.status_code == 404
        body = response.json()
        assert body["error"] == "LEARNING_SESSION_NOT_FOUND"

    def test_practice_run_nonexistent_node(
        self,
        client: TestClient,
        learning_context: dict[str, Any],
        code_lab_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """POST with a non-existent node_id should return 404."""
        fake_id = UUID("00000000-0000-0000-0000-000000000001")
        url = self._url(learning_context["session_id"], fake_id)
        payload = {
            "practiceItemId": "lab_01",
            "code": "def preorder_traversal(root): return []",
        }
        response = client.post(url, json=payload)
        assert response.status_code == 404
        body = response.json()
        assert body["error"] == "PATH_NODE_NOT_FOUND"

    def test_practice_run_missing_practice_item_id(
        self,
        client: TestClient,
        learning_context: dict[str, Any],
        code_lab_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """POST without practiceItemId should return 422 (Pydantic validation)."""
        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {"code": "def preorder_traversal(root): return []"}
        response = client.post(url, json=payload)
        assert response.status_code == 422
        body = response.json()
        # Pydantic validation errors use the REQUEST_VALIDATION_FAILED code
        assert body["error"] == "REQUEST_VALIDATION_FAILED"

    def test_practice_run_no_practice_submission_created(
        self,
        client: TestClient,
        db_session: Session,
        learning_context: dict[str, Any],
        code_lab_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """POST to practice-runs must NOT create a PracticeSubmission record."""
        initial_count = db_session.query(PracticeSubmission).count()
        assert initial_count == 0

        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_01",
            "code": "def preorder_traversal(root): return []",
        }
        response = client.post(url, json=payload)
        # The request may succeed (200) or return judge_error (200) if Piston
        # is unavailable, but it should NOT create a PracticeSubmission.
        assert response.status_code == 200
        final_count = db_session.query(PracticeSubmission).count()
        assert final_count == 0, "practice-runs must NOT create PracticeSubmission records"

    # ── New tests: mock Piston responses ───────────────────────────

    def test_practice_run_passed(
        self,
        client: TestClient,
        db_session: Session,
        learning_context: dict[str, Any],
        code_lab_multi_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Mock Piston returning all cases passed, verify status='passed'."""
        cases = [
            {"caseId": "standard_tree", "expected": "[1, 2, 3]", "actual": "[1, 2, 3]"},
            {"caseId": "empty_tree", "expected": "[]", "actual": "[]"},
            {"caseId": "right_skewed_tree", "expected": "[1, 2, 3]", "actual": "[1, 2, 3]"},
        ]
        stdout_data = json.dumps({"cases": cases})

        def fake_execute(*args: Any, **kwargs: Any) -> dict[str, str]:
            return {"stdout": stdout_data, "stderr": ""}

        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_multi",
            "code": "def preorder_traversal(root): return []",
        }
        with patch.object(practice_runs_module, "_execute_on_piston", side_effect=fake_execute):
            response = client.post(url, json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "passed"
        assert data["runId"] is not None
        assert len(data["caseResults"]) == 3
        for cr in data["caseResults"]:
            assert cr["passed"] is True

    def test_practice_run_failed(
        self,
        client: TestClient,
        db_session: Session,
        learning_context: dict[str, Any],
        code_lab_multi_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Mock Piston returning one failing case, verify status='failed'."""
        cases = [
            {"caseId": "standard_tree", "expected": "[1, 2, 3]", "actual": "[1, 2, 3]"},
            {"caseId": "empty_tree", "expected": "[]", "actual": "[42]"},
            {"caseId": "right_skewed_tree", "expected": "[1, 2, 3]", "actual": "[1, 2, 3]"},
        ]
        stdout_data = json.dumps({"cases": cases})

        def fake_execute(*args: Any, **kwargs: Any) -> dict[str, str]:
            return {"stdout": stdout_data, "stderr": ""}

        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_multi",
            "code": "def preorder_traversal(root): return []",
        }
        with patch.object(practice_runs_module, "_execute_on_piston", side_effect=fake_execute):
            response = client.post(url, json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "failed"
        assert data["runId"] is not None
        assert len(data["caseResults"]) == 3
        # First and third pass, second fails
        assert data["caseResults"][0]["passed"] is True
        assert data["caseResults"][1]["passed"] is False
        assert data["caseResults"][2]["passed"] is True

    def test_practice_run_rejected(
        self,
        client: TestClient,
        learning_context: dict[str, Any],
        code_lab_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Send code that fails pre-filtering (eval), verify status='rejected'."""
        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_01",
            "code": "eval('1+1')",  # triggers pre-filter rejection
        }
        response = client.post(url, json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "rejected"
        assert data["caseResults"] == []

    def test_practice_run_judge_error_invalid_json(
        self,
        client: TestClient,
        db_session: Session,
        learning_context: dict[str, Any],
        code_lab_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Mock Piston raising RuntimeError, verify status='judge_error'."""
        def fake_execute(*args: Any, **kwargs: Any) -> dict[str, str]:
            raise RuntimeError("Piston connection refused")

        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_01",
            "code": "def preorder_traversal(root): return []",
        }
        with patch.object(practice_runs_module, "_execute_on_piston", side_effect=fake_execute):
            response = client.post(url, json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "judge_error"
        assert data["message"] == "判题服务不可用"

    def test_practice_run_case_count_mismatch(
        self,
        client: TestClient,
        db_session: Session,
        learning_context: dict[str, Any],
        code_lab_multi_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Mock Piston returning wrong number of cases, verify status='judge_error'."""
        cases = [
            {"caseId": "standard_tree", "expected": "[1, 2, 3]", "actual": "[1, 2, 3]"},
            # Only 2 cases returned but config has 3 examples -> count mismatch
        ]
        stdout_data = json.dumps({"cases": cases})

        def fake_execute(*args: Any, **kwargs: Any) -> dict[str, str]:
            return {"stdout": stdout_data, "stderr": ""}

        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_multi",
            "code": "def preorder_traversal(root): return []",
        }
        with patch.object(practice_runs_module, "_execute_on_piston", side_effect=fake_execute):
            response = client.post(url, json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "judge_error"
        assert "case count mismatch" in data["message"]

    def test_practice_run_no_side_effects(
        self,
        client: TestClient,
        db_session: Session,
        learning_context: dict[str, Any],
        code_lab_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Mock Piston returning passed, verify no side effects."""
        cases = [
            {"caseId": "standard_tree", "expected": "[1, 2, 3]", "actual": "[1, 2, 3]"},
        ]
        stdout_data = json.dumps({"cases": cases})

        def fake_execute(*args: Any, **kwargs: Any) -> dict[str, str]:
            return {"stdout": stdout_data, "stderr": ""}

        # Capture state before
        initial_submission_count = db_session.query(PracticeSubmission).count()
        node = db_session.get(LearningPathNode, learning_context["node_id"])
        initial_best_score = node.best_score
        initial_node_status = node.status

        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_01",
            "code": "def preorder_traversal(root): return []",
        }
        with patch.object(practice_runs_module, "_execute_on_piston", side_effect=fake_execute):
            response = client.post(url, json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "passed"

        db_session.refresh(node)
        final_submission_count = db_session.query(PracticeSubmission).count()
        assert final_submission_count == initial_submission_count, (
            "practice-runs must NOT create PracticeSubmission records"
        )
        assert node.best_score == initial_best_score, (
            "practice-runs must NOT update best_score"
        )
        assert node.status == initial_node_status, (
            "practice-runs must NOT update node status"
        )

    def test_practice_run_wrong_function_name(
        self,
        client: TestClient,
        learning_context: dict[str, Any],
        code_lab_wrong_func_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """POST with a code_lab item whose function_name is not preorder_traversal -> 422."""
        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_inorder",
            "code": "def inorder_traversal(root): return []",
        }
        response = client.post(url, json=payload)
        assert response.status_code == 422
        body = response.json()
        assert body["error"] == "PRACTICE_RUN_NOT_AVAILABLE"

    def test_practice_run_rejects_locked_node(
        self,
        client: TestClient,
        db_session: Session,
        learning_context: dict[str, Any],
        code_lab_course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """POST to practice-runs on a LOCKED node should return 409 + PATH_NODE_LOCKED."""
        # Set the node status to LOCKED
        node = db_session.get(LearningPathNode, learning_context["node_id"])
        assert node is not None
        node.status = LearningPathNodeStatus.LOCKED.value
        db_session.commit()

        url = self._url(learning_context["session_id"], learning_context["node_id"])
        payload = {
            "practiceItemId": "lab_01",
            "code": "def preorder_traversal(root): return []",
        }
        response = client.post(url, json=payload)
        assert response.status_code == 409
        body = response.json()
        assert body["error"] == "PATH_NODE_LOCKED"
        assert "locked" in body["message"].lower()
