"""Resource-oriented learning session and code-lab API tests."""

from collections.abc import Callable, Iterator
import json
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import HTTPException, Response
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.learning_sessions import (
    CodeLabSubmissionRequest,
    CreateLearningSessionRequest,
    MainPathModule,
    NodeFeedbackRequest,
    ProfilingConstraints,
    ProfilingGoal,
    ProfilingPreferences,
    ProfilingSelfAssessment,
    ProfilingSubmissionRequest,
    StuckPointType,
    complete_resource_item,
    create_code_lab_submission,
    create_learning_session,
    create_node_feedback,
    create_profiling_submission,
    get_code_lab_submission,
    get_learning_session,
    get_profile_analysis_service,
    get_task,
)
from app.db.base import Base
from app.models.resource_studio import ResourceStudioVersion
from app.models.runtime import (
    AsyncTask,
    CodeLabSubmission,
    CodeLabSubmissionAttempt,
    CodeSubmissionAttemptStatus,
    CodeSubmissionInputMode,
    CodeSubmissionRejectionCode,
    ERROR_MODE_TAGS,
    LearningPack,
    LearningPackStatus,
    LearningPath,
    LearningPathNode,
    LearningPathNodeCompletionMode,
    LearningPathNodeStatus,
    LearningSession,
    LearningSessionState,
    NodeConversation,
    NodeConversationMessage,
    NodeConversationMessageRole,
    NodeConversationMessageStatus,
    NodeFeedback,
    ProfilingSubmission,
    ResourceFeedback,
    STYLE_HINT_TAGS,
    StudentProfile,
)
from app.services.code_lab import CaseExecution, CodeLabSubmissionValidationError, JudgeInfrastructureError, PreorderExecution
from app.services.learning_sessions import open_path_node
from app.services.llm_profile_analysis import LLMProfileAnalysisError
from app.services.profile_analysis import ProfileAnalysisService, RuleBasedProfileAnalysisService
from app.services.resource_generation import ResourceGenerationService, StaticResourceGenerationService


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler: Any, **kw: Any) -> str:
    return "JSON"


class FakePreorderJudge:
    def __init__(self, execution: PreorderExecution) -> None:
        self.execution = execution
        self.received_code: str | None = None

    def execute_preorder(self, raw_code: str) -> PreorderExecution:
        self.received_code = raw_code
        return self.execution


class FailingProfileAnalysisService:
    provider_name = "llm"

    def create_initial_profile(self, **kwargs: object) -> object:
        raise LLMProfileAnalysisError("Profile analysis is temporarily unavailable.")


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


def _do_profiling(
        session_factory: sessionmaker[Session],
        session_id: UUID,
        profile_analysis: ProfileAnalysisService | None = None,
        resource_generation: ResourceGenerationService | None = None,
) -> dict[str, Any]:
    """Submit profiling evidence to transition from IDLE to DIAGNOSING.

    The deprecated resource_generation parameter is ignored; profiling no longer
    creates a learning path/pack directly.
    """
    if profile_analysis is None:
        profile_analysis = RuleBasedProfileAnalysisService()
    with session_factory() as db:
        return create_profiling_submission(
            session_id,
            ProfilingSubmissionRequest(
                goal=ProfilingGoal(exam="408", targetStage="data_structure_review"),
                selfAssessment=ProfilingSelfAssessment(
                    weakModules=[MainPathModule.TREE_BINARY_TREE],
                    stuckPointTypes=[StuckPointType.CODE_IMPLEMENTATION],
                ),
                notes="保留原始建档备注",
            ),
            db,
            profile_analysis,
        )


def _do_profiling_and_diagnosis(
        session_factory: sessionmaker[Session],
        session_id: UUID,
        profile_analysis: ProfileAnalysisService | None = None,
) -> dict[str, Any]:
    """Submit profiling + diagnosis + learning completion.

    Transitions from IDLE through DIAGNOSING to AWAITING_FEEDBACK,
    then marks the node as completed so code_lab can be submitted.

    Most integration tests that exercise code_lab / mistake_analysis /
    node_feedback should use this helper.
    """
    _do_profiling(session_factory, session_id, profile_analysis)
    result = _do_diagnosis(session_factory, session_id)
    _do_complete_learning(session_factory, session_id)
    return result


def _do_diagnosis(
        session_factory: sessionmaker[Session],
        session_id: UUID,
) -> dict[str, Any]:
    """Complete diagnosis to transition from DIAGNOSING to AWAITING_FEEDBACK."""
    from app.api.routes.learning_sessions import (
        DiagnosisSubmissionRequest,
        create_diagnosis_submission,
        read_diagnosis_questions,
        get_diagnosis_service,
        get_path_planning_service,
    )
    from app.services.diagnosis import _DIAGNOSIS_QUESTION_BANK

    with session_factory() as db:
        read_diagnosis_questions(session_id, db, get_diagnosis_service())

    bank = _DIAGNOSIS_QUESTION_BANK.get("tree_binary_tree", [])
    bank_by_id = {q.question_id: q for q in bank}

    with session_factory() as db:
        q_result = read_diagnosis_questions(session_id, db, get_diagnosis_service())
    questions = q_result["questions"]
    submitted_ids = set()
    answers: dict[str, str] = {}
    for q in questions:
        qid = q["questionId"]
        if qid in submitted_ids:
            continue
        submitted_ids.add(qid)
        if qid in bank_by_id:
            answers[qid] = bank_by_id[qid].correct_answer

    with session_factory() as db:
        return create_diagnosis_submission(
            session_id,
            DiagnosisSubmissionRequest(answers=answers),
            db,
            get_diagnosis_service(),
            get_path_planning_service(),
            StaticResourceGenerationService(),
        )


def _do_complete_learning(
    session_factory: sessionmaker[Session],
    session_id: UUID,
) -> None:
    """Mark the current learning node as complete before submitting code_lab."""
    from app.services.workspace import complete_learning

    with session_factory() as db:
        body = get_learning_session(session_id, db)
    pack = body["currentLearningPack"]
    assert pack is not None, "currentLearningPack must exist before completing learning"
    node_id = UUID(pack["learningPathNodeId"])
    with session_factory() as db:
        complete_learning(db, session_id, node_id)


def _open_current_node(
    session_factory: sessionmaker[Session],
    session_id: UUID,
    session_body: dict[str, Any],
) -> dict[str, Any]:
    """Open the first (and only) path node. Returns the open_path_node response."""
    node_id = UUID(session_body["currentLearningPack"]["learningPathNodeId"])
    with session_factory() as db:
        return open_path_node(db, session_id, node_id, StaticResourceGenerationService())


def test_create_learning_session_returns_view_and_location(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        response = Response()
        body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            response,
            db,
        )

    assert response.headers["location"] == f"/api/v1/learning-sessions/{body['sessionId']}"
    assert body["studentId"] == "demo_student"
    assert body["state"] == "IDLE"
    assert body["currentProfileId"] is None
    assert body["currentLearningPathId"] is None
    assert body["currentLearningPack"] is None
    assert body["nextAction"] == "submit_profiling"
    assert body["profileSignals"] == {"weakModules": [], "stuckPointTypes": []}
    assert body["pathWeaknessAnchors"] == []

    with session_factory() as db:
        assert get_learning_session(UUID(body["sessionId"]), db) == body


def _create_session_projection_fixture(
    session_factory: sessionmaker[Session],
    *,
    weak_modules: list[str],
    stuck_point_types: list[str] | None = None,
    nodes: list[dict[str, Any]],
) -> tuple[UUID, dict[str, UUID]]:
    """Create a minimal session/profile/path graph for projection tests."""
    with session_factory() as db:
        learning_session = LearningSession(
            student_id="demo_student",
            state=LearningSessionState.AWAITING_FEEDBACK,
        )
        db.add(learning_session)
        db.flush()

        profile = StudentProfile(
            student_id=learning_session.student_id,
            learning_session_id=learning_session.id,
            version=1,
            summary="测试画像",
            weak_modules=[
                {"module": module, "source": "test", "confidence": 0.8}
                for module in weak_modules
            ],
            stuck_point_types=[
                {"type": stuck_type, "source": "test", "confidence": 0.7}
                for stuck_type in (stuck_point_types or [])
            ],
            analysis_provider="rule_based",
        )
        db.add(profile)
        db.flush()

        path = LearningPath(
            learning_session_id=learning_session.id,
            profile_id=profile.id,
            version=1,
            rationale="测试路径",
        )
        db.add(path)
        db.flush()

        node_ids: dict[str, UUID] = {}
        for index, spec in enumerate(nodes, start=1):
            node = LearningPathNode(
                learning_path_id=path.id,
                position=index,
                node_type=spec.get("node_type", "remedial"),
                module=spec["module"],
                title=spec["title"],
                status=spec["status"],
                completion_mode=spec.get(
                    "completion_mode",
                    LearningPathNodeCompletionMode.MAINLINE.value,
                ),
                best_score=spec.get("best_score"),
                rationale=spec.get("rationale", "测试推荐理由"),
                knowledge_node_refs=spec.get("knowledge_node_refs", []),
            )
            db.add(node)
            db.flush()
            node_ids[spec["key"]] = node.id

        learning_session.current_profile_id = profile.id
        learning_session.current_learning_path_id = path.id
        db.commit()
        return learning_session.id, node_ids


