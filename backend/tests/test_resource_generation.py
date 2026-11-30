"""Unit tests for resource generation service boundary."""

from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.learning_sessions import (
    CreateLearningSessionRequest,
    MainPathModule,
    ProfilingGoal,
    ProfilingSelfAssessment,
    ProfilingSubmissionRequest,
    StuckPointType,
    create_learning_session,
    create_profiling_submission,
    get_learning_session,
)
from app.db.base import Base
from app.models.runtime import ResourceType
from app.models.resource_studio import (
    ResourceStudioGenerationSource,
    ResourceStudioItemType,
    ResourceStudioVersion,
)
from app.models.runtime import LearningPath, LearningPathNode, LearningSession
from app.services.profile_analysis import RuleBasedProfileAnalysisService
from app.services.resource_generation import (
    GeneratedResourceSpec,
    LLMResourceGenerationService,
    ResourceGenerationResult,
    ResourceGenerationService,
    StaticResourceGenerationService,
    _validate_generation_output,
)
from app.services.resource_studio import (
    ResourceStudioGenerationError,
    create_concept_explanation_version,
    delete_resource_studio_version,
    get_resource_studio_item,
    get_resource_studio_version,
    get_resource_studio_view,
    list_resource_studio_versions,
    rename_resource_studio_version,
    submit_resource_studio_version_feedback,
)
from app.api.routes.resource_studio import delete_version, get_version, list_versions, rename_version
from app.api.schemas_resource_studio import ResourceStudioVersionUpdate


# ---------------------------------------------------------------------------
# Fake LLM client
# ---------------------------------------------------------------------------


class FakeLLMClient:
    """Returns a pre-configured JSON dict for complete_json()."""

    def __init__(self, output: dict[str, object]) -> None:
        self._output = output
        self.calls: list[dict[str, object]] = []

    def complete_json(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
    ) -> dict[str, object]:
        self.calls.append({"prompt": prompt, "system_prompt": system_prompt})
        return self._output


class FailingLLMClient:
    """Raises an exception on every complete_json() call."""

    def complete_json(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
    ) -> dict[str, object]:
        raise RuntimeError("LLM unavailable")


# ---------------------------------------------------------------------------
# Fake ResourceGenerationService for integration tests
# ---------------------------------------------------------------------------


class FakeResourceGenerationService:
    """Returns custom-generated resources for integration testing."""

    provider_name = "fake"

    def __init__(self, resources: list[GeneratedResourceSpec]) -> None:
        self._resources = resources

    def generate_initial_pack(
        self,
        *,
        profile_summary: str = "",
        weak_modules: list[str] | None = None,
        stuck_point_types: list[str] | None = None,
        learning_node_title: str = "二叉树前序遍历",
        module: str = "tree_binary_tree",
        knowledge_node_refs: list[str] | None = None,
        source_refs: list[str] | None = None,
    ) -> ResourceGenerationResult:
        return ResourceGenerationResult(
            resources=list(self._resources),
            generation_source="llm",
            fallback_reason=None,
        )


# ---------------------------------------------------------------------------
# SQLite JSONB compile helper
# ---------------------------------------------------------------------------


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler: Any, **kw: Any) -> str:
    return "JSON"


# ---------------------------------------------------------------------------
# Valid LLM output fixture
# ---------------------------------------------------------------------------


def _valid_llm_output() -> dict[str, object]:
    return {
        "personalized_note": {
            "title": "递归前序遍历核心思路",
            "summary": "用栈帧理解递归，聚焦根-左-右访问顺序。",
            "content": {
                "body": "前序遍历的核心在于……",
                "focusPoints": ["递归基例", "访问顺序"],
            },
        },
        "knowledge_card": {
            "title": "前序遍历知识卡",
            "summary": "核心概念与常见误区。",
            "content": {
                "concepts": ["递归基例", "根-左-右"],
                "commonPitfalls": ["左右顺序颠倒"],
            },
        },
        "practice_quiz": {
            "title": "前序遍历小测",
            "summary": "2道由易到难的题目。",
            "content": {
                "questions": [
                    {
                        "prompt": "二叉树 [1,2,3] 的前序遍历是？",
                        "answer": "[1,2,3]",
                        "explanation": "根-左-右。",
                    },
                    {
                        "prompt": "二叉树 [1,null,2,3] 的前序遍历是？",
                        "answer": "[1,2,3]",
                        "explanation": "根-右-左子。",
                    },
                ],
            },
        },
    }


# ---------------------------------------------------------------------------
# StaticResourceGenerationService
# ---------------------------------------------------------------------------


class TestStaticResourceGenerationService:
    def test_returns_static_source(self) -> None:
        service = StaticResourceGenerationService()
        result = service.generate_initial_pack(
            learning_node_title="二叉树前序遍历",
            module="tree_binary_tree",
        )
        assert result.generation_source == "static"
        assert result.fallback_reason is None

    def test_returns_three_resources(self) -> None:
        service = StaticResourceGenerationService()
        result = service.generate_initial_pack(
            learning_node_title="二叉树前序遍历",
            module="tree_binary_tree",
        )
        types = [r.type for r in result.resources]
        assert types == [
            ResourceType.PERSONALIZED_NOTE,
            ResourceType.KNOWLEDGE_CARD,
            ResourceType.PRACTICE_QUIZ,
        ]

    def test_resources_have_required_fields(self) -> None:
        service = StaticResourceGenerationService()
        result = service.generate_initial_pack(
            source_refs=["KB/tree_binary_tree/preorder_recursive"],
        )
        for spec in result.resources:
            assert isinstance(spec, GeneratedResourceSpec)
            assert isinstance(spec.title, str) and len(spec.title) > 0
            assert isinstance(spec.summary, str) and len(spec.summary) > 0
            assert isinstance(spec.content, dict) and len(spec.content) > 0
            assert isinstance(spec.source_refs, list) and len(spec.source_refs) > 0

    def test_provider_name(self) -> None:
        assert StaticResourceGenerationService().provider_name == "static"

    def test_no_code_lab_in_static_resources(self) -> None:
        service = StaticResourceGenerationService()
        result = service.generate_initial_pack(
            learning_node_title="二叉树前序遍历",
            module="tree_binary_tree",
        )
        for spec in result.resources:
            assert spec.type != ResourceType.CODE_LAB

    def test_static_resources_use_current_node_context(self) -> None:
        service = StaticResourceGenerationService()
        result = service.generate_initial_pack(
            learning_node_title="顺序表基础操作",
            module="linear_list",
            knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
            source_refs=["KB/linear_list/sequential_list_ops"],
        )
        assert result.resources[0].title == "顺序表基础操作学习提示"
        assert all(
            spec.source_refs == ["KB/linear_list/sequential_list_ops"]
            for spec in result.resources
        )


# ---------------------------------------------------------------------------
# LLMResourceGenerationService
# ---------------------------------------------------------------------------


