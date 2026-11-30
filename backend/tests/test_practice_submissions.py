"""Practice submission service and route tests.

Tests cover:
- Practice config validation
- Practice submission creation (sync grading)
- Item validation (missing / extra / type mismatch)
- Node locked guard
- Quiz grading accuracy
- Code presence grading
- Best-score tracking and node status transitions
- Paginated listing and single retrieval
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
import yaml
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.runtime import (
    ResourceItem,
    ResourceType,
    LearningPack,
    LearningPackStatus,
    LearningPath,
    LearningPathNode,
    LearningPathNodeCompletionMode,
    LearningPathNodeStatus,
    LearningSession,
    LearningSessionState,
    PracticeSubmission,
    PracticeSubmissionStatus,
    StudentProfile,
)
from app.services.practice_config import (
    PracticeConfigLoader,
    get_practice_config_loader,
    init_practice_config_loader,
    reset_practice_config_loader,
)
from app.services.resource_generation import (
    ResourceGenerationService,
    StaticResourceGenerationService,
)
from app.services.learning_sessions import complete_resource, LearningSessionConflictError
from app.services.practice_submissions import (
    PracticeItemAnswer,
    PracticeSubmissionInput,
    PracticeValidationError,
    list_submissions as _list_submissions,
    submit_practice as _submit_practice,
)
from app.models.runtime import default_error_mode_stats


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


def _valid_practice_config() -> dict[str, Any]:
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
                        "options": [{"value": "A", "label": "2"}, {"value": "B", "label": "3"}],
                        "correct_answer": "A",
                    },
                    {
                        "question_id": "q2",
                        "prompt": "2+2=?",
                        "options": [{"value": "A", "label": "3"}, {"value": "B", "label": "4"}],
                        "correct_answer": "B",
                    },
                ],
            },
            {
                "id": "code_01",
                "type": "code_case",
                "max_score": 30,
                "stub": "",
            },
            {
                "id": "lab_01",
                "type": "code_lab",
                "max_score": 30,
                "spec": {"language": "python"},
            },
        ],
    }


def _second_node_practice_config() -> dict[str, Any]:
    config = _valid_practice_config()
    config["knowledge_node_id"] = "KB/linear_list/sequential_list_ops"
    return config


# ── Fixtures ────────────────────────────────────────────────────────


@pytest.fixture()
def course_fact_dir() -> Iterator[str]:
    """Create a temp directory with a valid practice.yaml and init the loader."""
    tmp_dir = tempfile.mkdtemp()
    _make_practice_yaml(tmp_dir, "KB/tree_binary_tree/preorder_recursive", _valid_practice_config())
    _make_practice_yaml(tmp_dir, "KB/linear_list/sequential_list_ops", _second_node_practice_config())
    reset_practice_config_loader()
    init_practice_config_loader(tmp_dir)
    yield tmp_dir
    reset_practice_config_loader()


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
def learning_context(db_session: Session) -> dict[str, Any]:
    """Create a minimal session with a learning path and one node."""
    # Learning session
    session = LearningSession(
        student_id="test_student",
        state=LearningSessionState.AWAITING_FEEDBACK,
    )
    db_session.add(session)
    db_session.flush()

    # Student profile
    profile = StudentProfile(
        student_id="test_student",
        learning_session_id=session.id,
        version=1,
        analysis_provider="rule_based",
    )
    db_session.add(profile)
    db_session.flush()

    # Learning path
    path = LearningPath(
        learning_session_id=session.id,
        profile_id=profile.id,
        version=1,
        rationale="test path",
    )
    db_session.add(path)
    db_session.flush()

    # Learning path node (available, mainline)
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

    # Learning pack
    pack = LearningPack(
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        version=1,
        status=LearningPackStatus.READY,
    )
    db_session.add(pack)
    db_session.flush()

    # Wire session pointers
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
def resource_generation_service() -> StaticResourceGenerationService:
    """Provide a static resource generation service for tests."""
    return StaticResourceGenerationService()


@pytest.fixture()
def two_node_learning_context(
    db_session: Session,
    learning_context: dict[str, Any],
) -> dict[str, Any]:
    context = dict(learning_context)
    path = db_session.get(LearningPath, context["path_id"])
    assert path is not None
    next_node = LearningPathNode(
        learning_path_id=path.id,
        position=2,
        node_type="remedial",
        module="linear_list",
        title="顺序表基础操作",
        status=LearningPathNodeStatus.LOCKED.value,
        completion_mode=LearningPathNodeCompletionMode.MAINLINE.value,
        knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
        course_fact_node_id="KB/linear_list/sequential_list_ops",
        rationale="next node",
    )
    db_session.add(next_node)
    db_session.commit()
    context["next_node_id"] = next_node.id
    return context


# ── Practice Config Validation Tests ───────────────────────────────


class TestPracticeConfigLoader:
    def test_loads_valid_config(self) -> None:
        tmp_dir = tempfile.mkdtemp()
        config = _valid_practice_config()
        config["knowledge_node_id"] = "test/node"
        _make_practice_yaml(tmp_dir, "test/node", config)
        loader = PracticeConfigLoader(tmp_dir)
        config_obj = loader.get_config("test/node")
        assert config_obj is not None
        assert len(config_obj.practice_items) == 3

    def test_rejects_mismatched_knowledge_node_id(self) -> None:
        tmp_dir = tempfile.mkdtemp()
        config = _valid_practice_config()
        config["knowledge_node_id"] = "wrong/id"
        _make_practice_yaml(tmp_dir, "test/node", config)
        with pytest.raises(RuntimeError, match="does not match directory path"):
            PracticeConfigLoader(tmp_dir)

    def test_rejects_bad_weight_sum(self) -> None:
        tmp_dir = tempfile.mkdtemp()
        config = _valid_practice_config()
        config["practice_items"][0]["max_score"] = 10  # now total = 10+30+30=70
        _make_practice_yaml(tmp_dir, "KB/tree_binary_tree/preorder_recursive", config)
        with pytest.raises(RuntimeError, match="sum of max_score"):
            PracticeConfigLoader(tmp_dir)

    def test_rejects_duplicate_item_ids(self) -> None:
        tmp_dir = tempfile.mkdtemp()
        config = _valid_practice_config()
        config["practice_items"].append(
            {"id": "quiz_01", "type": "practice_quiz", "max_score": 0}
        )
        _make_practice_yaml(tmp_dir, "KB/tree_binary_tree/preorder_recursive", config)
        with pytest.raises(RuntimeError, match="duplicate"):
            PracticeConfigLoader(tmp_dir)

    def test_rejects_unknown_type(self) -> None:
        tmp_dir = tempfile.mkdtemp()
        config = _valid_practice_config()
        config["practice_items"][0]["type"] = "unknown_type"
        _make_practice_yaml(tmp_dir, "KB/tree_binary_tree/preorder_recursive", config)
        with pytest.raises(RuntimeError, match="unknown"):
            PracticeConfigLoader(tmp_dir)

    def test_empty_nodes_dir_does_not_crash(self) -> None:
        tmp_dir = tempfile.mkdtemp()
        loader = PracticeConfigLoader(tmp_dir)
        assert len(loader.all_configs) == 0

    def test_find_config_by_refs(self) -> None:
        tmp_dir = tempfile.mkdtemp()
        _make_practice_yaml(tmp_dir, "KB/tree_binary_tree/preorder_recursive", _valid_practice_config())
        loader = PracticeConfigLoader(tmp_dir)
        config = loader.find_config_by_refs(["KB/tree_binary_tree/preorder_recursive"])
        assert config is not None
        assert config.knowledge_node_id == "KB/tree_binary_tree/preorder_recursive"

    def test_find_config_by_refs_no_match(self) -> None:
        tmp_dir = tempfile.mkdtemp()
        _make_practice_yaml(tmp_dir, "KB/tree_binary_tree/preorder_recursive", _valid_practice_config())
        loader = PracticeConfigLoader(tmp_dir)
        config = loader.find_config_by_refs(["nonexistent/ref"])
        assert config is None


# ── Practice Submission Tests ───────────────────────────────────────


class TestSubmitPractice:
    def test_submit_all_correct_returns_full_score(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01",
                    type="practice_quiz",
                    answers=[
                        {"questionId": "q1", "answer": "A"},
                        {"questionId": "q2", "answer": "B"},
                    ],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )
        result = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        assert result.status == PracticeSubmissionStatus.COMPLETED.value
        assert result.total_score == 100  # 40 (quiz) + 30 (code_case) + 30 (code_lab)

        # Verify persisted submission
        submission = db_session.get(PracticeSubmission, result.submission_id)
        assert submission is not None
        assert submission.total_score == 100
        assert submission.completion_mode_at_submission == "mainline"

    def test_submit_partial_quiz_score(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01",
                    type="practice_quiz",
                    answers=[
                        {"questionId": "q1", "answer": "A"},  # correct
                        {"questionId": "q2", "answer": "A"},  # wrong (correct is B)
                    ],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )
        result = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        # Quiz: 1/2 correct = 20 out of 40. Code: 30+30 = 60. Total = 80
        assert result.total_score == 80
        assert result.status == PracticeSubmissionStatus.COMPLETED.value

    def test_submit_no_code_returns_zero_for_code_items(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01",
                    type="practice_quiz",
                    answers=[
                        {"questionId": "q1", "answer": "A"},
                        {"questionId": "q2", "answer": "B"},
                    ],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code=""),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code=None),
            ]
        )
        result = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        # Quiz: 40. Code: 0+0 = 0. Total = 40
        assert result.total_score == 40

    def test_rejects_missing_items(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01",
                    type="practice_quiz",
                    answers=[],
                ),
                # Missing code_01 and lab_01
            ]
        )
        with pytest.raises(PracticeValidationError) as exc_info:
            _submit_practice(
                db_session,
                session_id=learning_context["session_id"],
                node_id=learning_context["node_id"],
                input_data=input_data,
                practice_config_loader=get_practice_config_loader(),
                resource_generation=resource_generation_service,
            )
        assert exc_info.value.error == "PRACTICE_SUBMISSION_VALIDATION_FAILED"
        assert "missingItemIds" in exc_info.value.details

    def test_rejects_extra_items(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(item_id="quiz_01", type="practice_quiz", answers=[]),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
                PracticeItemAnswer(item_id="extra_item", type="practice_quiz", answers=[]),
            ]
        )
        with pytest.raises(PracticeValidationError) as exc_info:
            _submit_practice(
                db_session,
                session_id=learning_context["session_id"],
                node_id=learning_context["node_id"],
                input_data=input_data,
                practice_config_loader=get_practice_config_loader(),
                resource_generation=resource_generation_service,
            )
        assert exc_info.value.error == "PRACTICE_SUBMISSION_VALIDATION_FAILED"
        assert "extraItemIds" in exc_info.value.details

    def test_rejects_type_mismatch(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        input_data = PracticeSubmissionInput(
            items=[
                # quiz_01 should be practice_quiz, not practice_quiz
                PracticeItemAnswer(
                    item_id="quiz_01", type="code_case", answers=[]  # wrong type!
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )
        with pytest.raises(PracticeValidationError) as exc_info:
            _submit_practice(
                db_session,
                session_id=learning_context["session_id"],
                node_id=learning_context["node_id"],
                input_data=input_data,
                practice_config_loader=get_practice_config_loader(),
                resource_generation=resource_generation_service,
            )
        assert exc_info.value.error == "PRACTICE_ITEM_TYPE_MISMATCH"

    def test_rejects_locked_node(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        node = db_session.get(LearningPathNode, learning_context["node_id"])
        node.status = LearningPathNodeStatus.LOCKED.value
        db_session.commit()

        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(item_id="quiz_01", type="practice_quiz", answers=[]),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )
        with pytest.raises(PracticeValidationError) as exc_info:
            _submit_practice(
                db_session,
                session_id=learning_context["session_id"],
                node_id=learning_context["node_id"],
                input_data=input_data,
                practice_config_loader=get_practice_config_loader(),
                resource_generation=resource_generation_service,
            )
        assert exc_info.value.error == "PATH_NODE_LOCKED"

    def test_rejects_nonexistent_session(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        fake_id = UUID("00000000-0000-0000-0000-000000000001")
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(item_id="quiz_01", type="practice_quiz", answers=[]),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )
        with pytest.raises(PracticeValidationError) as exc_info:
            _submit_practice(
                db_session,
                session_id=fake_id,
                node_id=learning_context["node_id"],
                input_data=input_data,
                practice_config_loader=get_practice_config_loader(),
                resource_generation=resource_generation_service,
            )
        assert exc_info.value.error == "LEARNING_SESSION_NOT_FOUND"

    def test_updates_best_score(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        node = db_session.get(LearningPathNode, learning_context["node_id"])
        assert node.best_score is None

        # First submission: quiz=40/40, code_01=30/30, lab_01=0/30 → total=70
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01", type="practice_quiz",
                    answers=[{"questionId": "q1", "answer": "A"}, {"questionId": "q2", "answer": "B"}],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code=""),
            ]
        )
        result = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        assert result.total_score == 70
        db_session.refresh(node)
        assert node.best_score == 70

        # Second submission: lower score (20), should NOT overwrite
        input_data2 = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01", type="practice_quiz",
                    answers=[{"questionId": "q1", "answer": "A"}, {"questionId": "q2", "answer": "A"}],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code=""),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code=""),
            ]
        )
        result2 = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data2,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        assert result2.total_score == 20
        db_session.refresh(node)
        assert node.best_score == 70  # unchanged

        # Third submission: higher score (100), should update
        input_data3 = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01", type="practice_quiz",
                    answers=[{"questionId": "q1", "answer": "A"}, {"questionId": "q2", "answer": "B"}],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )
        result3 = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data3,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        assert result3.total_score == 100
        db_session.refresh(node)
        assert node.best_score == 100  # updated

    def test_passing_score_completes_node(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        node = db_session.get(LearningPathNode, learning_context["node_id"])
        assert node.status == LearningPathNodeStatus.AVAILABLE.value

        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01", type="practice_quiz",
                    answers=[{"questionId": "q1", "answer": "A"}, {"questionId": "q2", "answer": "B"}],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )
        result = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        db_session.refresh(node)

        assert node.status == LearningPathNodeStatus.COMPLETED.value
        assert result.next_action == "path_completed"  # no more nodes in path

    def test_passing_score_does_not_pre_generate_next_node_pack(
        self,
        db_session: Session,
        two_node_learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01",
                    type="practice_quiz",
                    answers=[
                        {"questionId": "q1", "answer": "A"},
                        {"questionId": "q2", "answer": "B"},
                    ],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )

        result = _submit_practice(
            db_session,
            session_id=two_node_learning_context["session_id"],
            node_id=two_node_learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )

        session = db_session.get(LearningSession, two_node_learning_context["session_id"])
        next_node = db_session.get(LearningPathNode, two_node_learning_context["next_node_id"])
        assert session is not None
        assert next_node is not None
        assert next_node.status == LearningPathNodeStatus.AVAILABLE.value
        assert result.next_action == "open_next_node"
        assert result.next_action_target_node_id == str(next_node.id)

        # Lazy generation: pack should NOT be pre-generated on node unlock
        next_node_pack = db_session.scalar(
            select(LearningPack).where(
                LearningPack.learning_session_id == session.id,
                LearningPack.learning_path_node_id == next_node.id,
            )
        )
        assert next_node_pack is None

        # Session's current_learning_pack_id should still point to original node's pack
        original_pack = db_session.get(LearningPack, two_node_learning_context["pack_id"])
        assert original_pack is not None
        assert session.current_learning_pack_id == original_pack.id

    def test_low_score_does_not_complete_node(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        node = db_session.get(LearningPathNode, learning_context["node_id"])

        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01", type="practice_quiz",
                    answers=[{"questionId": "q1", "answer": "A"}, {"questionId": "q2", "answer": "A"}],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code=""),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code=""),
            ]
        )
        result = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        db_session.refresh(node)

        assert result.total_score == 20  # only quiz partial (1/2 = 20 out of 40)
        assert node.status != LearningPathNodeStatus.COMPLETED.value
        assert result.next_action == "continue_node_practice"

    def test_already_completed_node_not_downgraded(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        node = db_session.get(LearningPathNode, learning_context["node_id"])
        node.status = LearningPathNodeStatus.COMPLETED.value
        node.best_score = 100
        db_session.commit()

        # Submit low score
        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01", type="practice_quiz",
                    answers=[{"questionId": "q1", "answer": "A"}, {"questionId": "q2", "answer": "A"}],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code=""),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code=""),
            ]
        )
        result = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        db_session.refresh(node)

        # Node stays completed, best_score stays 100
        assert node.status == LearningPathNodeStatus.COMPLETED.value
        assert node.best_score == 100
        # NextAction is still continue_node_practice (review mode)
        assert result.next_action == "continue_node_practice"

    def test_completed_node_passing_retry_does_not_target_current_node(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        node = db_session.get(LearningPathNode, learning_context["node_id"])
        node.status = LearningPathNodeStatus.COMPLETED.value
        node.best_score = 80
        db_session.commit()

        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01", type="practice_quiz",
                    answers=[{"questionId": "q1", "answer": "A"}, {"questionId": "q2", "answer": "B"}],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )
        result = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=get_practice_config_loader(),
            resource_generation=resource_generation_service,
        )
        db_session.refresh(node)

        assert result.total_score == 100
        assert node.status == LearningPathNodeStatus.COMPLETED.value
        assert node.best_score == 100
        assert result.next_action == "path_completed"
        assert result.next_action_target_node_id is None


# ── List / Get Submission Tests ─────────────────────────────────────


class TestListGetSubmissions:
    def test_list_submissions_empty(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
    ) -> None:
        items, total = _list_submissions(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
        )
        assert total == 0
        assert items == []

    def test_list_submissions_paginated(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        loader = get_practice_config_loader()

        # Create 5 submissions
        for i in range(5):
            _submit_practice(
                db_session,
                session_id=learning_context["session_id"],
                node_id=learning_context["node_id"],
                input_data=PracticeSubmissionInput(
                    items=[
                        PracticeItemAnswer(item_id="quiz_01", type="practice_quiz", answers=[]),
                        PracticeItemAnswer(item_id="code_01", type="code_case", code=f"def f{i}: pass"),
                        PracticeItemAnswer(item_id="lab_01", type="code_lab", code=f"def g{i}: pass"),
                    ]
                ),
                practice_config_loader=loader,
                resource_generation=resource_generation_service,
            )

        # Page 1: 3 items
        items, total = _list_submissions(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            page=1,
            page_size=3,
        )
        assert total == 5
        assert len(items) == 3

        # Page 2: 2 items
        items2, total2 = _list_submissions(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            page=2,
            page_size=3,
        )
        assert total2 == 5
        assert len(items2) == 2

        # Items should be in reverse chronological order
        assert items[0].created_at >= items2[0].created_at  # type: ignore[operator]

    def test_get_submission_returns_correct_data(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        loader = get_practice_config_loader()

        input_data = PracticeSubmissionInput(
            items=[
                PracticeItemAnswer(
                    item_id="quiz_01", type="practice_quiz",
                    answers=[{"questionId": "q1", "answer": "A"}, {"questionId": "q2", "answer": "B"}],
                ),
                PracticeItemAnswer(item_id="code_01", type="code_case", code="def f(): pass"),
                PracticeItemAnswer(item_id="lab_01", type="code_lab", code="def g(): pass"),
            ]
        )
        result = _submit_practice(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            input_data=input_data,
            practice_config_loader=loader,
            resource_generation=resource_generation_service,
        )

        submission = db_session.get(PracticeSubmission, result.submission_id)
        assert submission is not None
        assert submission.total_score == 100
        assert submission.status == PracticeSubmissionStatus.COMPLETED.value
        assert submission.breakdown is not None
        assert len(submission.breakdown) == 3
        assert submission.submitted_payload is not None
        assert "items" in submission.submitted_payload


# ── ADR-0022: Code Case Completion Seam ────────────────────────────────


class TestCodeCaseCompletionSeam:
    """ADR-0022: code_case node completion only via practice submission, not resource completion."""

    # ── Helper ─────────────────────────────────────────────────────

    def _make_code_case_context(self, db_session: Session) -> dict[str, Any]:
        """Create a minimal session with a code_case practice config."""
        session = LearningSession(
            student_id="code_case_test",
            state=LearningSessionState.AWAITING_FEEDBACK,
        )
        db_session.add(session)
        db_session.flush()

        profile = StudentProfile(
            student_id="code_case_test",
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
            rationale="test",
        )
        db_session.add(path)
        db_session.flush()

        node = LearningPathNode(
            learning_path_id=path.id,
            position=1,
            node_type="remedial",
            module="tree_binary_tree",
            title="先序遍历",
            status=LearningPathNodeStatus.AVAILABLE.value,
            completion_mode=LearningPathNodeCompletionMode.MAINLINE.value,
            knowledge_node_refs=["KB/tree_binary_tree/preorder_recursive"],
            course_fact_node_id="KB/tree_binary_tree/preorder_recursive",
            rationale="test",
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

    # ── Tests ──────────────────────────────────────────────────────

    def test_code_case_complete_resource_rejected(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
    ) -> None:
        """Completing a CODE_CASE via the generic resource completion endpoint is forbidden (ADR-0022)."""
        pack_id = learning_context["pack_id"]
        resource = ResourceItem(
            learning_pack_id=pack_id,
            position=10,
            type=ResourceType.CODE_CASE,
            title="code_case: 先序遍历",
            content={"stub": "def preorder(root): pass"},
        )
        db_session.add(resource)
        db_session.commit()

        # Act — marking code_case via this endpoint is rejected (ADR-0022)
        with pytest.raises(LearningSessionConflictError, match="code_case"):
            complete_resource(
                db_session,
                session_id=learning_context["session_id"],
                resource_item_id=resource.id,
            )

    def test_code_case_practice_submission_completes_node(
        self,
        db_session: Session,
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        """A passing code_case practice submission must complete the node."""
        tmp_dir = tempfile.mkdtemp()
        try:
            # Arrange — code_case-only practice config
            config = {
                "knowledge_node_id": "KB/tree_binary_tree/preorder_recursive",
                "practice_items": [
                    {"id": "cc_01", "type": "code_case", "max_score": 100, "stub": ""},
                ],
            }
            _make_practice_yaml(tmp_dir, "KB/tree_binary_tree/preorder_recursive", config)
            reset_practice_config_loader()
            init_practice_config_loader(tmp_dir)
            ctx = self._make_code_case_context(db_session)

            # Act — submit passing code_case practice
            input_data = PracticeSubmissionInput(
                items=[PracticeItemAnswer(item_id="cc_01", type="code_case", code="def preorder(root): pass")]
            )
            result = _submit_practice(
                db_session,
                session_id=ctx["session_id"],
                node_id=ctx["node_id"],
                input_data=input_data,
                practice_config_loader=get_practice_config_loader(),
                resource_generation=resource_generation_service,
            )

            # Assert — node is completed
            assert result.total_score == 100
            node = db_session.get(LearningPathNode, ctx["node_id"])
            assert node is not None
            assert node.status == LearningPathNodeStatus.COMPLETED.value
            assert node.best_score == 100
        finally:
            reset_practice_config_loader()

    def test_code_case_practice_non_passing_does_not_complete_node(
        self,
        db_session: Session,
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        """A non-passing code_case submission must NOT complete the node."""
        tmp_dir = tempfile.mkdtemp()
        try:
            config = {
                "knowledge_node_id": "KB/tree_binary_tree/preorder_recursive",
                "practice_items": [
                    {"id": "cc_01", "type": "code_case", "max_score": 100, "stub": ""},
                ],
            }
            _make_practice_yaml(tmp_dir, "KB/tree_binary_tree/preorder_recursive", config)
            reset_practice_config_loader()
            init_practice_config_loader(tmp_dir)
            ctx = self._make_code_case_context(db_session)

            # Act — submit empty code → score 0 (non-passing)
            input_data = PracticeSubmissionInput(
                items=[PracticeItemAnswer(item_id="cc_01", type="code_case", code="")]
            )
            result = _submit_practice(
                db_session,
                session_id=ctx["session_id"],
                node_id=ctx["node_id"],
                input_data=input_data,
                practice_config_loader=get_practice_config_loader(),
                resource_generation=resource_generation_service,
            )

            # Assert — node is NOT completed
            assert result.total_score == 0
            node = db_session.get(LearningPathNode, ctx["node_id"])
            assert node is not None
            assert node.status != LearningPathNodeStatus.COMPLETED.value
            assert node.status == LearningPathNodeStatus.AVAILABLE.value
        finally:
            reset_practice_config_loader()

    def test_code_case_errors_no_mistake_analysis_or_error_stats(
        self,
        db_session: Session,
        resource_generation_service: StaticResourceGenerationService,
    ) -> None:
        """code_case submission errors should NOT produce mistake_analysis or error pattern stats."""
        tmp_dir = tempfile.mkdtemp()
        try:
            config = {
                "knowledge_node_id": "KB/tree_binary_tree/preorder_recursive",
                "practice_items": [
                    {"id": "cc_01", "type": "code_case", "max_score": 100, "stub": ""},
                ],
            }
            _make_practice_yaml(tmp_dir, "KB/tree_binary_tree/preorder_recursive", config)
            reset_practice_config_loader()
            init_practice_config_loader(tmp_dir)
            ctx = self._make_code_case_context(db_session)

            # Act — submit non-passing code_case (empty code)
            input_data = PracticeSubmissionInput(
                items=[PracticeItemAnswer(item_id="cc_01", type="code_case", code="")]
            )
            result = _submit_practice(
                db_session,
                session_id=ctx["session_id"],
                node_id=ctx["node_id"],
                input_data=input_data,
                practice_config_loader=get_practice_config_loader(),
                resource_generation=resource_generation_service,
            )
            assert result.total_score == 0

            # Assert 1 — NO mistake_analysis ResourceItem was created
            analysis = db_session.scalar(
                select(ResourceItem).where(
                    ResourceItem.learning_pack_id == ctx["pack_id"],
                    ResourceItem.type == ResourceType.MISTAKE_ANALYSIS,
                )
            )
            assert analysis is None, (
                "code_case must NOT create a mistake_analysis resource"
            )

            # Assert 2 — error_mode_stats remain at default (all zeros)
            profile = db_session.get(StudentProfile, ctx["profile_id"])
            assert profile is not None
            assert profile.error_mode_stats == default_error_mode_stats(), (
                "code_case must NOT update error_mode_stats"
            )

            # Assert 3 — weak_modules unchanged (no weak signal produced)
            assert profile.weak_modules == [], (
                "code_case must NOT produce weak_module signals via practice submission"
            )

            # Assert 4 — node is NOT completed (non-passing)
            node = db_session.get(LearningPathNode, ctx["node_id"])
            assert node is not None
            assert node.status != LearningPathNodeStatus.COMPLETED.value
        finally:
            reset_practice_config_loader()


# ── Fake loader for practice-view tests ────────────────────────────


class FakeCourseFactLoader:
    """Stub that returns CourseFactNode instances from a dict by node_id."""

    def __init__(self, nodes: dict[str, Any]) -> None:
        self._nodes = nodes

    def get_node(self, node_id: str) -> Any | None:
        return self._nodes.get(node_id)


# ── PracticeExample Model Tests ────────────────────────────────────


class TestPracticeExample:
    """Tests for the ``PracticeExample`` model."""

    def test_construct_with_all_fields(self) -> None:
        from app.services.practice_config import PracticeExample

        ex = PracticeExample(
            name="standard_tree",
            input="[1, 2, 3]",
            expected="[1, 2, 3]",
            explanation="Standard binary tree.",
        )
        assert ex.name == "standard_tree"
        assert ex.input == "[1, 2, 3]"
        assert ex.expected == "[1, 2, 3]"
        assert ex.explanation == "Standard binary tree."

    def test_construct_without_explanation(self) -> None:
        from app.services.practice_config import PracticeExample

        ex = PracticeExample(
            name="empty_tree",
            input="[]",
            expected="[]",
        )
        assert ex.name == "empty_tree"
        assert ex.input == "[]"
        assert ex.expected == "[]"
        assert ex.explanation is None

    def test_roundtrip_serialization(self) -> None:
        from app.services.practice_config import PracticeExample

        ex = PracticeExample(
            name="sample",
            input="a",
            expected="b",
            explanation="test",
        )
        d = ex.model_dump()
        assert d == {
            "name": "sample",
            "input": "a",
            "expected": "b",
            "explanation": "test",
        }


# ── Get Node Practice View Tests ───────────────────────────────────


class TestGetNodePractice:
    """Tests for ``get_node_practice_view`` — the student-facing practice read model."""

    def test_get_practice_returns_items_for_tree_node(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Tree binary tree node should return quiz_01 + lab_01, no code_01."""
        from app.services.course_fact_loader import (
            CourseFactNode,
            CourseResourceType,
            ResourceTemplateAnchor,
        )
        from app.services.practice_submissions import get_node_practice_view

        fake_loader = FakeCourseFactLoader({
            "KB/tree_binary_tree/preorder_recursive": CourseFactNode(
                nodeId="KB/tree_binary_tree/preorder_recursive",
                module="tree_binary_tree",
                title="前序遍历",
                nodeType="remedial",
                knowledgeNodeRefs=["KB/tree_binary_tree/preorder_recursive"],
                prerequisiteNodeIds=[],
                resourceTemplateRefs=["static/code_lab/tree/preorder"],
                practiceConfigRef="KB/tree_binary_tree/preorder_recursive",
                template_anchor=ResourceTemplateAnchor(
                    resource_type=CourseResourceType.CODE_LAB,
                    template_path="static/code_lab/tree/preorder",
                ),
            ),
        })

        result = get_node_practice_view(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            practice_config_loader=get_practice_config_loader(),
            course_fact_loader=fake_loader,
        )

        assert result["nodeId"] == str(learning_context["node_id"])
        assert result["title"] == "前序遍历"
        assert result["passingScore"] == 60

        item_ids = [item["id"] for item in result["items"]]
        assert "quiz_01" in item_ids, "should include quiz_01 (practice_quiz)"
        assert "lab_01" in item_ids, "should include lab_01 (code_lab)"
        assert "code_01" not in item_ids, \
            "code_01 (code_case) should be filtered out for code_lab-anchored node"

        # Verify quiz_01 shape
        quiz = next(item for item in result["items"] if item["id"] == "quiz_01")
        assert quiz["type"] == "practice_quiz"
        assert quiz["maxScore"] == 40
        assert len(quiz["questions"]) == 2
        for q in quiz["questions"]:
            assert "questionId" in q
            assert "prompt" in q
            assert "options" in q

        # Verify lab_01 shape
        lab = next(item for item in result["items"] if item["id"] == "lab_01")
        assert lab["type"] == "code_lab"
        assert lab["maxScore"] == 30
        assert lab["spec"] == {"language": "python"}
        # stub is not set in the practice config for lab_01, so it's None
        assert lab["stub"] is None
        # code_lab should not have questions
        assert lab.get("questions") is None

    def test_get_practice_returns_items_for_shallow_node(
        self,
        db_session: Session,
        two_node_learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Shallow module node should return quiz_01 + code_01, no lab_01."""
        from app.services.course_fact_loader import (
            CourseFactNode,
            CourseResourceType,
            ResourceTemplateAnchor,
        )
        from app.services.practice_submissions import get_node_practice_view

        fake_loader = FakeCourseFactLoader({
            "KB/linear_list/sequential_list_ops": CourseFactNode(
                nodeId="KB/linear_list/sequential_list_ops",
                module="linear_list",
                title="顺序表基础操作",
                nodeType="remedial",
                knowledgeNodeRefs=["KB/linear_list/sequential_list_ops"],
                prerequisiteNodeIds=[],
                resourceTemplateRefs=["static/code_case/linear_list/ops"],
                practiceConfigRef="KB/linear_list/sequential_list_ops",
                template_anchor=ResourceTemplateAnchor(
                    resource_type=CourseResourceType.CODE_CASE,
                    template_path="static/code_case/linear_list/ops",
                ),
            ),
        })

        result = get_node_practice_view(
            db_session,
            session_id=two_node_learning_context["session_id"],
            node_id=two_node_learning_context["next_node_id"],
            practice_config_loader=get_practice_config_loader(),
            course_fact_loader=fake_loader,
        )

        assert result["title"] == "顺序表基础操作"
        assert result["passingScore"] == 60

        item_ids = [item["id"] for item in result["items"]]
        assert "quiz_01" in item_ids, "should include quiz_01 (practice_quiz)"
        assert "code_01" in item_ids, "should include code_01 (code_case)"
        assert "lab_01" not in item_ids, \
            "lab_01 (code_lab) should be filtered out for code_case-anchored node"

        # Verify code_01 shape
        code = next(item for item in result["items"] if item["id"] == "code_01")
        assert code["type"] == "code_case"
        assert code["maxScore"] == 30
        assert code["stub"] == ""
        assert code.get("questions") is None

    def test_get_practice_includes_new_code_lab_fields(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Code lab items must project new fields (None if not configured)."""
        from app.services.course_fact_loader import (
            CourseFactNode,
            CourseResourceType,
            ResourceTemplateAnchor,
        )
        from app.services.practice_submissions import get_node_practice_view

        fake_loader = FakeCourseFactLoader({
            "KB/tree_binary_tree/preorder_recursive": CourseFactNode(
                nodeId="KB/tree_binary_tree/preorder_recursive",
                module="tree_binary_tree",
                title="前序遍历",
                nodeType="remedial",
                knowledgeNodeRefs=["KB/tree_binary_tree/preorder_recursive"],
                prerequisiteNodeIds=[],
                resourceTemplateRefs=["static/code_lab/tree/preorder"],
                practiceConfigRef="KB/tree_binary_tree/preorder_recursive",
                template_anchor=ResourceTemplateAnchor(
                    resource_type=CourseResourceType.CODE_LAB,
                    template_path="static/code_lab/tree/preorder",
                ),
            ),
        })

        result = get_node_practice_view(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            practice_config_loader=get_practice_config_loader(),
            course_fact_loader=fake_loader,
        )

        lab = next(item for item in result["items"] if item["id"] == "lab_01")
        # New fields should be present (None for the fake config used in tests)
        assert "prompt" in lab
        assert "description" in lab
        assert "languageOptions" in lab
        assert "starterCode" in lab
        assert "examples" in lab
        assert "constraints" in lab

        # Quiz items should also have these fields set to None
        quiz = next(item for item in result["items"] if item["id"] == "quiz_01")
        assert quiz.get("prompt") is None
        assert quiz.get("description") is None
        assert quiz.get("languageOptions") is None
        assert quiz.get("starterCode") is None
        assert quiz.get("examples") is None
        assert quiz.get("constraints") is None

    def test_get_practice_hides_correct_answer(
        self,
        db_session: Session,
        learning_context: dict[str, Any],
        course_fact_dir: str,  # noqa: ARG002
    ) -> None:
        """Student-facing practice view must NOT include correctAnswer."""
        from app.services.course_fact_loader import (
            CourseFactNode,
            CourseResourceType,
            ResourceTemplateAnchor,
        )
        from app.services.practice_submissions import get_node_practice_view

        fake_loader = FakeCourseFactLoader({
            "KB/tree_binary_tree/preorder_recursive": CourseFactNode(
                nodeId="KB/tree_binary_tree/preorder_recursive",
                module="tree_binary_tree",
                title="前序遍历",
                nodeType="remedial",
                knowledgeNodeRefs=["KB/tree_binary_tree/preorder_recursive"],
                prerequisiteNodeIds=[],
                resourceTemplateRefs=["static/code_lab/tree/preorder"],
                practiceConfigRef="KB/tree_binary_tree/preorder_recursive",
                template_anchor=ResourceTemplateAnchor(
                    resource_type=CourseResourceType.CODE_LAB,
                    template_path="static/code_lab/tree/preorder",
                ),
            ),
        })

        result = get_node_practice_view(
            db_session,
            session_id=learning_context["session_id"],
            node_id=learning_context["node_id"],
            practice_config_loader=get_practice_config_loader(),
            course_fact_loader=fake_loader,
        )

        # For each question in quiz items, verify correctAnswer is absent
        for item in result["items"]:
            if item["type"] == "practice_quiz":
                for question in item.get("questions", []):
                    assert "correctAnswer" not in question, \
                        "correctAnswer must NOT appear in the student-facing view"
                    assert "correct_answer" not in question, \
                        "correct_answer (unaliased) must NOT appear either"