def test_learning_session_projection_returns_active_weakness_anchor(
    session_factory: sessionmaker[Session],
) -> None:
    session_id, node_ids = _create_session_projection_fixture(
        session_factory,
        weak_modules=["tree_binary_tree"],
        stuck_point_types=["code_implementation"],
        nodes=[
            {
                "key": "linear_done",
                "module": "linear_list",
                "title": "顺序表插入与删除",
                "status": LearningPathNodeStatus.COMPLETED.value,
            },
            {
                "key": "tree_active",
                "module": "tree_binary_tree",
                "title": "二叉树前序遍历",
                "status": LearningPathNodeStatus.AVAILABLE.value,
            },
            {
                "key": "tree_later",
                "module": "tree_binary_tree",
                "title": "二叉树构造",
                "status": LearningPathNodeStatus.LOCKED.value,
            },
        ],
    )

    with session_factory() as db:
        view = get_learning_session(session_id, db)

    assert view["profileSignals"] == {
        "weakModules": [{"id": "tree_binary_tree", "label": "树与二叉树"}],
        "stuckPointTypes": [{"id": "code_implementation", "label": "代码实现困难"}],
    }
    assert view["pathWeaknessAnchors"] == [{
        "weakModuleId": "tree_binary_tree",
        "anchorPathNodeId": str(node_ids["tree_active"]),
        "relatedPathNodeIds": [
            str(node_ids["tree_active"]),
            str(node_ids["tree_later"]),
        ],
        "anchorStatus": "active",
        "reasonCode": "first_accessible_unfinished_node",
        "reason": "该薄弱模块来自你的学生画像，系统将它锚定到当前路径中第一个未完成且可访问的相关节点。",
    }]


def test_learning_session_projection_labels_searching_weak_module(
    session_factory: sessionmaker[Session],
) -> None:
    session_id, node_ids = _create_session_projection_fixture(
        session_factory,
        weak_modules=["searching"],
        nodes=[
            {
                "key": "searching_active",
                "module": "searching",
                "title": "折半查找判定树",
                "status": LearningPathNodeStatus.AVAILABLE.value,
            },
        ],
    )

    with session_factory() as db:
        view = get_learning_session(session_id, db)

    assert view["profileSignals"]["weakModules"] == [{"id": "searching", "label": "查找"}]
    assert view["pathWeaknessAnchors"][0]["weakModuleId"] == "searching"
    assert view["pathWeaknessAnchors"][0]["anchorPathNodeId"] == str(node_ids["searching_active"])


def test_learning_session_projection_returns_upcoming_weakness_anchor(
    session_factory: sessionmaker[Session],
) -> None:
    session_id, node_ids = _create_session_projection_fixture(
        session_factory,
        weak_modules=["tree_binary_tree"],
        nodes=[
            {
                "key": "tree_locked",
                "module": "tree_binary_tree",
                "title": "二叉树前序遍历",
                "status": LearningPathNodeStatus.LOCKED.value,
            },
            {
                "key": "tree_locked_later",
                "module": "tree_binary_tree",
                "title": "二叉树构造",
                "status": LearningPathNodeStatus.LOCKED.value,
            },
        ],
    )

    with session_factory() as db:
        view = get_learning_session(session_id, db)

    assert view["pathWeaknessAnchors"][0]["anchorPathNodeId"] == str(node_ids["tree_locked"])
    assert view["pathWeaknessAnchors"][0]["relatedPathNodeIds"] == [
        str(node_ids["tree_locked"]),
        str(node_ids["tree_locked_later"]),
    ]
    assert view["pathWeaknessAnchors"][0]["anchorStatus"] == "upcoming"
    assert view["pathWeaknessAnchors"][0]["reasonCode"] == "first_upcoming_unfinished_node"


def test_learning_session_projection_returns_reinforced_weakness_anchor(
    session_factory: sessionmaker[Session],
) -> None:
    session_id, node_ids = _create_session_projection_fixture(
        session_factory,
        weak_modules=["tree_binary_tree"],
        nodes=[
            {
                "key": "tree_done_first",
                "module": "tree_binary_tree",
                "title": "二叉树前序遍历",
                "status": LearningPathNodeStatus.COMPLETED.value,
                "best_score": 82,
            },
            {
                "key": "tree_done_last",
                "module": "tree_binary_tree",
                "title": "二叉树构造",
                "status": LearningPathNodeStatus.COMPLETED.value,
                "best_score": 91,
            },
        ],
    )

    with session_factory() as db:
        view = get_learning_session(session_id, db)

    assert view["pathWeaknessAnchors"][0]["anchorPathNodeId"] == str(node_ids["tree_done_last"])
    assert view["pathWeaknessAnchors"][0]["anchorStatus"] == "reinforced"
    assert view["pathWeaknessAnchors"][0]["reasonCode"] == "last_completed_related_node"


def test_learning_session_projection_keeps_unanchored_weak_module_in_profile_signals(
    session_factory: sessionmaker[Session],
) -> None:
    session_id, _ = _create_session_projection_fixture(
        session_factory,
        weak_modules=["unsupported_module"],
        nodes=[
            {
                "key": "tree",
                "module": "tree_binary_tree",
                "title": "二叉树前序遍历",
                "status": LearningPathNodeStatus.AVAILABLE.value,
            },
        ],
    )

    with session_factory() as db:
        view = get_learning_session(session_id, db)

    assert view["profileSignals"]["weakModules"] == [{"id": "unsupported_module", "label": "unsupported_module"}]
    assert view["pathWeaknessAnchors"] == []


def test_profiling_submission_maps_llm_unavailable_to_503(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )

    with session_factory() as db:
        with pytest.raises(LLMProfileAnalysisError) as exc_info:
            create_profiling_submission(
                UUID(session_body["sessionId"]),
                ProfilingSubmissionRequest(
                    goal=ProfilingGoal(exam="408", targetStage="data_structure_review"),
                    selfAssessment=ProfilingSelfAssessment(
                        weakModules=[MainPathModule.TREE_BINARY_TREE],
                    ),
                ),
                db,
                FailingProfileAnalysisService(),  # type: ignore[arg-type]
            )

    assert str(exc_info.value) == "Profile analysis is temporarily unavailable."