class TestLLMResourceGenerationService:
    def test_success_returns_llm_source(self) -> None:
        client = FakeLLMClient(_valid_llm_output())
        service = LLMResourceGenerationService(llm_client=client)
        result = service.generate_initial_pack(
            profile_summary="学生薄弱于递归",
            weak_modules=["tree_binary_tree"],
            stuck_point_types=["code_implementation"],
        )
        assert result.generation_source == "llm"
        assert result.fallback_reason is None

    def test_success_returns_three_resources(self) -> None:
        client = FakeLLMClient(_valid_llm_output())
        service = LLMResourceGenerationService(llm_client=client)
        result = service.generate_initial_pack(
            learning_node_title="二叉树前序遍历",
            module="tree_binary_tree",
        )
        types = [r.type for r in result.resources]
        assert types == [
            ResourceType.PERSONALIZED_NOTE,
            ResourceType.KNOWLEDGE_CARD,
            ResourceType.PRACTICE_QUIZ,
        ]

    def test_llm_client_failure_maps_to_generation_failed(self) -> None:
        client = FailingLLMClient()
        service = LLMResourceGenerationService(llm_client=client)
        result = service.generate_initial_pack(
            profile_summary="test",
            weak_modules=["tree_binary_tree"],
            stuck_point_types=["code_implementation"],
        )
        assert result.generation_source == "static"
        assert result.fallback_reason == "llm_generation_failed"
        assert len(result.resources) == 3

    def test_invalid_output_missing_key_maps_to_output_invalid(self) -> None:
        output = _valid_llm_output()
        del output["knowledge_card"]
        client = FakeLLMClient(output)
        service = LLMResourceGenerationService(llm_client=client)
        result = service.generate_initial_pack(
            learning_node_title="二叉树前序遍历",
            module="tree_binary_tree",
        )
        assert result.generation_source == "static"
        assert result.fallback_reason == "llm_output_invalid"

    def test_invalid_output_extra_key_maps_to_output_invalid(self) -> None:
        output = _valid_llm_output()
        output["code_lab"] = {"title": "x", "summary": "x", "content": {}}
        client = FakeLLMClient(output)
        service = LLMResourceGenerationService(llm_client=client)
        result = service.generate_initial_pack(
            learning_node_title="二叉树前序遍历",
            module="tree_binary_tree",
        )
        assert result.generation_source == "static"
        assert result.fallback_reason == "llm_output_invalid"

    def test_invalid_output_empty_title_maps_to_output_invalid(self) -> None:
        output = _valid_llm_output()
        output["personalized_note"]["title"] = "   "
        client = FakeLLMClient(output)
        service = LLMResourceGenerationService(llm_client=client)
        result = service.generate_initial_pack(
            learning_node_title="二叉树前序遍历",
            module="tree_binary_tree",
        )
        assert result.generation_source == "static"
        assert result.fallback_reason == "llm_output_invalid"

    def test_invalid_nested_content_maps_to_output_invalid(self) -> None:
        output = _valid_llm_output()
        output["knowledge_card"]["content"]["concepts"] = []
        client = FakeLLMClient(output)
        service = LLMResourceGenerationService(llm_client=client)
        result = service.generate_initial_pack(
            learning_node_title="二叉树前序遍历",
            module="tree_binary_tree",
        )
        assert result.generation_source == "static"
        assert result.fallback_reason == "llm_output_invalid"

    def test_provider_name(self) -> None:
        client = FakeLLMClient(_valid_llm_output())
        assert LLMResourceGenerationService(llm_client=client).provider_name == "llm"


# ---------------------------------------------------------------------------
# Validation function
# ---------------------------------------------------------------------------


class TestValidateGenerationOutput:
    def test_valid_output_passes(self) -> None:
        specs = _validate_generation_output(_valid_llm_output())
        assert len(specs) == 3
        types = [s.type for s in specs]
        assert types == [
            ResourceType.PERSONALIZED_NOTE,
            ResourceType.KNOWLEDGE_CARD,
            ResourceType.PRACTICE_QUIZ,
        ]

    def test_missing_key_raises(self) -> None:
        output = _valid_llm_output()
        del output["practice_quiz"]
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "practice_quiz" in str(e)

    def test_extra_key_raises(self) -> None:
        output = _valid_llm_output()
        output["code_lab"] = {"title": "x", "summary": "x", "content": {}}
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "code_lab" in str(e)

    def test_empty_title_raises(self) -> None:
        output = _valid_llm_output()
        output["personalized_note"]["title"] = ""
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "title" in str(e)

    def test_missing_content_raises(self) -> None:
        output = _valid_llm_output()
        del output["knowledge_card"]["content"]
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass

    # ── Nested content schema ──

    def test_note_missing_body_raises(self) -> None:
        output = _valid_llm_output()
        del output["personalized_note"]["content"]["body"]
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "body" in str(e)

    def test_note_empty_focus_points_raises(self) -> None:
        output = _valid_llm_output()
        output["personalized_note"]["content"]["focusPoints"] = []
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "focusPoints" in str(e)

    def test_card_empty_concepts_raises(self) -> None:
        output = _valid_llm_output()
        output["knowledge_card"]["content"]["concepts"] = []
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "concepts" in str(e)

    def test_card_empty_pitfalls_raises(self) -> None:
        output = _valid_llm_output()
        output["knowledge_card"]["content"]["commonPitfalls"] = []
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "commonPitfalls" in str(e)

    def test_quiz_empty_questions_raises(self) -> None:
        output = _valid_llm_output()
        output["practice_quiz"]["content"]["questions"] = []
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "questions" in str(e)

    def test_quiz_question_missing_prompt_raises(self) -> None:
        output = _valid_llm_output()
        output["practice_quiz"]["content"]["questions"][0]["prompt"] = ""
        try:
            _validate_generation_output(output)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "prompt" in str(e)


# ---------------------------------------------------------------------------
# Integration: profiling → projection → content visibility
# ---------------------------------------------------------------------------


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


def _rich_note() -> GeneratedResourceSpec:
    return GeneratedResourceSpec(
        type=ResourceType.PERSONALIZED_NOTE,
        title="个性化笔记",
        summary="这是一份个性化笔记摘要。",
        content={
            "body": "前序遍历的核心是根-左-右的访问顺序。",
            "focusPoints": ["递归基例", "空指针检查"],
        },
        source_refs=["KB/tree_binary_tree/preorder_recursive"],
    )


def _rich_card() -> GeneratedResourceSpec:
    return GeneratedResourceSpec(
        type=ResourceType.KNOWLEDGE_CARD,
        title="知识卡片",
        summary="知识卡片摘要。",
        content={
            "concepts": ["递归基例", "根-左-右", "空树处理"],
            "commonPitfalls": ["遗漏空指针", "左右顺序颠倒"],
        },
        source_refs=["KB/tree_binary_tree/preorder_recursive"],
    )


def _rich_quiz() -> GeneratedResourceSpec:
    return GeneratedResourceSpec(
        type=ResourceType.PRACTICE_QUIZ,
        title="练习小测",
        summary="练习小测摘要。",
        content={
            "questions": [
                {
                    "prompt": "前序遍历 [1,2,3] 的结果是？",
                    "answer": "[1,2,3]",
                    "explanation": "根-左-右。",
                },
                {
                    "prompt": "前序遍历 [1,null,2] 的结果是？",
                    "answer": "[1,2]",
                    "explanation": "左子树为空。",
                },
            ],
        },
        source_refs=["KB/tree_binary_tree/preorder_recursive"],
    )


