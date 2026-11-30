"""Mistake analysis auto-generation tests for code_lab judge results."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch
from uuid import UUID

import pytest
from fastapi import Response
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.learning_sessions import (
    CodeLabSubmissionRequest,
    CreateLearningSessionRequest,
    ProfilingGoal,
    ProfilingSelfAssessment,
    ProfilingSubmissionRequest,
    MainPathModule,
    StuckPointType,
    create_code_lab_submission,
    create_learning_session,
    create_profiling_submission,
    get_learning_session,
)
from app.db.base import Base
from app.models.runtime import (
    LearningSession,
    ResourceItem,
    ResourceType,
)
from app.services.code_lab import (
    CaseExecution,
    CodeLabSubmissionValidationError,
    JudgeInfrastructureError,
    JudgeResult,
    PreorderExecution,
    _upsert_mistake_analysis,
)
from app.services.profile_analysis import RuleBasedProfileAnalysisService
from app.services.resource_generation import StaticResourceGenerationService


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


class FakePreorderJudge:
    def __init__(self, execution: PreorderExecution | None = None) -> None:
        self.execution = execution or preorder_success_execution()
        self.received_code: str | None = None
        self.fail_with_infra_error: bool = False

    def execute_preorder(self, raw_code: str) -> PreorderExecution:
        self.received_code = raw_code
        if self.fail_with_infra_error:
            raise JudgeInfrastructureError("Piston API unreachable")
        return self.execution


def preorder_success_execution() -> PreorderExecution:
    return PreorderExecution(
        cases=[
            CaseExecution("standard_tree", [1, 2, 3], [1, 2, 3]),
            CaseExecution("empty_tree", [], []),
            CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
        ]
    )


def preorder_fail_execution() -> PreorderExecution:
    """A failing execution where empty_tree case errors (no null safety)."""
    return PreorderExecution(
        cases=[
            CaseExecution("standard_tree", [1, 2, 3], [1, 2, 3]),
            CaseExecution("empty_tree", [], None, "AttributeError: 'NoneType' object"),
            CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
        ]
    )


def _resource_id(session_body: dict, resource_type: str) -> str:
    for resource in session_body["currentLearningPack"]["resources"]:
        if resource["type"] == resource_type:
            return resource["resourceItemId"]
    raise AssertionError(f"resource type not found: {resource_type}")


def _do_complete_learning(
    session_factory: sessionmaker[Session],
    session_id: UUID,
) -> None:
    """Mark the current learning node as complete before submitting code_lab."""
    from app.services.workspace import complete_learning

    with session_factory() as db:
        from app.api.routes.learning_sessions import get_learning_session
        body = get_learning_session(session_id, db)
    pack = body["currentLearningPack"]
    assert pack is not None, "currentLearningPack must exist before completing learning"
    node_id = UUID(pack["learningPathNodeId"])
    with session_factory() as db:
        complete_learning(db, session_id, node_id)


def _get_mistake_analysis(db: Session, pack_id: UUID) -> ResourceItem | None:
    return db.scalar(
        select(ResourceItem).where(
            ResourceItem.learning_pack_id == pack_id,
            ResourceItem.type == ResourceType.MISTAKE_ANALYSIS,
        )
    )


def _do_profiling(session_factory: sessionmaker[Session], session_id: UUID) -> dict:
    """Submit profiling to transition from IDLE to DIAGNOSING."""
    with session_factory() as db:
        return create_profiling_submission(
            session_id,
            ProfilingSubmissionRequest(
                goal=ProfilingGoal(exam="408", targetStage="data_structure_review"),
                selfAssessment=ProfilingSelfAssessment(
                    weakModules=[MainPathModule.TREE_BINARY_TREE],
                    stuckPointTypes=[StuckPointType.CODE_IMPLEMENTATION],
                ),
            ),
            db,
            RuleBasedProfileAnalysisService(),
        )


def _do_diagnosis(session_factory: sessionmaker[Session], session_id: UUID) -> dict[str, object]:
    """Complete diagnosis to transition from DIAGNOSING to AWAITING_FEEDBACK."""
    from app.api.routes.learning_sessions import (
        DiagnosisSubmissionRequest,
        create_diagnosis_submission,
        get_diagnosis_service,
        get_path_planning_service,
        read_diagnosis_questions,
    )
    from app.services.diagnosis import _DIAGNOSIS_QUESTION_BANK

    with session_factory() as db:
        read_diagnosis_questions(session_id, db, get_diagnosis_service())

    bank = _DIAGNOSIS_QUESTION_BANK.get("tree_binary_tree", [])
    bank_by_id = {q.question_id: q for q in bank}

    with session_factory() as db:
        q_result = read_diagnosis_questions(session_id, db, get_diagnosis_service())
    answers = {q["questionId"]: bank_by_id[q["questionId"]].correct_answer for q in q_result["questions"] if q["questionId"] in bank_by_id}

    with session_factory() as db:
        return create_diagnosis_submission(
            session_id,
            DiagnosisSubmissionRequest(answers=answers),
            db,
            get_diagnosis_service(),
            get_path_planning_service(),
            StaticResourceGenerationService(),
        )


def test_generated_on_failure(session_factory: sessionmaker[Session]) -> None:
    """Submitting failing code with error tags creates a mistake_analysis resource."""
    judge = FakePreorderJudge(preorder_fail_execution())

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    _do_complete_learning(session_factory, session_id)
    with session_factory() as db:
        session_body = get_learning_session(session_id, db)
    pack_id = UUID(session_body["currentLearningPack"]["learningPackId"])
    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return [root.val]\n",
            ),
            db,
            judge,
        )

    with session_factory() as db:
        analysis = _get_mistake_analysis(db, pack_id)
        assert analysis is not None
        assert analysis.type == ResourceType.MISTAKE_ANALYSIS
        assert analysis.title == "错题卡点解析"
        assert analysis.completion_status == "not_started"
        assert "errorModes" in analysis.content
        assert len(analysis.content["errorModes"]) > 0
        assert "suggestions" in analysis.content


def test_upsert_not_append(session_factory: sessionmaker[Session]) -> None:
    """Submitting failing code twice updates the same analysis, does not add a second."""
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    _do_complete_learning(session_factory, session_id)
    with session_factory() as db:
        session_body = get_learning_session(session_id, db)
    pack_id = UUID(session_body["currentLearningPack"]["learningPackId"])
    code_lab_id = _resource_id(session_body, "code_lab")

    # First submission: empty_tree fails
    judge1 = FakePreorderJudge(preorder_fail_execution())
    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return [root.val]\n",
            ),
            db,
            judge1,
        )

    with session_factory() as db:
        analysis_after_first = _get_mistake_analysis(db, pack_id)
        assert analysis_after_first is not None

    # Second submission with different error (order wrong)
    judge2 = FakePreorderJudge(
        PreorderExecution(
            cases=[
                CaseExecution("standard_tree", [1, 2, 3], [2, 1, 3]),
                CaseExecution("empty_tree", [], []),
                CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
            ]
        )
    )
    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            judge2,
        )

    with session_factory() as db:
        analyses = list(
            db.scalars(
                select(ResourceItem).where(
                    ResourceItem.learning_pack_id == pack_id,
                    ResourceItem.type == ResourceType.MISTAKE_ANALYSIS,
                )
            ).all()
        )
        assert len(analyses) == 1
        assert analyses[0].id == analysis_after_first.id
        assert analyses[0].completion_status == "not_started"


def test_not_generated_on_pass(session_factory: sessionmaker[Session]) -> None:
    """Passing code_lab does not generate a mistake_analysis."""
    judge = FakePreorderJudge(preorder_success_execution())

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    _do_complete_learning(session_factory, session_id)
    with session_factory() as db:
        session_body = get_learning_session(session_id, db)
    pack_id = UUID(session_body["currentLearningPack"]["learningPackId"])
    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            judge,
        )

    with session_factory() as db:
        analysis = _get_mistake_analysis(db, pack_id)
        assert analysis is None


def test_not_generated_on_static_reject(session_factory: sessionmaker[Session]) -> None:
    """Static prefilter rejection does not generate a mistake_analysis."""
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    _do_complete_learning(session_factory, session_id)
    with session_factory() as db:
        session_body = get_learning_session(session_id, db)
    pack_id = UUID(session_body["currentLearningPack"]["learningPackId"])
    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        with pytest.raises(CodeLabSubmissionValidationError):
            create_code_lab_submission(
                session_id,
                CodeLabSubmissionRequest(
                    resourceItemId=code_lab_id,
                    rawCode="def wrong_name(root):\n    return []\n",
                ),
                db,
                FakePreorderJudge(preorder_success_execution()),
            )

    with session_factory() as db:
        analysis = _get_mistake_analysis(db, pack_id)
        assert analysis is None


def test_not_generated_on_piston_failure(session_factory: sessionmaker[Session]) -> None:
    """Piston infrastructure failure does not generate a mistake_analysis."""
    judge = FakePreorderJudge(preorder_success_execution())
    judge.fail_with_infra_error = True

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    _do_complete_learning(session_factory, session_id)
    with session_factory() as db:
        session_body = get_learning_session(session_id, db)
    pack_id = UUID(session_body["currentLearningPack"]["learningPackId"])
    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            judge,
        )

    with session_factory() as db:
        analysis = _get_mistake_analysis(db, pack_id)
        assert analysis is None


def test_upsert_retry_on_integrity_error(session_factory: sessionmaker[Session]) -> None:
    """When flush raises IntegrityError, _upsert_mistake_analysis retries as update.

    Simulates two concurrent requests both inserting the first mistake_analysis.
    The loser hits the unique constraint and falls back to updating the winner's row.
    """
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )

    session_id = UUID(session_body["sessionId"])

    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    _do_complete_learning(session_factory, session_id)
    with session_factory() as db:
        session_body = get_learning_session(session_id, db)
    pack_id = UUID(session_body["currentLearningPack"]["learningPackId"])

    # Pre-insert a mistake_analysis to simulate the "winner"
    with session_factory() as db:
        existing = ResourceItem(
            learning_pack_id=pack_id,
            position=99,
            type=ResourceType.MISTAKE_ANALYSIS,
            title="旧错题解析",
            content={"errorModes": ["BASE_CASE_MISSING"], "suggestions": "old"},
            source_refs=[],
        )
        db.add(existing)
        db.commit()

    judge_result = JudgeResult(
        passed=False,
        failed_cases=["empty_tree"],
        error_mode_tags=["NULL_SAFETY"],
        style_hints=[],
        source_refs=[],
        judge_output={},
    )

    with session_factory() as db:
        session = db.get(LearningSession, UUID(session_body["sessionId"]))
        first_scalar = True
        first_flush = True
        real_scalar = db.scalar
        real_flush = db.flush

        def fake_scalar(statement: Any, *args: Any, **kw: Any) -> Any:
            nonlocal first_scalar
            if first_scalar:
                first_scalar = False
                return None  # Force insert path
            return real_scalar(statement, *args, **kw)

        def fake_flush(objects: Any = None) -> None:
            nonlocal first_flush
            if first_flush:
                first_flush = False
                raise IntegrityError("concurrent insert", orig=None, params=None)
            real_flush(objects)

        with patch.object(db, "scalar", new=fake_scalar), patch.object(
                db, "flush", new=fake_flush
        ):
            # Should NOT raise — IntegrityError is caught and retried as update
            _upsert_mistake_analysis(db, session, judge_result)
            db.commit()  # _upsert_mistake_analysis only flushes; caller commits

    # Verify the existing row was updated, not duplicated
    with session_factory() as db:
        analyses = list(
            db.scalars(
                select(ResourceItem).where(
                    ResourceItem.learning_pack_id == pack_id,
                    ResourceItem.type == ResourceType.MISTAKE_ANALYSIS,
                )
            ).all()
        )
        assert len(analyses) == 1
        assert analyses[0].title == "错题卡点解析"
        assert analyses[0].completion_status == "not_started"
        assert analyses[0].content["errorModes"] == ["NULL_SAFETY"]