def test_submit_code_lab_persists_iterative_style_hint_and_updates_profile(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    profiling_result = _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    _do_complete_learning(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    code_lab_id = _resource_id(session_body, "code_lab")

    judge = FakePreorderJudge(preorder_success_execution())
    with session_factory() as db:
        accepted = create_code_lab_submission(
            UUID(session_body["sessionId"]),
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode=(
                    "result = []\n"
                    "stack = [root] if root else []\n"
                    "while stack:\n"
                    "    node = stack.pop()\n"
                    "    result.append(node.val)\n"
                    "    if node.right:\n"
                    "        stack.append(node.right)\n"
                    "    if node.left:\n"
                    "        stack.append(node.left)\n"
                    "return result\n"
                ),
            ),
            db,
            judge,
        )
    assert accepted["status"] == "completed"
    assert judge.received_code is not None
    assert judge.received_code.startswith("def preorder_traversal(root):")
    assert "    result = []" in judge.received_code

    with session_factory() as db:
        assert get_task(UUID(accepted["taskId"]), db)["result"] == {
            "submissionId": accepted["submissionId"]
        }
        result = get_code_lab_submission(UUID(accepted["submissionId"]), db)
        submission = db.get(CodeLabSubmission, UUID(accepted["submissionId"]))
        attempt = db.get(CodeLabSubmissionAttempt, submission.attempt_id)
    assert result["passed"] is True
    assert result["failedCases"] == []
    assert result["errorModeTags"] == []
    assert result["styleHints"] == ["ITERATIVE_NOT_EXPECTED"]
    assert result["sourceRefs"] == [
        "KB/tree_binary_tree/preorder_recursive",
        "KB/style_hints/iterative_not_expected",
    ]
    assert attempt.status == CodeSubmissionAttemptStatus.ACCEPTED
    assert attempt.input_mode == CodeSubmissionInputMode.FUNCTION_BODY
    assert attempt.rejection_code is None
    assert attempt.violations == []
    assert submission.input_mode == attempt.input_mode
    assert submission.normalizer_version == attempt.normalizer_version
    assert submission.normalized_code == judge.received_code

    with session_factory() as db:
        learning_session = db.get(LearningSession, UUID(session_body["sessionId"]))
        profiles = list(
            db.scalars(
                select(StudentProfile)
                .where(StudentProfile.learning_session_id == learning_session.id)
                .order_by(StudentProfile.version)
            ).all()
        )
        assert len(profiles) == 3  # v1 (profiling) + v2 (diagnosis) + v3 (code_lab)
        assert profiles[0].evidence_refs == [
            f"profiling_submission:{profiling_result['profilingSubmissionId']}"
        ]
        # profiles: v1 (profiling) → v2 (diagnosis) → v3 (code_lab)
        # v3 should inherit v2's evidence_refs + code_lab ref
        assert profiles[-1].evidence_refs == profiles[1].evidence_refs + [
            f"code_lab_submission:{accepted['submissionId']}"
        ]
        profiling_submission = db.scalars(
            select(ProfilingSubmission).where(
                ProfilingSubmission.learning_session_id == learning_session.id,
            )
        ).one()
        assert profiling_submission.evidence["notes"] == "保留原始建档备注"
        assert learning_session.current_profile_id == profiles[-1].id
        assert set(profiles[-1].error_mode_stats) == set(ERROR_MODE_TAGS)
        assert set(profiles[-1].style_hint_stats) == set(STYLE_HINT_TAGS)
        assert profiles[-1].style_hint_stats["ITERATIVE_NOT_EXPECTED"] == 1
        assert "ITERATIVE_NOT_EXPECTED" not in profiles[-1].error_mode_stats
        assert profiles[-1].code_ability["status"] == "measured"
        assert profiles[-1].code_ability["evidenceCount"] == 1
        assert profiles[-1].code_ability["lastEvidenceRef"] == accepted["submissionId"]


def test_submit_code_lab_failure_returns_only_preorder_allowed_error_tags(
        session_factory: sessionmaker[Session],
) -> None:
    judge = FakePreorderJudge(
        PreorderExecution(
            cases=[
                CaseExecution("standard_tree", [1, 2, 3], [1, 2, 3]),
                CaseExecution("empty_tree", [], None, "AttributeError: 'NoneType' object"),
                CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
            ]
        )
    )
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    with session_factory() as db:
        accepted = create_code_lab_submission(
            UUID(session_body["sessionId"]),
            CodeLabSubmissionRequest(
                resourceItemId=_resource_id(session_body, "code_lab"),
                rawCode="def preorder_traversal(root):\n    return [root.val]\n",
            ),
            db,
            judge,
        )
    with session_factory() as db:
        submission = get_code_lab_submission(UUID(accepted["submissionId"]), db)
    assert submission["passed"] is False
    assert submission["failedCases"] == ["empty_tree"]
    assert set(submission["errorModeTags"]) <= {
        "BASE_CASE_MISSING",
        "RECURSION_ORDER_WRONG",
        "NULL_SAFETY",
    }
    assert "OFF_BY_ONE" not in submission["errorModeTags"]
    assert "COMPLEXITY_WRONG" not in submission["errorModeTags"]
    assert submission["styleHints"] == []


def test_submit_code_lab_validation_rejection_returns_root_422_and_no_task(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    judge = FakePreorderJudge(preorder_success_execution())

    with session_factory() as db:
        with pytest.raises(CodeLabSubmissionValidationError) as exc_info:
            create_code_lab_submission(
                UUID(session_body["sessionId"]),
                CodeLabSubmissionRequest(
                    resourceItemId=_resource_id(session_body, "code_lab"),
                    rawCode="def wrong_name(root):\n    return []\n",
                ),
                db,
                judge,
            )
        attempt = db.scalars(select(CodeLabSubmissionAttempt)).one()
        submissions = list(db.scalars(select(CodeLabSubmission)).all())
        tasks = list(db.scalars(select(AsyncTask)).all())

    assert judge.received_code is None
    assert submissions == []
    assert tasks == []
    assert attempt.status == CodeSubmissionAttemptStatus.REJECTED
    assert attempt.input_mode == CodeSubmissionInputMode.FUNCTION_DEFINITION
    assert attempt.rejection_code == CodeSubmissionRejectionCode.WRONG_FUNCTION_NAME
    assert attempt.violations == [
        {
            "code": "WRONG_FUNCTION_NAME",
            "message": "函数名必须是 preorder_traversal。",
            "line": 1,
            "column": 1,
        }
    ]
    assert exc_info.value.attempt.id == attempt.id


def test_submit_code_lab_validation_rejects_disallowed_call_in_function_body(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    with session_factory() as db:
        with pytest.raises(CodeLabSubmissionValidationError):
            create_code_lab_submission(
                UUID(session_body["sessionId"]),
                CodeLabSubmissionRequest(
                    resourceItemId=_resource_id(session_body, "code_lab"),
                    rawCode="return open('x').read()\n",
                ),
                db,
                FakePreorderJudge(preorder_success_execution()),
            )
        attempt = db.scalars(select(CodeLabSubmissionAttempt)).one()

    assert attempt.input_mode == CodeSubmissionInputMode.FUNCTION_BODY
    assert attempt.rejection_code == CodeSubmissionRejectionCode.DISALLOWED_CALL
    assert attempt.violations[0]["code"] == "DISALLOWED_CALL"


def test_submit_code_lab_rejects_non_current_code_resource(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            create_code_lab_submission(
                UUID(session_body["sessionId"]),
                CodeLabSubmissionRequest(
                    resourceItemId=_resource_id(session_body, "personalized_note"),
                    rawCode="def preorder_traversal(root):\n    return []\n",
                ),
                db,
                FakePreorderJudge(preorder_success_execution()),
            )

    assert exc_info.value.status_code == 409


def preorder_success_execution() -> PreorderExecution:
    return PreorderExecution(
        cases=[
            CaseExecution("standard_tree", [1, 2, 3], [1, 2, 3]),
            CaseExecution("empty_tree", [], []),
            CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
        ]
    )


def test_complete_resource_success(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    resource_id = _resource_id(session_body, "knowledge_card")

    with session_factory() as db:
        result = complete_resource_item(session_id, UUID(resource_id), db)
    assert result == {"status": "completed"}

    with session_factory() as db:
        view = get_learning_session(session_id, db)
        for resource in view["currentLearningPack"]["resources"]:
            if resource["resourceItemId"] == resource_id:
                assert resource["completionStatus"] == "completed"
                return
    raise AssertionError("completed resource not found in session view")


def test_complete_resource_idempotent(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    resource_id = _resource_id(session_body, "personalized_note")

    with session_factory() as db:
        first = complete_resource_item(session_id, UUID(resource_id), db)
        second = complete_resource_item(session_id, UUID(resource_id), db)
    assert first == {"status": "completed"}
    assert second == {"status": "already_completed"}


def test_complete_resource_rejects_code_lab(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            complete_resource_item(session_id, UUID(code_lab_id), db)

    assert exc_info.value.status_code == 409


# ---------------------------------------------------------------------------
# Phase 2: nextAction tests
# ---------------------------------------------------------------------------


class FailingPreorderJudge:
    """Judge that raises JudgeInfrastructureError for infra failure tests."""

    def execute_preorder(self, raw_code: str) -> PreorderExecution:
        raise JudgeInfrastructureError("Piston API unreachable")


def test_next_action_fresh_session_is_submit_profiling(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    assert session_body["nextAction"] == "submit_profiling"

    with session_factory() as db:
        view = get_learning_session(UUID(session_body["sessionId"]), db)
    assert view["nextAction"] == "submit_profiling"


def test_next_action_after_failed_code_lab_is_review_analysis(
        session_factory: sessionmaker[Session],
) -> None:
    judge = FakePreorderJudge(
        PreorderExecution(
            cases=[
                CaseExecution("standard_tree", [1, 2, 3], [1, 2, 3]),
                CaseExecution("empty_tree", [], None, "AttributeError: 'NoneType' object"),
                CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
            ]
        )
    )
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    # Open the node before submitting practice
    _open_current_node(session_factory, session_id, session_body)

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
        view = get_learning_session(session_id, db)
        assert view["nextAction"] == "review_practice_feedback"


def test_next_action_after_completing_mistake_analysis(
        session_factory: sessionmaker[Session],
) -> None:
    judge = FakePreorderJudge(
        PreorderExecution(
            cases=[
                CaseExecution("standard_tree", [1, 2, 3], [1, 2, 3]),
                CaseExecution("empty_tree", [], None, "AttributeError: 'NoneType' object"),
                CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
            ]
        )
    )
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    # Open the node before submitting practice
    _open_current_node(session_factory, session_id, session_body)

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

    # Find the generated mistake_analysis resource
    with session_factory() as db:
        view = get_learning_session(session_id, db)
        analysis = next(
            r for r in view["currentLearningPack"]["resources"]
            if r["type"] == "mistake_analysis"
        )
        analysis_id = analysis["resourceItemId"]

    # Complete it
    with session_factory() as db:
        result = complete_resource_item(session_id, UUID(analysis_id), db)
    assert result == {"status": "completed"}

    with session_factory() as db:
        view = get_learning_session(session_id, db)
        assert view["nextAction"] == "continue_node_practice"


def test_next_action_after_passed_code_lab(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    # Open the node before submitting practice
    _open_current_node(session_factory, session_id, session_body)

    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            FakePreorderJudge(preorder_success_execution()),
        )

    with session_factory() as db:
        view = get_learning_session(session_id, db)
        assert view["nextAction"] == "continue_node_practice"


def test_next_action_stays_submit_code_lab_on_static_reject(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    # Open the node before submitting practice
    _open_current_node(session_factory, session_id, session_body)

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
        view = get_learning_session(session_id, db)
        assert view["nextAction"] == "continue_node_practice"


def test_next_action_stays_submit_code_lab_on_piston_failure(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    # Open the node before submitting practice
    _open_current_node(session_factory, session_id, session_body)

    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            FailingPreorderJudge(),
        )

    with session_factory() as db:
        view = get_learning_session(session_id, db)
        assert view["nextAction"] == "continue_node_practice"


# ---------------------------------------------------------------------------
# Phase 3: Node feedback tests
# ---------------------------------------------------------------------------


def _node_feedback_payload(
        session_body: dict[str, Any],
        self_assessed_mastery: str | None = None,
        node_id_override: UUID | None = None,
) -> dict[str, Any]:
    node_id = node_id_override or UUID(
        session_body["currentLearningPack"]["learningPathNodeId"]
    )
    return {
        "learningPathNodeId": str(node_id),
        "selfAssessedMastery": self_assessed_mastery or "well_understood",
    }


def test_node_feedback_requires_code_lab_verdict(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            create_node_feedback(
                session_id,
                NodeFeedbackRequest(**_node_feedback_payload(session_body)),
                db,
            )
    assert exc_info.value.status_code == 409


def test_node_feedback_rejects_static_reject_only(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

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
        with pytest.raises(HTTPException) as exc_info:
            create_node_feedback(
                session_id,
                NodeFeedbackRequest(**_node_feedback_payload(session_body)),
                db,
            )
    assert exc_info.value.status_code == 409


def test_node_feedback_rejects_infra_failure_only(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            FailingPreorderJudge(),
        )

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            create_node_feedback(
                session_id,
                NodeFeedbackRequest(**_node_feedback_payload(session_body)),
                db,
            )
    assert exc_info.value.status_code == 409


def test_node_feedback_allows_skipping_mistake_analysis_and_records_signal(
        session_factory: sessionmaker[Session],
) -> None:
    """A2: Skipping mistake_analysis is allowed; skipped signal is recorded by the backend."""
    judge = FakePreorderJudge(
        PreorderExecution(
            cases=[
                CaseExecution("standard_tree", [1, 2, 3], [1, 2, 3]),
                CaseExecution("empty_tree", [], None, "AttributeError: 'NoneType' object"),
                CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
            ]
        )
    )
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    # Open the node before submitting practice
    _open_current_node(session_factory, session_id, session_body)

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

    # Verify nextAction recommends review but does not block feedback
    with session_factory() as db:
        view = get_learning_session(session_id, db)
        assert view["nextAction"] == "review_practice_feedback"

    # Submit feedback without completing mistake_analysis — must succeed
    with session_factory() as db:
        result = create_node_feedback(
            session_id,
            NodeFeedbackRequest(**_node_feedback_payload(session_body)),
            db,
        )
    assert result["status"] == "created"
    assert result["nextAction"] == "path_completed"

    # Verify skipped signal is recorded in the persisted NodeFeedback
    with session_factory() as db:
        learning_session = db.get(LearningSession, session_id)
        node_feedback = db.scalars(
            select(NodeFeedback).where(
                NodeFeedback.learning_session_id == session_id,
            )
        ).one()
        rc = node_feedback.resource_completion
        assert rc["skippedRecommendedMistakeAnalysis"] is True
        assert rc["uncompletedMistakeAnalysisResourceId"]

    # Verify skipped signal propagates to profile path_planning_hints
    with session_factory() as db:
        profiles = list(
            db.scalars(
                select(StudentProfile)
                .where(StudentProfile.learning_session_id == session_id)
                .order_by(StudentProfile.version)
            ).all()
        )
        assert len(profiles) == 4  # v1 (profiling) + v2 (diagnosis) + v3 (code_lab) + v4 (feedback)
        feedback_profile = profiles[-1]
        assert feedback_profile.evidence_refs == profiles[-2].evidence_refs + [
            f"node_feedback:{result['nodeFeedbackId']}"
        ]
        hints = feedback_profile.path_planning_hints
        assert hints["skippedRecommendedMistakeAnalysis"] is True
        assert hints["uncompletedMistakeAnalysisResourceId"]
        # error_mode_stats must be preserved verbatim from code_lab, not re-accumulated
        assert feedback_profile.error_mode_stats == profiles[-2].error_mode_stats
        assert feedback_profile.style_hint_stats == profiles[-2].style_hint_stats

    # Verify session and pack are completed
    with session_factory() as db:
        view = get_learning_session(session_id, db)
        assert view["nextAction"] == "path_completed"
        assert view["currentLearningPack"]["status"] == "completed"


def test_node_feedback_accepts_failed_code_lab_after_completing_analysis(
        session_factory: sessionmaker[Session],
) -> None:
    judge = FakePreorderJudge(
        PreorderExecution(
            cases=[
                CaseExecution("standard_tree", [1, 2, 3], [1, 2, 3]),
                CaseExecution("empty_tree", [], None, "AttributeError: 'NoneType' object"),
                CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
            ]
        )
    )
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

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

    # Complete the generated mistake_analysis first
    with session_factory() as db:
        view = get_learning_session(session_id, db)
        analysis = next(
            r for r in view["currentLearningPack"]["resources"]
            if r["type"] == "mistake_analysis"
        )
        complete_resource_item(session_id, UUID(analysis["resourceItemId"]), db)

    with session_factory() as db:
        result = create_node_feedback(
            session_id,
            NodeFeedbackRequest(**_node_feedback_payload(session_body)),
            db,
        )
    assert result["status"] == "created"
    assert result["nextAction"] == "path_completed"

    with session_factory() as db:
        view = get_learning_session(session_id, db)
        assert view["currentLearningPack"]["status"] == "completed"
        assert view["nextAction"] == "path_completed"


def test_node_feedback_accepts_passed_code_lab(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            FakePreorderJudge(preorder_success_execution()),
        )

    with session_factory() as db:
        result = create_node_feedback(
            session_id,
            NodeFeedbackRequest(**_node_feedback_payload(session_body)),
            db,
        )
    assert result["status"] == "created"
    assert result["nextAction"] == "path_completed"


def test_node_feedback_wrong_node(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            FakePreorderJudge(preorder_success_execution()),
        )

    wrong_id = UUID("00000000-0000-0000-0000-000000000001")
    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            create_node_feedback(
                session_id,
                NodeFeedbackRequest(
                    **_node_feedback_payload(session_body, node_id_override=wrong_id)
                ),
                db,
            )
    assert exc_info.value.status_code == 409


def test_node_feedback_creates_resource_feedback(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    code_lab_id = _resource_id(session_body, "code_lab")
    note_id = _resource_id(session_body, "personalized_note")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            FakePreorderJudge(preorder_success_execution()),
        )

    with session_factory() as db:
        result = create_node_feedback(
            session_id,
            NodeFeedbackRequest(
                **_node_feedback_payload(session_body),
                resourceFeedback=[
                    {
                        "resourceItemId": note_id,
                        "usefulness": "useful",
                        "perceivedDifficulty": "just_right",
                        "qualityIssues": [],
                        "comment": "good",
                    }
                ],
            ),
            db,
        )
    assert result["status"] == "created"

    with session_factory() as db:
        feedback_records = list(
            db.scalars(
                select(ResourceFeedback).where(
                    ResourceFeedback.learning_session_id == session_id,
                )
            ).all()
        )
        assert len(feedback_records) == 1
        assert str(feedback_records[0].resource_item_id) == note_id
        assert feedback_records[0].usefulness == "useful"
        assert feedback_records[0].comment == "good"


def test_node_feedback_rejects_resource_feedback_not_in_pack(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            FakePreorderJudge(preorder_success_execution()),
        )

    foreign_id = UUID("00000000-0000-0000-0000-000000000001")
    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            create_node_feedback(
                session_id,
                NodeFeedbackRequest(
                    **_node_feedback_payload(session_body),
                    resourceFeedback=[
                        {
                            "resourceItemId": str(foreign_id),
                            "usefulness": "useful",
                            "perceivedDifficulty": "just_right",
                            "qualityIssues": [],
                            "comment": "",
                        }
                    ],
                ),
                db,
            )
    assert exc_info.value.status_code == 409


def test_node_feedback_preserves_error_stats(
        session_factory: sessionmaker[Session],
) -> None:
    judge = FakePreorderJudge(
        PreorderExecution(
            cases=[
                CaseExecution("standard_tree", [1, 2, 3], [1, 2, 3]),
                CaseExecution("empty_tree", [], None, "AttributeError: 'NoneType' object"),
                CaseExecution("right_skewed_tree", [1, 2, 3], [1, 2, 3]),
            ]
        )
    )
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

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

    # Complete the generated mistake_analysis first
    with session_factory() as db:
        view = get_learning_session(session_id, db)
        analysis = next(
            r for r in view["currentLearningPack"]["resources"]
            if r["type"] == "mistake_analysis"
        )
        complete_resource_item(session_id, UUID(analysis["resourceItemId"]), db)

    # Record error stats after code_lab profile update
    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        profiles_after_code = list(
            db.scalars(
                select(StudentProfile)
                .where(StudentProfile.learning_session_id == session_id)
                .order_by(StudentProfile.version)
            ).all()
        )
        assert len(profiles_after_code) == 3  # v1 (profiling) + v2 (diagnosis) + v3 (code_lab)
        code_lab_profile = profiles_after_code[-1]
        error_stats_after_code = dict(code_lab_profile.error_mode_stats)

    with session_factory() as db:
        create_node_feedback(
            session_id,
            NodeFeedbackRequest(**_node_feedback_payload(session_body)),
            db,
        )

    with session_factory() as db:
        profiles = list(
            db.scalars(
                select(StudentProfile)
                .where(StudentProfile.learning_session_id == session_id)
                .order_by(StudentProfile.version)
            ).all()
        )
        assert len(profiles) == 4  # v1 (profiling) + v2 (diagnosis) + v3 (code) + v4 (feedback)
        feedback_profile = profiles[-1]
        # error_mode_stats must be preserved verbatim, not re-accumulated
        assert feedback_profile.error_mode_stats == error_stats_after_code
        assert feedback_profile.style_hint_stats == code_lab_profile.style_hint_stats
        assert feedback_profile.code_ability == code_lab_profile.code_ability


def test_node_feedback_updates_path_hints(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            FakePreorderJudge(preorder_success_execution()),
        )

    with session_factory() as db:
        create_node_feedback(
            session_id,
            NodeFeedbackRequest(
                **_node_feedback_payload(session_body, "needs_more_practice"),
            ),
            db,
        )

    with session_factory() as db:
        profiles = list(
            db.scalars(
                select(StudentProfile)
                .where(StudentProfile.learning_session_id == session_id)
                .order_by(StudentProfile.version)
            ).all()
        )
        feedback_profile = profiles[-1]
        hints = feedback_profile.path_planning_hints
        assert hints["needsReplan"] is True
        assert hints["selfAssessedMastery"] == "needs_more_practice"


def test_next_action_after_node_feedback(
        session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    code_lab_id = _resource_id(session_body, "code_lab")

    with session_factory() as db:
        create_code_lab_submission(
            session_id,
            CodeLabSubmissionRequest(
                resourceItemId=code_lab_id,
                rawCode="def preorder_traversal(root):\n    return []\n",
            ),
            db,
            FakePreorderJudge(preorder_success_execution()),
        )

    with session_factory() as db:
        create_node_feedback(
            session_id,
            NodeFeedbackRequest(**_node_feedback_payload(session_body)),
            db,
        )

    with session_factory() as db:
        view = get_learning_session(session_id, db)
        assert view["nextAction"] == "path_completed"


class TestProfilingProvider:
    def test_new_session_returns_null_profiling_provider(
        self, session_factory: sessionmaker[Session],
    ) -> None:
        with session_factory() as db:
            body = create_learning_session(
                CreateLearningSessionRequest(studentId="demo_student"),
                Response(),
                db,
            )
        assert body["profilingProvider"] is None

    def test_after_profiling_returns_rule_based_by_default(
        self, session_factory: sessionmaker[Session],
    ) -> None:
        with session_factory() as db:
            session_body = create_learning_session(
                CreateLearningSessionRequest(studentId="demo_student"),
                Response(),
                db,
            )
        session_id = UUID(session_body["sessionId"])

        _do_profiling_and_diagnosis(session_factory, session_id)

        with session_factory() as db:
            view = get_learning_session(session_id, db)
        assert view["profilingProvider"] == "rule_based"
        assert view["nextAction"] == "open_learning_node"

    def test_code_lab_update_inherits_provider(
        self, session_factory: sessionmaker[Session],
    ) -> None:
        with session_factory() as db:
            session_body = create_learning_session(
                CreateLearningSessionRequest(studentId="demo_student"),
                Response(),
                db,
            )
        session_id = UUID(session_body["sessionId"])

        _do_profiling_and_diagnosis(session_factory, session_id)

        with session_factory() as db:
            session_body = get_learning_session(session_id, db)

        code_lab_id = _resource_id(session_body, "code_lab")

        with session_factory() as db:
            create_code_lab_submission(
                session_id,
                CodeLabSubmissionRequest(
                    resourceItemId=code_lab_id,
                    rawCode="def preorder_traversal(root):\n    return []\n",
                ),
                db,
                FakePreorderJudge(preorder_success_execution()),
            )

        with session_factory() as db:
            view = get_learning_session(session_id, db)
        assert view["profilingProvider"] == "rule_based"

    def test_node_feedback_update_inherits_provider(
        self, session_factory: sessionmaker[Session],
    ) -> None:
        with session_factory() as db:
            session_body = create_learning_session(
                CreateLearningSessionRequest(studentId="demo_student"),
                Response(),
                db,
            )
        session_id = UUID(session_body["sessionId"])

        _do_profiling_and_diagnosis(session_factory, session_id)

        with session_factory() as db:
            session_body = get_learning_session(session_id, db)

        code_lab_id = _resource_id(session_body, "code_lab")

        with session_factory() as db:
            create_code_lab_submission(
                session_id,
                CodeLabSubmissionRequest(
                    resourceItemId=code_lab_id,
                    rawCode="def preorder_traversal(root):\n    return []\n",
                ),
                db,
                FakePreorderJudge(preorder_success_execution()),
            )

        with session_factory() as db:
            session_body = get_learning_session(session_id, db)
            create_node_feedback(
                session_id,
                NodeFeedbackRequest(**_node_feedback_payload(session_body)),
                db,
            )

        with session_factory() as db:
            view = get_learning_session(session_id, db)
        assert view["profilingProvider"] == "rule_based"
        assert view["nextAction"] == "path_completed"

    def test_next_action_unchanged_by_provider(
        self, session_factory: sessionmaker[Session],
    ) -> None:
        with session_factory() as db:
            session_body = create_learning_session(
                CreateLearningSessionRequest(studentId="demo_student"),
                Response(),
                db,
            )
        session_id = UUID(session_body["sessionId"])
        assert session_body["nextAction"] == "submit_profiling"
        assert session_body["profilingProvider"] is None

        _do_profiling_and_diagnosis(session_factory, session_id)

        with session_factory() as db:
            view = get_learning_session(session_id, db)
        assert view["nextAction"] == "open_learning_node"
        assert view["profilingProvider"] == "rule_based"


# ---------------------------------------------------------------------------
# Lazy pack generation tests for open_path_node
# ---------------------------------------------------------------------------


def _sse_payloads(frames: list[str]) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for frame in frames:
        for line in frame.splitlines():
            if line.startswith("data: "):
                payloads.append(json.loads(line.removeprefix("data: ")))
    return payloads


def test_conversation_turn_events_complete_and_persist_history(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import node_conversations

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])
    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        pack = db.get(LearningPack, session.current_learning_pack_id)
        node_id = pack.learning_path_node_id

    monkeypatch.setattr(node_conversations, "session_factory", session_factory)
    monkeypatch.setattr(
        node_conversations,
        "_iter_conversation_answer_deltas",
        lambda db, sid, nid, message: iter(["这是一个", "围绕当前学习节点的", "流式回答。"]),
    )

    with session_factory() as db:
        turn = node_conversations.create_conversation_turn(db, session_id, node_id, "前序遍历怎么理解？")

    frames = list(node_conversations.iter_conversation_turn_events(session_id, node_id, UUID(turn["turnId"])))
    payloads = _sse_payloads(frames)

    assert [payload["eventType"] for payload in payloads][-1] == "turn.completed"
    assert any(payload["eventType"] == "message.delta" for payload in payloads)

    with session_factory() as db:
        conversation = node_conversations.get_node_conversation_view(db, session_id, node_id)

    messages = conversation["messages"]
    assert messages[-2]["role"] == "user"
    assert messages[-2]["content"] == "前序遍历怎么理解？"
    assert messages[-1]["role"] == "assistant"
    assert messages[-1]["content"] == "这是一个围绕当前学习节点的流式回答。"
    assert messages[-1]["status"] == "completed"
    assert messages[-1]["finishReason"] == "completed"


def test_conversation_turn_events_replay_completed_without_regeneration(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import node_conversations

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])
    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        pack = db.get(LearningPack, session.current_learning_pack_id)
        node_id = pack.learning_path_node_id

    generation_calls = 0

    def stream_answer(db: Session, sid: UUID, nid: UUID, message: str):
        nonlocal generation_calls
        generation_calls += 1
        return iter(["第一次", "生成"])

    monkeypatch.setattr(node_conversations, "session_factory", session_factory)
    monkeypatch.setattr(node_conversations, "_iter_conversation_answer_deltas", stream_answer)

    with session_factory() as db:
        turn = node_conversations.create_conversation_turn(db, session_id, node_id, "前序遍历怎么理解？")

    first_frames = list(node_conversations.iter_conversation_turn_events(session_id, node_id, UUID(turn["turnId"])))
    first_payloads = _sse_payloads(first_frames)
    assert first_payloads[-1]["eventType"] == "turn.completed"
    assert generation_calls == 1

    with session_factory() as db:
        before = node_conversations.get_node_conversation_view(db, session_id, node_id)["messages"]

    second_frames = list(node_conversations.iter_conversation_turn_events(session_id, node_id, UUID(turn["turnId"])))
    second_payloads = _sse_payloads(second_frames)

    with session_factory() as db:
        after = node_conversations.get_node_conversation_view(db, session_id, node_id)["messages"]

    assert generation_calls == 1
    assert before == after
    assert [payload["eventType"] for payload in second_payloads] == [
        "message.delta",
        "turn.completed",
    ]
    assert second_payloads[0]["contentDelta"] == "第一次生成"


def test_conversation_turn_stop_persists_partial_history(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import node_conversations

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])
    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        pack = db.get(LearningPack, session.current_learning_pack_id)
        node_id = pack.learning_path_node_id

    monkeypatch.setattr(node_conversations, "session_factory", session_factory)
    monkeypatch.setattr(
        node_conversations,
        "_iter_conversation_answer_deltas",
        lambda db, sid, nid, message: iter(["这段回答", "会被用户", "主动停止。"]),
    )

    with session_factory() as db:
        turn = node_conversations.create_conversation_turn(db, session_id, node_id, "递归出口怎么写？")
        stopped = node_conversations.stop_conversation_turn(db, session_id, node_id, UUID(turn["turnId"]))

    assert stopped["status"] == "stopping"

    frames = list(node_conversations.iter_conversation_turn_events(session_id, node_id, UUID(turn["turnId"])))
    payloads = _sse_payloads(frames)
    assert payloads[-1]["eventType"] == "turn.partial"
    assert payloads[-1]["answerStatus"] == "partial"
    assert payloads[-1]["finishReason"] == "user_stopped"

    with session_factory() as db:
        conversation = node_conversations.get_node_conversation_view(db, session_id, node_id)

    messages = conversation["messages"]
    assert messages[-1]["role"] == "assistant"
    assert messages[-1]["status"] == "stopped"
    assert messages[-1]["finishReason"] == "user_stopped"


def test_conversation_turn_failure_does_not_persist_history(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import node_conversations

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])
    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        pack = db.get(LearningPack, session.current_learning_pack_id)
        node_id = pack.learning_path_node_id

    def fail_generation(db: Session, sid: UUID, nid: UUID, message: str):
        raise RuntimeError("upstream failed")

    monkeypatch.setattr(node_conversations, "session_factory", session_factory)
    monkeypatch.setattr(node_conversations, "_iter_conversation_answer_deltas", fail_generation)

    with session_factory() as db:
        turn = node_conversations.create_conversation_turn(db, session_id, node_id, "这个问题会失败")

    frames = list(node_conversations.iter_conversation_turn_events(session_id, node_id, UUID(turn["turnId"])))
    payloads = _sse_payloads(frames)
    assert payloads[-1]["eventType"] == "turn.failed"
    assert payloads[-1]["finishReason"] == "upstream_error"

    with session_factory() as db:
        conversation = node_conversations.get_node_conversation_view(db, session_id, node_id)

    assert conversation["messages"] == []


# ---------------------------------------------------------------------------
# pi runtime node conversation path
# ---------------------------------------------------------------------------


class _TrackingPiStream(httpx.SyncByteStream):
    """Runtime SSE stream that records when the backend closes it."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        yield from self._chunks

    def close(self) -> None:
        self.closed = True


def _seed_pi_conversation_scene(
    session_factory: sessionmaker[Session],
) -> tuple[UUID, UUID]:
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="pi_conversation_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])
    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)
    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        assert session is not None
        pack = db.get(LearningPack, session.current_learning_pack_id)
        assert pack is not None
        return session_id, pack.learning_path_node_id


def _enable_pi_conversation_backend(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[httpx.Request], httpx.Response],
) -> list[httpx.Request]:
    from app.services import node_conversations, pi_completion_client

    captured: list[httpx.Request] = []

    def capture(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return handler(request)

    monkeypatch.setattr(node_conversations.settings, "llm_backend", "pi")
    monkeypatch.setattr(
        node_conversations.settings,
        "agent_runtime_base_url",
        "http://runtime.test:8080/",
    )
    monkeypatch.setattr(
        node_conversations.settings,
        "agent_runtime_token",
        "service-token",
    )
    monkeypatch.setattr(
        pi_completion_client,
        "_http_transport",
        httpx.MockTransport(capture),
    )
    return captured


def _pi_stream_response(*frames: bytes) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=b"".join(frames),
    )


def _pi_delta_frame(text: str) -> bytes:
    return (
        f"event: delta\ndata: {json.dumps({'text': text}, ensure_ascii=False)}\n\n".encode()
    )


_PI_DONE_FRAME = b'event: done\ndata: {"finishReason": "stop"}\n\n'
_PI_ERROR_FRAME = (
    b'event: error\ndata: {"code": "provider_error", "message": "provider request failed"}\n\n'
)


def test_pi_conversation_turn_streams_deltas_and_persists(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import node_conversations

    session_id, node_id = _seed_pi_conversation_scene(session_factory)

    def handler(request: httpx.Request) -> httpx.Response:
        return _pi_stream_response(
            _pi_delta_frame("逐段"),
            _pi_delta_frame("回答"),
            _pi_delta_frame("完成"),
            _PI_DONE_FRAME,
        )

    captured = _enable_pi_conversation_backend(monkeypatch, handler)
    monkeypatch.setattr(node_conversations, "session_factory", session_factory)

    with session_factory() as db:
        turn = node_conversations.create_conversation_turn(
            db, session_id, node_id, "前序遍历怎么理解？"
        )

    frames = list(
        node_conversations.iter_conversation_turn_events(
            session_id, node_id, UUID(turn["turnId"])
        )
    )
    payloads = _sse_payloads(frames)

    assert [payload["eventType"] for payload in payloads] == [
        "turn.created",
        "turn.stage",
        "message.delta",
        "message.delta",
        "message.delta",
        "turn.completed",
    ]
    assert [
        payload["contentDelta"]
        for payload in payloads
        if payload["eventType"] == "message.delta"
    ] == ["逐段", "回答", "完成"]
    assert payloads[-1]["finishReason"] == "completed"

    with session_factory() as db:
        conversation = node_conversations.get_node_conversation_view(
            db, session_id, node_id
        )

    messages = conversation["messages"]
    assert messages[-2]["role"] == "user"
    assert messages[-2]["content"] == "前序遍历怎么理解？"
    assert messages[-1]["role"] == "assistant"
    assert messages[-1]["content"] == "逐段回答完成"
    assert messages[-1]["status"] == "completed"
    assert messages[-1]["finishReason"] == "completed"

    request = captured[0]
    body = json.loads(request.content)
    assert request.url == "http://runtime.test:8080/v1/completions/stream"
    assert request.headers["Authorization"] == "Bearer service-token"
    assert body["messages"][0]["role"] == "system"
    assert body["messages"][0]["content"].startswith("你是 408 数据结构备考学习助手。")
    assert body["messages"][-2]["role"] == "system"
    assert body["messages"][-1] == {
        "role": "user",
        "content": "前序遍历怎么理解？",
    }
    assert body["responseFormat"] == "text"
    assert body["temperature"] == 0.7
    assert body["maxTokens"] == 2048


def test_pi_conversation_turn_stop_persists_partial_and_closes_runtime_stream(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import node_conversations

    session_id, node_id = _seed_pi_conversation_scene(session_factory)

    runtime_stream = _TrackingPiStream(
        [
            _pi_delta_frame("第一段"),
            _pi_delta_frame("不该继续"),
            _PI_DONE_FRAME,
        ]
    )
    runtime_response = httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        stream=runtime_stream,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return runtime_response

    _enable_pi_conversation_backend(monkeypatch, handler)
    monkeypatch.setattr(node_conversations, "session_factory", session_factory)

    with session_factory() as db:
        turn = node_conversations.create_conversation_turn(
            db, session_id, node_id, "递归出口怎么写？"
        )
    turn_id = UUID(turn["turnId"])

    events = node_conversations.iter_conversation_turn_events(
        session_id, node_id, turn_id
    )
    first_frames: list[str] = []
    for frame in events:
        first_frames.append(frame)
        if "event: message.delta" in frame:
            break

    # Stop arrives while the runtime stream is still open.
    with session_factory() as db:
        stopped = node_conversations.stop_conversation_turn(
            db, session_id, node_id, turn_id
        )
    assert stopped["status"] == "stopping"
    assert runtime_stream.closed is False

    payloads = _sse_payloads(first_frames + list(events))

    assert [payload["eventType"] for payload in payloads] == [
        "turn.created",
        "turn.stage",
        "message.delta",
        "turn.partial",
    ]
    assert payloads[-1]["turnStatus"] == "partial"
    assert payloads[-1]["answerStatus"] == "partial"
    assert payloads[-1]["finishReason"] == "user_stopped"

    assert runtime_stream.closed is True
    assert runtime_response.is_closed is True

    with session_factory() as db:
        conversation = node_conversations.get_node_conversation_view(
            db, session_id, node_id
        )

    messages = conversation["messages"]
    assert messages[-1]["role"] == "assistant"
    assert messages[-1]["content"] == "第一段"
    assert messages[-1]["status"] == "stopped"
    assert messages[-1]["finishReason"] == "user_stopped"


def test_pi_suggested_prompts_parse_fenced_json(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import node_conversations

    session_id, node_id = _seed_pi_conversation_scene(session_factory)

    def handler(request: httpx.Request) -> httpx.Response:
        text = "```json\n" + json.dumps(
            {"prompts": ["栈和递归如何对应", "为什么要用非递归栈"]},
            ensure_ascii=False,
        ) + "\n```"
        return httpx.Response(200, json={"text": text, "finishReason": "stop"})

    captured = _enable_pi_conversation_backend(monkeypatch, handler)

    with session_factory() as db:
        prompts = node_conversations.generate_suggested_prompts(
            db, session_id, node_id, count=2
        )

    assert prompts == ["栈和递归如何对应？", "为什么要用非递归栈？"]

    request = captured[0]
    body = json.loads(request.content)
    assert request.url == "http://runtime.test:8080/v1/completions"
    assert request.headers["Authorization"] == "Bearer service-token"
    assert body["responseFormat"] == "json"
    assert body["messages"][0]["role"] == "system"
    assert body["messages"][1]["role"] == "user"


@pytest.mark.parametrize("failure", ["http_error", "invalid_json"])
def test_pi_suggested_prompts_failure_falls_back(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    from app.services import node_conversations

    session_id, node_id = _seed_pi_conversation_scene(session_factory)

    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "http_error":
            return httpx.Response(502)
        return httpx.Response(200, json={"text": "不是 JSON", "finishReason": "stop"})

    _enable_pi_conversation_backend(monkeypatch, handler)

    with session_factory() as db:
        assert (
            node_conversations.generate_suggested_prompts(
                db, session_id, node_id, count=2
            )
            == []
        )


@pytest.mark.parametrize("failure", ["http_400", "http_502", "sse_error", "network"])
def test_pi_conversation_turn_failure_emits_turn_failed(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    from app.services import node_conversations

    session_id, node_id = _seed_pi_conversation_scene(session_factory)

    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "http_400":
            return httpx.Response(400)
        if failure == "http_502":
            return httpx.Response(502)
        if failure == "sse_error":
            return _pi_stream_response(
                _pi_delta_frame("前半段"),
                _PI_ERROR_FRAME,
            )
        raise httpx.ConnectError("connection refused")

    _enable_pi_conversation_backend(monkeypatch, handler)
    monkeypatch.setattr(node_conversations, "session_factory", session_factory)

    with session_factory() as db:
        turn = node_conversations.create_conversation_turn(
            db, session_id, node_id, "这个问题会失败"
        )
    turn_id = UUID(turn["turnId"])

    frames = list(
        node_conversations.iter_conversation_turn_events(session_id, node_id, turn_id)
    )
    payloads = _sse_payloads(frames)

    assert payloads[-1]["eventType"] == "turn.failed"
    assert payloads[-1]["turnStatus"] == "failed"
    assert payloads[-1]["answerStatus"] == "failed"
    assert payloads[-1]["finishReason"] == "upstream_error"
    assert payloads[-1]["message"] == "回答生成失败，请稍后重试。"

    with session_factory() as db:
        conversation = node_conversations.get_node_conversation_view(
            db, session_id, node_id
        )
        turn_row = node_conversations.get_conversation_turn(
            db, session_id, node_id, turn_id
        )

    assert conversation["messages"] == []
    assert turn_row.status == "failed"
    assert turn_row.finish_reason == "upstream_error"


def test_workspace_conversation_panel_is_scoped_to_current_learning_node(
    session_factory: sessionmaker[Session],
) -> None:
    from app.services import node_conversations

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])
    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        assert session is not None
        first_pack = db.get(LearningPack, session.current_learning_pack_id)
        assert first_pack is not None
        path = db.get(LearningPath, session.current_learning_path_id)
        assert path is not None

        second_node = LearningPathNode(
            learning_path_id=path.id,
            position=99,
            node_type="remedial",
            module="tree",
            title="中序/后序遍历",
            status=LearningPathNodeStatus.AVAILABLE.value,
            completion_mode=LearningPathNodeCompletionMode.MAINLINE.value,
            knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
            course_fact_node_id="KB/linear_list/sequential_list_ops",
            rationale="test second node conversation scope",
        )
        db.add(second_node)
        db.commit()
        first_node_id = first_pack.learning_path_node_id
        second_node_id = second_node.id

    with session_factory() as db:
        open_path_node(db, session_id, second_node_id, StaticResourceGenerationService())

    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        assert session is not None

        first_conversation = NodeConversation(
            learning_session_id=session_id,
            learning_path_node_id=first_node_id,
            status="active",
        )
        second_conversation = NodeConversation(
            learning_session_id=session_id,
            learning_path_node_id=second_node_id,
            status="active",
        )
        db.add_all([first_conversation, second_conversation])
        db.flush()
        db.add_all([
            NodeConversationMessage(
                conversation_id=first_conversation.id,
                learning_session_id=session_id,
                learning_path_node_id=first_node_id,
                role=NodeConversationMessageRole.USER,
                content="前序遍历的问题",
                status=NodeConversationMessageStatus.COMPLETED,
                source_refs=[],
                message_metadata={},
            ),
            NodeConversationMessage(
                conversation_id=second_conversation.id,
                learning_session_id=session_id,
                learning_path_node_id=second_node_id,
                role=NodeConversationMessageRole.USER,
                content="中序/后序遍历的问题",
                status=NodeConversationMessageStatus.COMPLETED,
                source_refs=[],
                message_metadata={},
            ),
        ])
        db.commit()

    with session_factory() as db:
        first_conversation_view = node_conversations.get_node_conversation_view(db, session_id, first_node_id)
        second_conversation_view = node_conversations.get_node_conversation_view(db, session_id, second_node_id)

    assert [m["content"] for m in first_conversation_view["messages"]] == ["前序遍历的问题"]
    assert [m["content"] for m in second_conversation_view["messages"]] == ["中序/后序遍历的问题"]
    assert (
        first_conversation_view["conversationId"]
        != second_conversation_view["conversationId"]
    )


def test_node_conversation_turn_stays_bound_after_current_pack_switch(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import node_conversations

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])
    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        assert session is not None
        first_pack = db.get(LearningPack, session.current_learning_pack_id)
        assert first_pack is not None
        path = db.get(LearningPath, session.current_learning_path_id)
        assert path is not None
        second_node = LearningPathNode(
            learning_path_id=path.id,
            position=100,
            node_type="remedial",
            module="tree",
            title="中序/后序遍历",
            status=LearningPathNodeStatus.AVAILABLE.value,
            completion_mode=LearningPathNodeCompletionMode.MAINLINE.value,
            knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
            course_fact_node_id="KB/linear_list/sequential_list_ops",
            rationale="test current pack switch",
        )
        db.add(second_node)
        db.commit()
        first_node_id = first_pack.learning_path_node_id
        second_node_id = second_node.id

    with session_factory() as db:
        open_path_node(db, session_id, second_node_id, StaticResourceGenerationService())

    monkeypatch.setattr(node_conversations, "session_factory", session_factory)
    monkeypatch.setattr(
        node_conversations,
        "_iter_conversation_answer_deltas",
        lambda db, sid, nid, message: iter([f"answer for {nid}"]),
    )

    with session_factory() as db:
        turn = node_conversations.create_conversation_turn(db, session_id, first_node_id, "节点 A 的问题")
        session = db.get(LearningSession, session_id)
        second_pack = db.scalar(
            select(LearningPack).where(
                LearningPack.learning_session_id == session_id,
                LearningPack.learning_path_node_id == second_node_id,
            )
        )
        assert session is not None and second_pack is not None
        session.current_learning_pack_id = second_pack.id
        db.commit()

    frames = list(node_conversations.iter_conversation_turn_events(session_id, first_node_id, UUID(turn["turnId"])))
    assert _sse_payloads(frames)[-1]["eventType"] == "turn.completed"

    with session_factory() as db:
        first_messages = node_conversations.get_node_conversation_view(db, session_id, first_node_id)["messages"]
        second_messages = node_conversations.get_node_conversation_view(db, session_id, second_node_id)["messages"]

    assert [m["content"] for m in first_messages] == [
        "节点 A 的问题",
        f"answer for {first_node_id}",
    ]
    assert second_messages == []


def test_open_node_creates_pack_when_none_exists(
        session_factory: sessionmaker[Session],
) -> None:
    """Opening an available node without a pack should create one."""
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    # Full flow → creates path with first node (has pack) + second node (locked)
    _do_profiling_and_diagnosis(session_factory, session_id)

    # Manually add a second available node without a pack
    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        path = db.get(LearningPath, session.current_learning_path_id)

        second_node = LearningPathNode(
            learning_path_id=path.id,
            position=99,
            node_type="remedial",
            module="linear_list",
            title="顺序表基础操作",
            status=LearningPathNodeStatus.AVAILABLE.value,
            completion_mode=LearningPathNodeCompletionMode.MAINLINE.value,
            knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
            course_fact_node_id="KB/linear_list/sequential_list_ops",
            rationale="test second node (no pack)",
        )
        db.add(second_node)
        db.commit()
        second_node_id = second_node.id

    # Open the second node — lazy pack generation should fire
    with session_factory() as db:
        result = open_path_node(db, session_id, second_node_id, StaticResourceGenerationService())

    # Verify
    with session_factory() as db:
        node = db.get(LearningPathNode, second_node_id)
        assert node is not None
        assert node.status == "in_progress"

        session = db.get(LearningSession, session_id)
        pack = db.get(LearningPack, session.current_learning_pack_id)
        assert pack is not None
        assert pack.learning_path_node_id == second_node_id
        assert pack.status == LearningPackStatus.READY

        # The only pack with this node ID
        packs = (
            db.query(LearningPack)
            .filter(
                LearningPack.learning_session_id == session_id,
                LearningPack.learning_path_node_id == second_node_id,
            )
            .all()
        )
        assert len(packs) == 1

    # The node track should be mainline (no review_backfill)
    assert result["node"]["track"] == "mainline"


def test_open_node_idempotent_when_pack_exists(
        session_factory: sessionmaker[Session],
) -> None:
    """Opening a node that already has a pack should not recreate it."""
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    # Full flow → first node gets a pack from create_learning_path_and_pack
    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session_body = get_learning_session(session_id, db)

    # Count packs before opening
    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        all_before = db.query(LearningPack).filter(
            LearningPack.learning_session_id == session_id,
        ).all()
        pack_count_before = len(all_before)

    # Open the first node — it already has a pack
    result = _open_current_node(session_factory, session_id, session_body)

    # Verify no new pack was created
    with session_factory() as db:
        all_after = db.query(LearningPack).filter(
            LearningPack.learning_session_id == session_id,
        ).all()
        assert len(all_after) == pack_count_before

    # Node should be in_progress now
    assert result["node"]["status"] == "in_progress"
    assert result["node"]["track"] == "mainline"


def test_open_node_fails_when_no_profile(
        session_factory: sessionmaker[Session],
) -> None:
    """If session has no current profile, pack generation should raise RuntimeError."""
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    # Go through profiling + diagnosis to create a path and nodes
    _do_profiling_and_diagnosis(session_factory, session_id)

    # Manually create a second available node without a pack
    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        path = db.get(LearningPath, session.current_learning_path_id)

        second_node = LearningPathNode(
            learning_path_id=path.id,
            position=99,
            node_type="remedial",
            module="linear_list",
            title="顺序表基础操作",
            status=LearningPathNodeStatus.AVAILABLE.value,
            completion_mode=LearningPathNodeCompletionMode.MAINLINE.value,
            knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
            course_fact_node_id="KB/linear_list/sequential_list_ops",
            rationale="test second node (no pack)",
        )
        db.add(second_node)
        db.commit()
        second_node_id = second_node.id

        # Clear the profile to trigger the error
        session.current_profile_id = None
        db.commit()

    # Opening should fail with RuntimeError about missing profile
    with pytest.raises(RuntimeError, match="Cannot generate learning pack"):
        with session_factory() as db:
            open_path_node(db, session_id, second_node_id, StaticResourceGenerationService())


def test_open_node_rollback_on_pack_generation_failure(
        session_factory: sessionmaker[Session],
) -> None:
    """When lazy pack generation fails, no partial pack or state change survives."""
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="demo_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])

    # Full flow → creates path with first node (has a pack)
    _do_profiling_and_diagnosis(session_factory, session_id)

    # Snapshot the current learning pack and create a second node
    # that will trigger a RuntimeError (no course_fact_node_id → anchor lookup fail)
    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        path = db.get(LearningPath, session.current_learning_path_id)
        original_pack_id = session.current_learning_pack_id

        second_node = LearningPathNode(
            learning_path_id=path.id,
            position=99,
            node_type="remedial",
            module="linear_list",
            title="顺序表基础操作",
            status=LearningPathNodeStatus.AVAILABLE.value,
            completion_mode=LearningPathNodeCompletionMode.MAINLINE.value,
            knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
            course_fact_node_id=None,  # Will cause RuntimeError in create_learning_pack_for_node
            rationale="test second node (no anchor)",
        )
        db.add(second_node)
        db.commit()
        second_node_id = second_node.id

    # Act — pack generation should raise RuntimeError
    with pytest.raises(RuntimeError, match="LEARNING_PACK_GENERATION_FAILED"):
        with session_factory() as db:
            open_path_node(db, session_id, second_node_id, StaticResourceGenerationService())

    # Assert — no partial state survived
    with session_factory() as db:
        # Node status must still be available (not in_progress)
        node = db.get(LearningPathNode, second_node_id)
        assert node is not None
        assert node.status == LearningPathNodeStatus.AVAILABLE.value

        # No LearningPack was created for this node
        packs = (
            db.query(LearningPack)
            .filter(
                LearningPack.learning_session_id == session_id,
                LearningPack.learning_path_node_id == second_node_id,
            )
            .all()
        )
        assert len(packs) == 0

        # Session current_learning_pack_id is unchanged
        session = db.get(LearningSession, session_id)
        assert session.current_learning_pack_id == original_pack_id


def _resource_id(session_body: dict[str, Any], resource_type: str) -> str:
    for resource in session_body["currentLearningPack"]["resources"]:
        if resource["type"] == resource_type:
            return resource["resourceItemId"]
    raise AssertionError(f"resource type not found: {resource_type}")


def test_knowledge_structure_node_explain_message_has_no_side_effects(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A plain student message (as sent by knowledge structure node explain action)
    must be processed normally by the conversation flow and must NOT create any
    ResourceStudioVersion, modify StudentProfile, or alter the LearningPath."""
    from app.services import node_conversations

    # ── 1. Set up a standard learning session ──────────────────────────────
    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="ks_no_side_effect"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])
    _do_profiling_and_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        assert session is not None
        pack = db.get(LearningPack, session.current_learning_pack_id)
        assert pack is not None
        node_id = pack.learning_path_node_id

    # ── 2. Snapshot counts of entities that should NOT change ──────────────
    with session_factory() as db:
        studio_count_before = db.query(ResourceStudioVersion).count()
        profile_count_before = db.query(StudentProfile).count()
        path_node_count_before = db.query(LearningPathNode).count()

    # ── 3. Send a message like the knowledge structure node explain action ─
    ks_question = (
        "请结合当前学习节点，解释「线性表」的核心概念、常见误区，"
        "以及它和本学习包的关系。"
    )
    monkeypatch.setattr(node_conversations, "session_factory", session_factory)
    monkeypatch.setattr(
        node_conversations,
        "_iter_conversation_answer_deltas",
        lambda db, sid, nid, message: iter(["这是一个关于线性表的讲解。"]),
    )

    with session_factory() as db:
        turn = node_conversations.create_conversation_turn(
            db, session_id, node_id, ks_question
        )

    turn_id = UUID(turn["turnId"])
    frames = list(
        node_conversations.iter_conversation_turn_events(session_id, node_id, turn_id)
    )
    payloads = json.loads(
        "[" + ",".join(line.removeprefix("data:") for line in "".join(frames).splitlines() if line.startswith("data:")) + "]"
    )
    assert payloads[-1]["eventType"] == "turn.completed"

    # ── 4. The user message must be persisted in the conversation history ──
    with session_factory() as db:
        conversation = node_conversations.get_node_conversation_view(
            db, session_id, node_id
        )
    messages = conversation["messages"]
    assert any(
        m["role"] == "user" and m["content"] == ks_question for m in messages
    ), "Knowledge structure explain message must appear in conversation history"
    assert any(
        m["role"] == "assistant" and m["content"] == "这是一个关于线性表的讲解。"
        for m in messages
    ), "Assistant response must be present"

    # ── 5. Verify NO side effects on other domain entities ─────────────────
    with session_factory() as db:
        studio_count_after = db.query(ResourceStudioVersion).count()
        profile_count_after = db.query(StudentProfile).count()
        path_node_count_after = db.query(LearningPathNode).count()

    assert studio_count_after == studio_count_before, (
        "Knowledge structure explain message must NOT create ResourceStudioVersion"
    )
    assert profile_count_after == profile_count_before, (
        "Knowledge structure explain message must NOT modify StudentProfile"
    )
    assert path_node_count_after == path_node_count_before, (
        "Knowledge structure explain message must NOT alter LearningPathNode"
    )
def test_node_conversation_suggested_prompts_are_llm_generated(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import node_conversations

    with session_factory() as db:
        session_body = create_learning_session(
            CreateLearningSessionRequest(studentId="suggested_prompt_student"),
            Response(),
            db,
        )
    session_id = UUID(session_body["sessionId"])
    _do_profiling(session_factory, session_id)
    _do_diagnosis(session_factory, session_id)

    with session_factory() as db:
        session = db.get(LearningSession, session_id)
        assert session is not None
        pack = db.get(LearningPack, session.current_learning_pack_id)
        assert pack is not None
        node_id = pack.learning_path_node_id

        class FakeOpenAI:
            def __init__(self, **kwargs: object) -> None:
                self.chat = self
                self.completions = self

            def create(self, **kwargs: object) -> object:
                class Message:
                    content = json.dumps({
                        "prompts": [
                            "我在学习顺序表头插表的实现时，发现代码里使用了一个栈来模拟队列，现在我想确认一下，在使用双端队列实现顺序表时，如何高效地计算队头元素距离队尾元素有多少个中间元素？",
                            "非递归栈写法和递归调用栈如何对应？",
                        ]
                    }, ensure_ascii=False)

                class Choice:
                    message = Message()

                class ResponseObject:
                    choices = [Choice()]

                return ResponseObject()

        monkeypatch.setattr(node_conversations.settings, "llm_api_key", "test-key")
        monkeypatch.setattr(node_conversations, "OpenAI", FakeOpenAI)

        prompts = node_conversations.generate_suggested_prompts(
            db,
            session_id,
            node_id,
            count=2,
        )

    assert len(prompts) == 2
    assert prompts[0].endswith("？")
    assert len(prompts[0]) <= 36
    assert "多少个中间元素" not in prompts[0]
    assert prompts[1] == "非递归栈写法和递归调用栈如何对应？"