class TestProfilingProjectionContentVisibility:
    def test_projection_includes_body_and_focus_points(self, session_factory: sessionmaker[Session]) -> None:
        fake_gen = FakeResourceGenerationService([_rich_note(), _rich_card(), _rich_quiz()])

        with session_factory() as db:
            session_body = create_learning_session(
                CreateLearningSessionRequest(studentId="demo_student"),
                Response(),
                db,
            )
        session_id = UUID(session_body["sessionId"])

        with session_factory() as db:
            create_profiling_submission(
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

        # Complete diagnosis with fake_gen to test LLM resource generation via diagnosis flow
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
            create_diagnosis_submission(
                session_id,
                DiagnosisSubmissionRequest(answers=answers),
                db,
                get_diagnosis_service(),
                get_path_planning_service(),
                fake_gen,
            )

        with session_factory() as db:
            view = get_learning_session(session_id, db)

        pack = view["currentLearningPack"]
        assert pack["generationSource"] == "llm"
        assert pack["fallbackReason"] is None

        resources = pack["resources"]
        assert len(resources) == 4  # 3 non-code_lab + 1 code_lab

        note = resources[0]
        assert note["type"] == "personalized_note"
        assert note["summary"] == "这是一份个性化笔记摘要。"
        assert note["body"] == "前序遍历的核心是根-左-右的访问顺序。"
        assert note["focusPoints"] == ["递归基例", "空指针检查"]
        assert "generationSource" not in note

        card = resources[1]
        assert card["type"] == "knowledge_card"
        assert card["summary"] == "知识卡片摘要。"
        assert card["concepts"] == ["递归基例", "根-左-右", "空树处理"]
        assert card["commonPitfalls"] == ["遗漏空指针", "左右顺序颠倒"]

        quiz = resources[2]
        assert quiz["type"] == "practice_quiz"
        assert quiz["summary"] == "练习小测摘要。"
        assert len(quiz["questions"]) == 2
        assert quiz["questions"][0]["prompt"] == "前序遍历 [1,2,3] 的结果是？"
        assert quiz["questions"][0]["answer"] == "[1,2,3]"

        code_lab = resources[3]
        assert code_lab["type"] == "code_lab"
        assert "body" not in code_lab
        assert "concepts" not in code_lab
        assert "questions" not in code_lab


def _create_resource_studio_context(
    db: Session,
) -> tuple[LearningSession, LearningPathNode, ResourceStudioVersion, ResourceStudioVersion]:
    learning_session = LearningSession(student_id="resource_studio_student")
    db.add(learning_session)
    db.flush()

    path = LearningPath(
        learning_session_id=learning_session.id,
        profile_id=None,
        version=1,
        rationale="resource studio test",
    )
    db.add(path)
    db.flush()
    learning_session.current_learning_path_id = path.id

    node = LearningPathNode(
        learning_path_id=path.id,
        position=1,
        node_type="mainline",
        module="linear_list",
        title="顺序表基础操作",
        course_fact_node_id=None,
        knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
    )
    db.add(node)
    db.flush()

    first = ResourceStudioVersion(
        learning_session_id=learning_session.id,
        learning_path_node_id=node.id,
        resource_type=ResourceStudioItemType.REVIEW_OUTLINE.value,
        version=1,
        generation_status="ready",
        governance_status="active",
        title="第一份提纲",
        content={"sections": []},
        citations=[],
        generation_source=ResourceStudioGenerationSource.LLM.value,
        generation_input={},
    )
    second = ResourceStudioVersion(
        learning_session_id=learning_session.id,
        learning_path_node_id=node.id,
        resource_type=ResourceStudioItemType.REVIEW_OUTLINE.value,
        version=2,
        generation_status="ready",
        governance_status="active",
        title="第二份提纲",
        content={"sections": []},
        citations=[],
        generation_source=ResourceStudioGenerationSource.LLM.value,
        generation_input={},
    )
    db.add_all([first, second])
    db.commit()
    db.refresh(learning_session)
    db.refresh(node)
    db.refresh(first)
    db.refresh(second)
    return learning_session, node, first, second


class TestResourceStudioVersionManagement:
    def test_rename_version_updates_title(self, session_factory: sessionmaker[Session]) -> None:
        with session_factory() as db:
            learning_session, node, first, _ = _create_resource_studio_context(db)

            result = rename_resource_studio_version(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id,
                "408 高频提纲",
            )

            assert result.title == "408 高频提纲"
            fetched = get_resource_studio_version(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id,
            )
            assert fetched.title == "408 高频提纲"

    def test_delete_version_hides_only_that_resource(self, session_factory: sessionmaker[Session]) -> None:
        with session_factory() as db:
            learning_session, node, first, second = _create_resource_studio_context(db)

            delete_resource_studio_version(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id,
            )

            listed = list_resource_studio_versions(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
            )
            assert listed.total == 1
            assert [item.version_id for item in listed.items] == [str(second.id)]

            with pytest.raises(LookupError):
                get_resource_studio_version(
                    db,
                    learning_session.id,
                    node.id,
                    ResourceStudioItemType.REVIEW_OUTLINE.value,
                    first.id,
                )

    def test_deleted_version_can_not_be_renamed(self, session_factory: sessionmaker[Session]) -> None:
        with session_factory() as db:
            learning_session, node, first, _ = _create_resource_studio_context(db)
            delete_resource_studio_version(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id,
            )

            with pytest.raises(LookupError):
                rename_resource_studio_version(
                    db,
                    learning_session.id,
                    node.id,
                    ResourceStudioItemType.REVIEW_OUTLINE.value,
                    first.id,
                    "不应成功",
                )


class TestResourceStudioVersionApiRoutes:
    """Route-level tests for PATCH rename and DELETE version endpoints."""

    def test_patch_rename_returns_200(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        with session_factory() as db:
            learning_session, node, first, _ = _create_resource_studio_context(db)
            body = ResourceStudioVersionUpdate(title="重命名测试标题")
            result = rename_version(
                learning_session.id,
                node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id,
                body,
                db,
            )
            assert result.title == "重命名测试标题"

    def test_patch_rename_blank_title_rejected(self) -> None:
        """Pydantic schema (part of the API route) rejects blank/whitespace-only titles."""
        with pytest.raises(ValueError):
            ResourceStudioVersionUpdate(title="   ")

    def test_delete_returns_204(self, session_factory: sessionmaker[Session]) -> None:
        with session_factory() as db:
            learning_session, node, first, second = _create_resource_studio_context(db)
            result = delete_version(
                learning_session.id,
                node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id,
                db,
            )
            assert result is None

    def test_get_deleted_version_returns_404(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        with session_factory() as db:
            learning_session, node, first, _ = _create_resource_studio_context(db)
            delete_version(
                learning_session.id,
                node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id,
                db,
            )
            with pytest.raises(HTTPException) as exc_info:
                get_version(
                    learning_session.id,
                    node.id,
                    ResourceStudioItemType.REVIEW_OUTLINE.value,
                    first.id,
                    db,
                )
            assert exc_info.value.status_code == 404

    def test_cross_path_node_access_returns_404(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """Accessing a node from a different learning path returns 404."""
        with session_factory() as db:
            session_a, node_a, _, _ = _create_resource_studio_context(db)

            # Create a second session with its own path and node
            session_b = LearningSession(student_id="other_student")
            db.add(session_b)
            db.flush()
            path_b = LearningPath(
                learning_session_id=session_b.id,
                profile_id=None,
                version=1,
                rationale="other path",
            )
            db.add(path_b)
            db.flush()
            session_b.current_learning_path_id = path_b.id
            node_b = LearningPathNode(
                learning_path_id=path_b.id,
                position=1,
                node_type="mainline",
                module="tree_binary_tree",
                title="二叉树遍历",
                course_fact_node_id=None,
                knowledge_node_refs=[],
            )
            db.add(node_b)
            db.commit()

            with pytest.raises(HTTPException) as exc_info:
                list_versions(
                    session_a.id,
                    node_b.id,
                    ResourceStudioItemType.REVIEW_OUTLINE.value,
                    limit=20,
                    offset=0,
                    db=db,
                )
            assert exc_info.value.status_code == 404
            assert "RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE" in str(
                exc_info.value.detail
            )


class TestGovernanceGateOnMutate:
    """非 active 版本必须被 rename/delete/feedback 拒绝（治理门禁回归测试）。"""

    def _make_non_active_version(
        self, db: Session, session_id: UUID, node_id: UUID, governance_status: str
    ) -> ResourceStudioVersion:
        from app.services.resource_studio import _get_next_version_number
        next_ver = _get_next_version_number(
            db, session_id, node_id, ResourceStudioItemType.REVIEW_OUTLINE.value
        )
        ver = ResourceStudioVersion(
            learning_session_id=session_id,
            learning_path_node_id=node_id,
            resource_type=ResourceStudioItemType.REVIEW_OUTLINE.value,
            version=next_ver,
            generation_status="ready",
            governance_status=governance_status,
            title=f"非活跃版本 ({governance_status})",
            content={"sections": []},
            citations=[],
            generation_source=ResourceStudioGenerationSource.LLM.value,
            generation_input={},
        )
        db.add(ver)
        db.commit()
        db.refresh(ver)
        return ver

    @pytest.mark.parametrize("non_active_status", [
        "draft",
        "review_pending",
        "revision_required",
        "council_pending",
        "critic_unavailable",
        "governance_blocked",
    ])
    def test_rename_rejects_non_active(
        self, session_factory: sessionmaker[Session], non_active_status: str
    ) -> None:
        with session_factory() as db:
            session, node, _, _ = _create_resource_studio_context(db)
            ver = self._make_non_active_version(db, session.id, node.id, non_active_status)
            with pytest.raises(LookupError, match="Resource studio version not found"):
                rename_resource_studio_version(
                    db, session.id, node.id,
                    ResourceStudioItemType.REVIEW_OUTLINE.value,
                    ver.id, "不应成功",
                )

    @pytest.mark.parametrize("non_active_status", [
        "draft",
        "review_pending",
        "revision_required",
        "council_pending",
        "critic_unavailable",
        "governance_blocked",
    ])
    def test_delete_rejects_non_active(
        self, session_factory: sessionmaker[Session], non_active_status: str
    ) -> None:
        with session_factory() as db:
            session, node, _, _ = _create_resource_studio_context(db)
            ver = self._make_non_active_version(db, session.id, node.id, non_active_status)
            with pytest.raises(LookupError, match="Resource studio version not found"):
                delete_resource_studio_version(
                    db, session.id, node.id,
                    ResourceStudioItemType.REVIEW_OUTLINE.value,
                    ver.id,
                )

    @pytest.mark.parametrize("non_active_status", [
        "draft",
        "review_pending",
        "revision_required",
        "council_pending",
        "critic_unavailable",
        "governance_blocked",
    ])
    def test_feedback_rejects_non_active(
        self, session_factory: sessionmaker[Session], non_active_status: str
    ) -> None:
        with session_factory() as db:
            session, node, _, _ = _create_resource_studio_context(db)
            ver = self._make_non_active_version(db, session.id, node.id, non_active_status)
            with pytest.raises(LookupError, match="Resource Studio version not found"):
                submit_resource_studio_version_feedback(
                    db, session.id, node.id,
                    ResourceStudioItemType.REVIEW_OUTLINE.value,
                    ver.id,
                    helpfulness="helpful",
                    perceived_difficulty="medium",
                    quality_issues=[],
                    comment="不应成功",
                )

    def test_rename_allows_active(self, session_factory: sessionmaker[Session]) -> None:
        """Active 版本应能正常重命名（确保门禁没有误伤）。"""
        with session_factory() as db:
            session, node, first, _ = _create_resource_studio_context(db)
            result = rename_resource_studio_version(
                db, session.id, node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id, "正常重命名",
            )
            assert result.title == "正常重命名"

    def test_delete_allows_active(self, session_factory: sessionmaker[Session]) -> None:
        """Active 版本应能正常删除（确保门禁没有误伤）。"""
        with session_factory() as db:
            session, node, first, _ = _create_resource_studio_context(db)
            delete_resource_studio_version(
                db, session.id, node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id,
            )

    def test_feedback_allows_active(self, session_factory: sessionmaker[Session]) -> None:
        """Active 版本应能正常提交反馈（确保门禁没有误伤）。"""
        with session_factory() as db:
            session, node, first, _ = _create_resource_studio_context(db)
            result = submit_resource_studio_version_feedback(
                db, session.id, node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
                first.id,
                helpfulness="helpful",
                perceived_difficulty="medium",
                quality_issues=[],
                comment="正常反馈",
            )
            assert result.helpfulness == "helpful"


class TestResourceStudioView:
    """Tests for get_resource_studio_view — the full studio projection."""

    def test_resource_studio_view_returns_six_items(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """View should contain exactly 6 item types."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            view = get_resource_studio_view(db, learning_session.id, node.id)

        assert len(view.items) == 6
        types = {item.type for item in view.items}
        expected = {
            ResourceStudioItemType.MISTAKE_ANALYSIS.value,
            ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
            ResourceStudioItemType.REVIEW_OUTLINE.value,
            ResourceStudioItemType.FLASH_CARDS.value,
            ResourceStudioItemType.WEAKNESS_LIST.value,
            ResourceStudioItemType.CONCEPT_EXPLANATION.value,
        }
        assert types == expected

    def test_knowledge_structure_baseline_when_not_generated(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """Without a persisted version, knowledge_structure shows not_generated with deterministic baseline."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            view = get_resource_studio_view(db, learning_session.id, node.id)

        ks_item = next(
            item for item in view.items
            if item.type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value
        )
        assert ks_item.status == "not_generated"
        assert ks_item.version_count == 0
        # Baseline synthetic version still available for display
        assert ks_item.current_version is not None
        assert ks_item.current_version.generation_source == "deterministic"
        assert ks_item.current_version.title == "知识结构图（基线）"
        # Now an LLM-recommended type
        assert ks_item.recommended is True
        assert ks_item.recommendation_reason is not None

    def test_knowledge_structure_has_nodes_and_edges(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """knowledge_structure should contain nodes and edges from course facts."""
        with session_factory() as db:
            # Use inorder_postorder which has preorder_recursive as prerequisite
            learning_session = LearningSession(student_id="ks_test_student")
            db.add(learning_session)
            db.flush()

            path = LearningPath(
                learning_session_id=learning_session.id,
                profile_id=None,
                version=1,
                rationale="ks test",
            )
            db.add(path)
            db.flush()
            learning_session.current_learning_path_id = path.id

            node = LearningPathNode(
                learning_path_id=path.id,
                position=1,
                node_type="mainline",
                module="tree_binary_tree",
                title="中序/后序遍历",
                course_fact_node_id="KB/tree_binary_tree/inorder_postorder",
                knowledge_node_refs=["KB/tree_binary_tree/inorder_postorder"],
            )
            db.add(node)
            db.flush()
            db.commit()

            view = get_resource_studio_view(db, learning_session.id, node.id)

        ks_item = next(
            item for item in view.items
            if item.type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value
        )
        assert ks_item.current_version is not None
        content = ks_item.current_version.content
        assert content is not None
        assert content.get("focusNodeId") == "KB/tree_binary_tree/inorder_postorder"
        nodes = content.get("nodes", [])
        edges = content.get("edges", [])
        assert len(nodes) >= 2  # Current node + at least 1 prerequisite
        # The current node should be present
        current_nodes = [n for n in nodes if n.get("kind") == "current_node"]
        assert len(current_nodes) == 1
        assert current_nodes[0]["id"] == "KB/tree_binary_tree/inorder_postorder"
        # Prerequisite node should be present
        prereq_nodes = [n for n in nodes if n.get("kind") == "prerequisite"]
        assert len(prereq_nodes) >= 1
        # Should have at least one prerequisite edge
        prereq_edges = [e for e in edges if e.get("relation") == "prerequisite"]
        assert len(prereq_edges) >= 1
        # Should have at least one related edge (same-module, non-adjacent)
        related_edges = [e for e in edges if e.get("relation") == "related"]
        assert len(related_edges) >= 1
        # No edge should use the old "same_module" relation
        same_module_edges = [e for e in edges if e.get("relation") == "same_module"]
        assert len(same_module_edges) == 0

    def test_next_learning_node_edge_for_adjacent_node(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """Path-adjacent same-module nodes should get next_learning_node edge."""
        with session_factory() as db:
            learning_session = LearningSession(student_id="ks_next_node")
            db.add(learning_session)
            db.flush()

            path = LearningPath(
                learning_session_id=learning_session.id,
                profile_id=None,
                version=1,
                rationale="ks next node test",
            )
            db.add(path)
            db.flush()
            learning_session.current_learning_path_id = path.id

            # Two nodes in same module, adjacent in path
            node1 = LearningPathNode(
                learning_path_id=path.id,
                position=1,
                node_type="mainline",
                module="sorting",
                title="快速排序",
                course_fact_node_id="KB/sorting/quick_sort",
                knowledge_node_refs=["KB/sorting/quick_sort"],
            )
            node2 = LearningPathNode(
                learning_path_id=path.id,
                position=2,
                node_type="mainline",
                module="sorting",
                title="堆排序",
                course_fact_node_id="KB/sorting/heap_sort",
                knowledge_node_refs=["KB/sorting/heap_sort"],
            )
            db.add_all([node1, node2])
            db.flush()
            db.commit()

            # Focus on node1 — node2 is adjacent next
            view = get_resource_studio_view(db, learning_session.id, node1.id)

        ks_item = next(
            item for item in view.items
            if item.type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value
        )
        assert ks_item.current_version is not None
        content = ks_item.current_version.content
        nodes = content.get("nodes", [])
        edges = content.get("edges", [])

        # heap_sort should appear as next_node kind
        next_nodes = [n for n in nodes if n.get("kind") == "next_node"]
        assert len(next_nodes) == 1
        assert next_nodes[0]["id"] == "KB/sorting/heap_sort"

        # Edge should be next_learning_node from quick_sort → heap_sort
        nl_edges = [e for e in edges if e.get("relation") == "next_learning_node"]
        assert len(nl_edges) == 1
        assert nl_edges[0]["source"] == "KB/sorting/quick_sort"
        assert nl_edges[0]["target"] == "KB/sorting/heap_sort"
        assert nl_edges[0]["label"] == "后续学习"

    def test_prev_adjacent_node_uses_next_learning_node(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """Previous path-adjacent node gets next_learning_node edge with '已学节点'."""
        with session_factory() as db:
            learning_session = LearningSession(student_id="ks_prev_node")
            db.add(learning_session)
            db.flush()

            path = LearningPath(
                learning_session_id=learning_session.id,
                profile_id=None,
                version=1,
                rationale="ks prev node test",
            )
            db.add(path)
            db.flush()
            learning_session.current_learning_path_id = path.id

            # Path: pos1=singly_linked_list_ops, pos2=sequential_list_ops
            # Focus on pos2; singly_linked_list is adjacent prev, not a prerequisite
            node1 = LearningPathNode(
                learning_path_id=path.id,
                position=1,
                node_type="mainline",
                module="linear_list",
                title="单链表基础操作",
                course_fact_node_id="KB/linear_list/singly_linked_list_ops",
                knowledge_node_refs=["KB/linear_list/singly_linked_list_ops"],
            )
            node2 = LearningPathNode(
                learning_path_id=path.id,
                position=2,
                node_type="mainline",
                module="linear_list",
                title="顺序表基础操作",
                course_fact_node_id="KB/linear_list/sequential_list_ops",
                knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
            )
            db.add_all([node1, node2])
            db.flush()
            db.commit()

            view = get_resource_studio_view(db, learning_session.id, node2.id)

        ks_item = next(
            item for item in view.items
            if item.type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value
        )
        assert ks_item.current_version is not None
        content = ks_item.current_version.content
        edges = content.get("edges", [])

        # Edge from singly_linked_list_ops → sequential_list_ops
        nl_edges = [e for e in edges if e.get("relation") == "next_learning_node"]
        assert len(nl_edges) == 1
        assert nl_edges[0]["source"] == "KB/linear_list/singly_linked_list_ops"
        assert nl_edges[0]["target"] == "KB/linear_list/sequential_list_ops"
        assert nl_edges[0]["label"] == "已学节点"

    def test_llm_items_show_not_generated_initially(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """LLM-generable items should start as not_generated with currentVersion null."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            view = get_resource_studio_view(db, learning_session.id, node.id)

        fc_item = next(
            item for item in view.items
            if item.type == ResourceStudioItemType.FLASH_CARDS.value
        )
        assert fc_item.status == "not_generated"
        assert fc_item.current_version is None
        assert fc_item.version_count == 0
        assert fc_item.recommended is True

        wl_item = next(
            item for item in view.items
            if item.type == ResourceStudioItemType.WEAKNESS_LIST.value
        )
        assert wl_item.status == "not_generated"
        assert wl_item.current_version is None


class TestGetResourceStudioItem:
    """Tests for get_resource_studio_item — single type projection."""

    def test_knowledge_structure_item_baseline_when_not_generated(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """knowledge_structure single item returns deterministic baseline when no persisted version."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            item = get_resource_studio_item(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
            )

        assert item.type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value
        assert item.status == "not_generated"
        assert item.version_count == 0
        assert item.current_version is not None  # Synthetic baseline
        assert item.current_version.generation_source == "deterministic"
        assert item.current_version.title == "知识结构图（基线）"
        assert item.recommended is True
        assert item.recommendation_reason is not None

    def test_llm_item_returns_not_generated(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """LLM-generable item without versions should show not_generated."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            item = get_resource_studio_item(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.FLASH_CARDS.value,
            )

        assert item.type == ResourceStudioItemType.FLASH_CARDS.value
        assert item.status == "not_generated"
        assert item.current_version is None
        assert item.version_count == 0
        assert item.recommended is True

    def test_review_outline_returns_existing_version(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """review_outline should return the latest version when one exists."""
        with session_factory() as db:
            learning_session, node, first, second = _create_resource_studio_context(db)
            item = get_resource_studio_item(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.REVIEW_OUTLINE.value,
            )

        assert item.type == ResourceStudioItemType.REVIEW_OUTLINE.value
        assert item.status == "ready"
        assert item.current_version is not None
        assert item.current_version.version == 2  # latest
        assert item.version_count == 2


class TestCreateConceptExplanationVersion:
    """Tests for create_concept_explanation_version — Agent runtime creation."""

    def _valid_concept_explanation_content(self) -> dict[str, object]:
        return {
            "title": "前序遍历递归",
            "summary": "理解递归实现的前序遍历流程",
            "explanation": "前序遍历按照根、左子树、右子树的顺序访问节点。",
            "key_points": ["递归基例是空节点", "先访问根再递归左右子树"],
            "example": {"title": "前序", "content": "访问顺序: 根→左→右"},
            "common_misconceptions": [
                {"misconception": "误以为中序先访问根", "correction": "前序始终先访问根"}
            ],
            "next_step": "练习前序遍历的递归实现",
        }

    def test_creates_ready_version(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """create_concept_explanation_version should persist a ready version."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            content = self._valid_concept_explanation_content()
            result = create_concept_explanation_version(
                db,
                learning_session.id,
                node.id,
                title="补充讲解卡",
                content=content,
                citations=[{
                    "citationId": "cit_1",
                    "sourceType": "knowledge_node",
                    "sourceRef": "KB/linear_list/sequential_list_ops",
                    "label": "顺序表",
                    "snippet": "顺序表",
                    "locator": {"kind": "segment", "sourceId": "KB/linear_list/sequential_list_ops", "segmentId": "seq#1"},
                }],
            )

        assert result.type == "concept_explanation"
        assert result.status == "ready"
        assert result.version == 1
        assert result.generation_source == "agent_runtime"
        assert result.content.get("title") == "前序遍历递归"

    def test_rejects_missing_required_fields(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """Missing required fields should raise ResourceStudioGenerationError."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            with pytest.raises(ResourceStudioGenerationError, match="missing required"):
                create_concept_explanation_version(
                    db,
                    learning_session.id,
                    node.id,
                    title="test",
                    content={"title": "incomplete", "summary": "x"},  # missing explanation, key_points
                    citations=[{
                        "citationId": "cit_1",
                        "sourceType": "knowledge_node",
                        "sourceRef": "KB/linear_list/sequential_list_ops",
                        "label": "顺序表",
                        "snippet": "顺序表",
                        "locator": {"kind": "segment", "sourceId": "KB/linear_list/sequential_list_ops", "segmentId": "seq#1"},
                    }],
                )

    def test_rejects_empty_key_points(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """Empty key_points should raise ResourceStudioGenerationError."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            content = self._valid_concept_explanation_content()
            content["key_points"] = []
            with pytest.raises(ResourceStudioGenerationError, match="key_points"):
                create_concept_explanation_version(
                    db,
                    learning_session.id,
                    node.id,
                    title="test",
                    content=content,
                    citations=[{
                        "citationId": "cit_1",
                        "sourceType": "knowledge_node",
                        "sourceRef": "KB/linear_list/sequential_list_ops",
                        "label": "顺序表",
                        "snippet": "顺序表",
                        "locator": {"kind": "segment", "sourceId": "KB/linear_list/sequential_list_ops", "segmentId": "seq#1"},
                    }],
                )

    def test_rejects_forbidden_fields(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """Forbidden fields (quiz, mastery_delta, etc.) should raise error."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            content = self._valid_concept_explanation_content()
            content["quiz"] = {"questions": []}
            with pytest.raises(ResourceStudioGenerationError, match="forbidden"):
                create_concept_explanation_version(
                    db,
                    learning_session.id,
                    node.id,
                    title="test",
                    content=content,
                    citations=[{
                        "citationId": "cit_1",
                        "sourceType": "knowledge_node",
                        "sourceRef": "KB/linear_list/sequential_list_ops",
                        "label": "顺序表",
                        "snippet": "顺序表",
                        "locator": {"kind": "segment", "sourceId": "KB/linear_list/sequential_list_ops", "segmentId": "seq#1"},
                    }],
                )

    def test_rejects_missing_citations(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """At least one citation is required."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            content = self._valid_concept_explanation_content()
            with pytest.raises(ResourceStudioGenerationError, match="at least one citation"):
                create_concept_explanation_version(
                    db,
                    learning_session.id,
                    node.id,
                    title="test",
                    content=content,
                    citations=[],
                )

    def test_persists_agent_run_id(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """create_concept_explanation_version should persist agent_run_id when provided."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            content = self._valid_concept_explanation_content()
            agent_run_id = uuid4()
            result = create_concept_explanation_version(
                db,
                learning_session.id,
                node.id,
                title="补充讲解卡（异步）",
                content=content,
                citations=[{
                    "citationId": "cit_1",
                    "sourceType": "knowledge_node",
                    "sourceRef": "KB/linear_list/sequential_list_ops",
                    "label": "顺序表",
                    "snippet": "顺序表",
                    "locator": {"kind": "segment", "sourceId": "KB/linear_list/sequential_list_ops", "segmentId": "seq#1"},
                }],
                agent_run_id=agent_run_id,
            )

        assert result.agent_run_id == str(agent_run_id)

    def test_agent_run_id_is_nullable(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """create_concept_explanation_version without agent_run_id should store None."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            content = self._valid_concept_explanation_content()
            result = create_concept_explanation_version(
                db,
                learning_session.id,
                node.id,
                title="补充讲解卡（同步）",
                content=content,
                citations=[{
                    "citationId": "cit_1",
                    "sourceType": "knowledge_node",
                    "sourceRef": "KB/linear_list/sequential_list_ops",
                    "label": "顺序表",
                    "snippet": "顺序表",
                    "locator": {"kind": "segment", "sourceId": "KB/linear_list/sequential_list_ops", "segmentId": "seq#1"},
                }],
            )

        assert result.agent_run_id is None


class TestWeaknessListContentValidation:
    """Tests for _validate_and_enrich_weakness_content — structured validation,
    knowledgeTags checking, patternTag format enforcement, and ID injection.

    VALID_REFS mirrors the full course fact knowledge_node_refs pool (11 unique refs
    across all 5 modules) to model the widened validation adopted in the product.
    """

    VALID_REFS = [
        "KB/linear_list/sequential_list_ops",
        "KB/linear_list/singly_linked_list_ops",
        "KB/searching/bst_intro",
        "KB/searching/sequential_binary_search",
        "KB/sorting/heap_sort",
        "KB/sorting/quick_sort",
        "KB/stack_queue/queue_level_order",
        "KB/stack_queue/stack_bracket_match",
        "KB/tree_binary_tree/inorder_postorder",
        "KB/tree_binary_tree/preorder_recursive",
        "KB/tree_binary_tree/threaded_binary_tree",
    ]

    # --- happy path ---

    def test_valid_weakness_content_gets_ids(self) -> None:
        """Valid points get wp_01, wp_02 injected."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        content = {
            "weaknessPoints": [
                {"point": "递归理解不足", "severity": "high", "suggestion": "多练习递归", "knowledgeTags": ["KB/tree_binary_tree/preorder_recursive"]},
                {"point": "指针操作生疏", "severity": "medium", "suggestion": "复习指针", "knowledgeTags": ["KB/linear_list/sequential_list_ops"]},
            ]
        }
        result = _validate_and_enrich_weakness_content(content, self.VALID_REFS)
        points = result["weaknessPoints"]
        assert len(points) == 2
        assert points[0]["weaknessPointId"] == "wp_01"
        assert points[1]["weaknessPointId"] == "wp_02"

    def test_valid_with_pattern_tags(self) -> None:
        """patternTags with PATTERN/... are accepted."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        content = {
            "weaknessPoints": [
                {"point": "单调栈不熟", "severity": "high", "suggestion": "练习单调栈",
                 "knowledgeTags": ["KB/tree_binary_tree/preorder_recursive"],
                 "patternTags": ["PATTERN/monotonic_stack"]},
            ]
        }
        result = _validate_and_enrich_weakness_content(content, self.VALID_REFS)
        assert result["weaknessPoints"][0]["weaknessPointId"] == "wp_01"
        assert result["weaknessPoints"][0]["patternTags"] == ["PATTERN/monotonic_stack"]

    def test_missing_pattern_tags_is_ok(self) -> None:
        """patternTags is optional."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        content = {
            "weaknessPoints": [
                {"point": "递归", "severity": "low", "suggestion": "练习",
                 "knowledgeTags": ["KB/tree_binary_tree/preorder_recursive"]},
            ]
        }
        result = _validate_and_enrich_weakness_content(content, self.VALID_REFS)
        assert result["weaknessPoints"][0]["weaknessPointId"] == "wp_01"

    def test_cross_module_knowledgeTag_accepted(self) -> None:
        """A knowledgeTag from a different module than the current node is valid.

        The weakness LLM may tag a weakness with a ref from a prerequisite or
        related module — this must not be rejected.
        """
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        # Current node is "linear_list" (sequential_list_ops), but the weakness
        # references a tree_binary_tree ref (preorder_recursive) — cross-module.
        content = {
            "weaknessPoints": [
                {"point": "递归树遍历不熟", "severity": "high", "suggestion": "练习前序递归",
                 "knowledgeTags": ["KB/tree_binary_tree/preorder_recursive"]},
            ]
        }
        result = _validate_and_enrich_weakness_content(content, self.VALID_REFS)
        assert result["weaknessPoints"][0]["weaknessPointId"] == "wp_01"

    def test_multiple_tags_across_modules(self) -> None:
        """A point with knowledgeTags from multiple modules is valid."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        content = {
            "weaknessPoints": [
                {"point": "综合排序和树", "severity": "medium", "suggestion": "练习",
                 "knowledgeTags": [
                     "KB/tree_binary_tree/preorder_recursive",
                     "KB/sorting/quick_sort",
                 ]},
            ]
        }
        result = _validate_and_enrich_weakness_content(content, self.VALID_REFS)
        assert result["weaknessPoints"][0]["weaknessPointId"] == "wp_01"
        assert len(result["weaknessPoints"][0]["knowledgeTags"]) == 2

    # --- failure cases ---

    def test_missing_weaknessPoints(self) -> None:
        """Missing weaknessPoints key should raise."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="weaknessPoints"):
            _validate_and_enrich_weakness_content({}, self.VALID_REFS)

    def test_empty_weaknessPoints(self) -> None:
        """Empty weaknessPoints list should raise."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="weaknessPoints"):
            _validate_and_enrich_weakness_content({"weaknessPoints": []}, self.VALID_REFS)

    def test_non_dict_point(self) -> None:
        """Non-dict item in weaknessPoints should raise."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="weaknessPoints\\[0\\]"):
            _validate_and_enrich_weakness_content(
                {"weaknessPoints": ["not a dict"]}, self.VALID_REFS
            )

    def test_missing_point_field(self) -> None:
        """Missing 'point' field should raise."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="point"):
            _validate_and_enrich_weakness_content(
                {"weaknessPoints": [{"severity": "high"}]}, self.VALID_REFS
            )

    def test_missing_knowledgeTags(self) -> None:
        """Missing knowledgeTags should raise."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="knowledgeTags"):
            _validate_and_enrich_weakness_content(
                {"weaknessPoints": [{"point": "test", "severity": "high", "suggestion": "fix"}]},
                self.VALID_REFS,
            )

    def test_empty_knowledgeTags(self) -> None:
        """Empty knowledgeTags list should raise."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="knowledgeTags"):
            _validate_and_enrich_weakness_content(
                {"weaknessPoints": [{"point": "test", "severity": "high", "suggestion": "fix",
                                     "knowledgeTags": []}]},
                self.VALID_REFS,
            )

    def test_invalid_knowledgeTag_ref(self) -> None:
        """knowledgeTag not in valid refs should raise."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="not a valid knowledge_node_ref"):
            _validate_and_enrich_weakness_content(
                {"weaknessPoints": [{"point": "test", "severity": "high", "suggestion": "fix",
                                     "knowledgeTags": ["KB/nonexistent/ref"]}]},
                self.VALID_REFS,
            )

    def test_empty_string_knowledgeTag(self) -> None:
        """Empty string in knowledgeTags should raise."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="empty or non-string"):
            _validate_and_enrich_weakness_content(
                {"weaknessPoints": [{"point": "test", "severity": "high", "suggestion": "fix",
                                     "knowledgeTags": [""]}]},
                self.VALID_REFS,
            )

    def test_patternTags_not_starting_with_PATTERN(self) -> None:
        """patternTag must start with PATTERN/."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="must start with 'PATTERN/'"):
            _validate_and_enrich_weakness_content(
                {"weaknessPoints": [{"point": "test", "severity": "high", "suggestion": "fix",
                                     "knowledgeTags": ["KB/tree_binary_tree/preorder_recursive"],
                                     "patternTags": ["sliding_window"]}]},
                self.VALID_REFS,
            )

    def test_patternTags_must_be_list(self) -> None:
        """patternTags must be a list if present."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        with pytest.raises(ResourceStudioGenerationError, match="must be a list"):
            _validate_and_enrich_weakness_content(
                {"weaknessPoints": [{"point": "test", "severity": "high", "suggestion": "fix",
                                     "knowledgeTags": ["KB/tree_binary_tree/preorder_recursive"],
                                     "patternTags": "PATTERN/monotonic_stack"}]},
                self.VALID_REFS,
            )

    def test_all_refs_are_validated(self) -> None:
        """All knowledgeTags in all points must be valid."""
        from app.services.resource_studio import _validate_and_enrich_weakness_content

        content = {
            "weaknessPoints": [
                {"point": "A", "severity": "high", "suggestion": "fix",
                 "knowledgeTags": ["KB/tree_binary_tree/preorder_recursive"]},
                {"point": "B", "severity": "high", "suggestion": "fix",
                 "knowledgeTags": ["KB/invalid/ref"]},
            ]
        }
        with pytest.raises(ResourceStudioGenerationError, match="not a valid knowledge_node_ref"):
            _validate_and_enrich_weakness_content(content, self.VALID_REFS)


class TestWeaknessListIntegration:
    """Integration tests for the full weakness_list generation pipeline.

    Verifies that _get_all_course_knowledge_refs() returns the correct refs,
    and that cross-module knowledgeTags are accepted.
    """

    def test_get_all_course_knowledge_refs_returns_all_refs(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """_get_all_course_knowledge_refs() should return unique refs including key ones."""
        from app.services.resource_studio import _get_all_course_knowledge_refs

        with session_factory():  # ensures loader is initialized
            refs = _get_all_course_knowledge_refs()

        assert len(refs) >= 10  # non-empty; exact count may grow with new course facts
        assert len(set(refs)) == len(refs)  # all unique
        assert "KB/linear_list/sequential_list_ops" in refs
        assert "KB/tree_binary_tree/preorder_recursive" in refs
        assert "KB/sorting/quick_sort" in refs
        assert "KB/stack_queue/stack_bracket_match" in refs
        assert "KB/searching/bst_intro" in refs

    def test_cross_module_ref_not_rejected_by_integration(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """A weakness point tagged with a cross-module ref passes validation.

        Current test node is in ''linear_list'' (sequential_list_ops), but the
        weakness references ''tree_binary_tree/preorder_recursive'' — the wider
        pool must accept it.
        """
        from app.services.resource_studio import (
            _get_all_course_knowledge_refs,
            _validate_and_enrich_weakness_content,
        )

        with session_factory():
            refs = _get_all_course_knowledge_refs()

        content = {
            "weaknessPoints": [
                {"point": "前序递归理解不足", "severity": "high", "suggestion": "多练习",
                 "knowledgeTags": ["KB/tree_binary_tree/preorder_recursive"]},
            ]
        }
        result = _validate_and_enrich_weakness_content(content, refs)
        assert result["weaknessPoints"][0]["weaknessPointId"] == "wp_01"

    def test_non_course_ref_still_rejected(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """A completely fake ref is still rejected — the widening is controlled."""
        from app.services.resource_studio import (
            _get_all_course_knowledge_refs,
            _validate_and_enrich_weakness_content,
        )

        with session_factory():
            refs = _get_all_course_knowledge_refs()

        with pytest.raises(ResourceStudioGenerationError, match="not a valid knowledge_node_ref"):
            _validate_and_enrich_weakness_content(
                {"weaknessPoints": [{"point": "test", "severity": "high", "suggestion": "fix",
                                     "knowledgeTags": ["KB/fake/ref"]}]},
                refs,
            )


class TestKnowledgeStructureGeneration:
    """Tests for knowledge_structure as a generable LLM resource type."""

    def test_knowledge_structure_is_in_llm_types(
        self) -> None:
        """knowledge_structure should now be in _LLM_TYPES."""
        from app.services.resource_studio import _LLM_TYPES
        assert ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value in _LLM_TYPES

    def test_validate_knowledge_structure_content_valid(
        self) -> None:
        """Valid knowledge_structure content passes validation."""
        from app.services.resource_studio import _validate_knowledge_structure_content

        content = {
            "focusNodeId": "KB/tree/binary_tree",
            "nodes": [
                {"id": "KB/tree/binary_tree", "label": "二叉树", "kind": "current_node", "module": "tree"},
                {"id": "KB/tree/bt_traversal", "label": "遍历", "kind": "prerequisite", "module": "tree"},
            ],
            "edges": [
                {"id": "e1", "source": "KB/tree/binary_tree", "target": "KB/tree/bt_traversal",
                 "relation": "prerequisite", "label": "前置知识"},
            ],
        }
        result = _validate_knowledge_structure_content(content)
        assert result["focusNodeId"] == "KB/tree/binary_tree"
        assert len(result["nodes"]) == 2
        assert len(result["edges"]) == 1

    def test_validate_knowledge_structure_content_drops_bad_nodes(
        self) -> None:
        """Nodes without id/label should be dropped; completely invalid content should fail."""
        from app.services.resource_studio import (
            _validate_knowledge_structure_content,
            ResourceStudioGenerationError,
        )

        # Node missing label — should be dropped
        content = {
            "focusNodeId": "KB/test",
            "nodes": [
                {"id": "good", "label": "好节点", "kind": "current_node", "module": "test"},
                {"id": "bad", "kind": "current_node", "module": "test"},  # missing label
            ],
            "edges": [],
        }
        result = _validate_knowledge_structure_content(content)
        assert len(result["nodes"]) == 1

        # Unknown kind should be downgraded to related_node
        content = {
            "focusNodeId": "KB/test",
            "nodes": [
                {"id": "n1", "label": "未知类型", "kind": "unknown_type", "module": "test"},
            ],
            "edges": [],
        }
        result = _validate_knowledge_structure_content(content)
        assert result["nodes"][0]["kind"] == "related_node"

        # Empty nodes should raise
        with pytest.raises(ResourceStudioGenerationError):
            _validate_knowledge_structure_content({"focusNodeId": "KB/test", "nodes": [], "edges": []})

        # Missing focusNodeId should raise
        with pytest.raises(ResourceStudioGenerationError):
            _validate_knowledge_structure_content({"nodes": [{"id": "n1", "label": "x", "kind": "current_node", "module": "test"}], "edges": []})

    def test_validate_knowledge_structure_content_drops_bad_edges(
        self) -> None:
        """Edges referencing non-existent nodes or with unknown relation should be dropped/upgraded."""
        from app.services.resource_studio import _validate_knowledge_structure_content

        content = {
            "focusNodeId": "KB/a",
            "nodes": [
                {"id": "KB/a", "label": "A", "kind": "current_node", "module": "test"},
                {"id": "KB/b", "label": "B", "kind": "related_node", "module": "test"},
            ],
            "edges": [
                {"id": "e1", "source": "KB/a", "target": "KB/b", "relation": "prerequisite"},
                {"id": "e2", "source": "KB/a", "target": "nonexistent", "relation": "related"},  # bad target
                {"id": "e3", "source": "KB/a", "target": "KB/b", "relation": "unknown_rel"},  # unknown relation
            ],
        }
        result = _validate_knowledge_structure_content(content)
        # e2 should be dropped, e3 should have relation downgraded to "related"
        edge_ids = {e["id"] for e in result["edges"]}
        assert "e1" in edge_ids
        assert "e2" not in edge_ids
        # Find e3
        e3 = next(e for e in result["edges"] if e["id"] == "e3")
        assert e3["relation"] == "related"

    def test_validate_knowledge_structure_truncates_long_labels(
        self) -> None:
        """Labels exceeding max length should be truncated."""
        from app.services.resource_studio import _validate_knowledge_structure_content, _MAX_LABEL_LENGTH

        long_label = "X" * (_MAX_LABEL_LENGTH + 10)
        content = {
            "focusNodeId": "KB/test",
            "nodes": [
                {"id": "n1", "label": long_label, "kind": "current_node", "module": "test"},
            ],
            "edges": [],
        }
        result = _validate_knowledge_structure_content(content)
        assert len(result["nodes"][0]["label"]) == _MAX_LABEL_LENGTH

    def test_validate_knowledge_structure_node_cap_drops_orphan_edges(
        self) -> None:
        """When nodes exceed _MAX_KS_NODES, edges referencing truncated nodes must be dropped."""
        from app.services.resource_studio import (
            _validate_knowledge_structure_content,
            _MAX_KS_NODES,
        )

        # Create _MAX_KS_NODES + 3 valid nodes. Nodes beyond the cap have edges
        # that must be dropped.
        nodes = [
            {"id": f"KB/n{i:03d}", "label": f"Node {i}", "kind": "related_node", "module": "test"}
            for i in range(_MAX_KS_NODES + 3)
        ]
        # Edge from the first capped node (index _MAX_KS_NODES) to another capped node
        edges = [
            {
                "id": "orphan_edge",
                "source": f"KB/n{_MAX_KS_NODES:03d}",
                "target": f"KB/n{_MAX_KS_NODES + 1:03d}",
                "relation": "related",
            },
            {
                "id": "valid_edge",
                "source": "KB/n000",
                "target": "KB/n001",
                "relation": "prerequisite",
            },
        ]
        content = {"focusNodeId": "KB/n000", "nodes": nodes, "edges": edges}
        result = _validate_knowledge_structure_content(content)

        assert len(result["nodes"]) == _MAX_KS_NODES
        edge_ids = {e["id"] for e in result["edges"]}
        assert "valid_edge" in edge_ids, "Edge between uncapped nodes must survive"
        assert "orphan_edge" not in edge_ids, (
            "Edge referencing truncated nodes must be dropped"
        )

    def test_validate_knowledge_structure_edge_cap_applied_after_node_cap(
        self) -> None:
        """Edge cap is applied after node cap; no crash on large input."""
        from app.services.resource_studio import (
            _validate_knowledge_structure_content,
            _MAX_KS_NODES,
            _MAX_KS_EDGES,
        )

        # Many nodes, many edges — both caps must apply cleanly
        nodes = [
            {"id": f"KB/n{i:03d}", "label": f"N{i}", "kind": "current_node" if i == 0 else "related_node", "module": "test"}
            for i in range(_MAX_KS_NODES + 5)
        ]
        edges = []
        for i in range(_MAX_KS_EDGES + 20):
            src_idx = i % _MAX_KS_NODES
            tgt_idx = (i + 1) % _MAX_KS_NODES
            edges.append({
                "id": f"e_{i}",
                "source": f"KB/n{src_idx:03d}",
                "target": f"KB/n{tgt_idx:03d}",
                "relation": "related",
            })

        content = {"focusNodeId": "KB/n000", "nodes": nodes, "edges": edges}
        result = _validate_knowledge_structure_content(content)

        assert len(result["nodes"]) == _MAX_KS_NODES
        assert len(result["edges"]) <= _MAX_KS_EDGES
        # All edges must reference valid (capped) nodes
        valid_ids = {n["id"] for n in result["nodes"]}
        for e in result["edges"]:
            assert e["source"] in valid_ids, (
                f"Edge {e['id']} source {e['source']} not in capped nodes"
            )
            assert e["target"] in valid_ids, (
                f"Edge {e['id']} target {e['target']} not in capped nodes"
            )

    def test_knowledge_structure_not_in_non_generable(
        self) -> None:
        """knowledge_structure should NOT be in _NON_GENERABLE_TYPES."""
        from app.services.resource_studio import _NON_GENERABLE_TYPES
        assert ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value not in _NON_GENERABLE_TYPES

    def test_knowledge_structure_persisted_version_supports_rename_and_delete(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """A real persisted knowledge_structure version should support rename/delete."""
        from app.services.resource_studio import (
            rename_resource_studio_version,
            delete_resource_studio_version,
            ResourceStudioInvalidTypeError,
        )

        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            # Create a version directly in DB to simulate a persisted version
            version = ResourceStudioVersion(
                learning_session_id=learning_session.id,
                learning_path_node_id=node.id,
                resource_type=ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
                version=1,
                generation_status="ready",
                governance_status="active",
                title="已生成思维导图",
                content={"focusNodeId": "KB/test", "nodes": [], "edges": []},
                citations=[],
                generation_source=ResourceStudioGenerationSource.LLM.value,
            )
            db.add(version)
            db.commit()
            db.refresh(version)
            version_id = version.id

            # Rename should work
            renamed = rename_resource_studio_version(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
                version_id,
                "重命名后的思维导图",
            )
            assert renamed.title == "重命名后的思维导图"

            # Delete should work
            delete_resource_studio_version(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
                version_id,
            )
            # Verify it's deleted
            from app.services.resource_studio import get_resource_studio_version
            with pytest.raises(LookupError):
                get_resource_studio_version(
                    db,
                    learning_session.id,
                    node.id,
                    ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
                    version_id,
                )

    def test_persisted_version_shows_in_view(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """When a knowledge_structure version is persisted, it should show in the view."""
        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            # Create a persisted LLM version
            version = ResourceStudioVersion(
                learning_session_id=learning_session.id,
                learning_path_node_id=node.id,
                resource_type=ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
                version=1,
                generation_status="ready",
                governance_status="active",
                title="LLM 思维导图",
                content={"focusNodeId": "KB/test", "nodes": [], "edges": []},
                citations=[],
                generation_source=ResourceStudioGenerationSource.LLM.value,
            )
            db.add(version)
            db.commit()

            view = get_resource_studio_view(db, learning_session.id, node.id)
            ks_item = next(
                item for item in view.items
                if item.type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value
            )
            assert ks_item.status == "ready"
            assert ks_item.version_count == 1
            assert ks_item.current_version is not None
            assert ks_item.current_version.generation_source == "llm"
            assert ks_item.current_version.title == "LLM 思维导图"
            assert ks_item.recommended is True

    def test_knowledge_structure_persisted_version_supports_feedback(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """A real persisted knowledge_structure version should accept feedback."""
        from app.services.resource_studio import submit_resource_studio_version_feedback

        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            version = ResourceStudioVersion(
                learning_session_id=learning_session.id,
                learning_path_node_id=node.id,
                resource_type=ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
                version=1,
                generation_status="ready",
                governance_status="active",
                title="可反馈思维导图",
                content={"focusNodeId": "KB/test", "nodes": [], "edges": []},
                citations=[],
                generation_source=ResourceStudioGenerationSource.LLM.value,
            )
            db.add(version)
            db.commit()
            db.refresh(version)

            feedback = submit_resource_studio_version_feedback(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
                version.id,
                helpfulness="helpful",
                perceived_difficulty="medium",
                quality_issues=[],
                comment="图谱展示清晰",
            )
            assert feedback.helpfulness == "helpful"
            assert feedback.comment == "图谱展示清晰"

    def test_create_knowledge_structure_version_persists_real_version(
        self, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """create_resource_studio_version with knowledge_structure must create
        a real persisted DB version and update the view projection."""
        from app.services.resource_studio import (
            _generate_with_llm as _original_generate,
            create_resource_studio_version,
            _NON_GENERABLE_TYPES,
        )

        # Sanity: NOT in non-generable set
        assert ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value not in _NON_GENERABLE_TYPES

        valid_ks_content = {
            "focusNodeId": "KB/test/focus",
            "nodes": [
                {"id": "KB/test/focus", "label": "焦点节点", "kind": "current_node", "module": "test"},
                {"id": "KB/test/prereq", "label": "前置节点", "kind": "prerequisite", "module": "test"},
            ],
            "edges": [
                {"id": "e1", "source": "KB/test/prereq", "target": "KB/test/focus",
                 "relation": "prerequisite", "label": "前置"},
            ],
        }

        def mock_generate(ctx: dict, rtype: str):
            return ("思维导图测试", valid_ks_content, [])

        monkeypatch.setattr(
            "app.services.resource_studio._generate_with_llm",
            mock_generate,
        )

        with session_factory() as db:
            learning_session, node, _, _ = _create_resource_studio_context(db)
            result = create_resource_studio_version(
                db,
                learning_session.id,
                node.id,
                ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
                user_title="我的思维导图",
            )

        assert result.type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value
        assert result.status == "ready"
        assert result.title == "我的思维导图"
        assert result.generation_source == "llm"
        assert result.version == 1
        assert result.content is not None
        assert result.content.get("focusNodeId") == "KB/test/focus"
        assert len(result.content.get("nodes", [])) == 2

        # Verify it's in the DB as a real row
        with session_factory() as db:
            from sqlalchemy import select
            row = db.scalar(
                select(ResourceStudioVersion).where(
                    ResourceStudioVersion.id == UUID(result.version_id)
                )
            )
            assert row is not None
            assert row.resource_type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value
            assert row.generation_status == "ready"
            assert row.generation_source == "llm"

        # Verify the view shows the synced version as active and visible.
        # Sync API (review_outline, flash_cards, knowledge_structure, etc.)
        # creates immediately active versions — only Agent Runtime
        # concept_explanation goes through draft → governance → active.
        with session_factory() as db:
            view = get_resource_studio_view(db, learning_session.id, node.id)
            ks_item = next(
                item for item in view.items
                if item.type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value
            )
            assert ks_item.status == "ready", (
                f"Sync API should produce active version, got status={ks_item.status!r}"
            )
            assert ks_item.version_count == 1
            assert ks_item.current_version is not None
            assert ks_item.current_version.version_id == result.version_id
