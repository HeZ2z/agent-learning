"""ORM 模型与数据库基础设施单元测试。"""

from sqlalchemy import create_mock_engine
from sqlalchemy.orm import configure_mappers

from app.db.base import Base
from app.db.health import check_database_connection
from app.models.runtime import (
    AgentRun,
    AgentRunIntent,
    AgentRunMutationScope,
    AgentRunStatus,
    AgentRunTriggerType,
    AgentTask,
    AgentTaskStatus,
    AgentTrace,
    BackflowSignal,
    ERROR_MODE_TAGS,
    Material,
    MaterialQuestionAnswer,
    MaterialSegment,
    STYLE_HINT_TAGS,
    AsyncTask,
    CodeLabSubmissionAttempt,
    CodeSubmissionAttemptStatus,
    CodeSubmissionInputMode,
    CodeLabSubmission,
    CodeSubmissionStatus,
    LearningPack,
    LearningPackStatus,
    LearningPath,
    LearningPathNode,
    LearningSession,
    LearningSourceEmbedding,
    LearningSourceSegment,
    NodeFeedback,
    ResourceFeedback,
    ResourceItem,
    ResourceType,
    StudentProfile,
    TaskKind,
    TaskStatus,
    default_error_mode_stats,
    default_style_hint_stats,
)


def test_default_error_mode_stats_contains_all_required_tags() -> None:
    """验证 error_mode_stats 包含所有预定义错误标签且初始值为 0。"""
    stats = default_error_mode_stats()

    assert set(stats) == set(ERROR_MODE_TAGS)
    assert all(value == 0 for value in stats.values())
    assert "ITERATIVE_NOT_EXPECTED" not in stats


def test_default_error_mode_stats_returns_independent_dicts() -> None:
    """验证每次调用 default_error_mode_stats 返回独立字典。"""
    first = default_error_mode_stats()
    second = default_error_mode_stats()

    first["NULL_SAFETY"] = 3

    assert second["NULL_SAFETY"] == 0


def test_default_style_hint_stats_contains_all_required_tags() -> None:
    """验证 style_hint_stats 独立保存风格提示标签且初始值为 0。"""
    stats = default_style_hint_stats()

    assert set(stats) == set(STYLE_HINT_TAGS)
    assert stats == {"ITERATIVE_NOT_EXPECTED": 0}
    assert "ITERATIVE_NOT_EXPECTED" not in ERROR_MODE_TAGS


def test_runtime_mappers_configure() -> None:
    """验证所有 ORM 映射器可正常配置。"""
    configure_mappers()


def test_metadata_compiles_for_postgresql() -> None:
    """验证所有表 DDL 可在 PostgreSQL 方言下正确编译。

    使用 Mock 引擎捕获 SQL 语句，检查关键表和枚举值。
    """
    statements: list[str] = []
    engine = create_mock_engine(
        "postgresql+psycopg://",
        lambda sql, *args, **kwargs: statements.append(str(sql.compile(dialect=engine.dialect))),
    )

    Base.metadata.create_all(engine)

    assert any("CREATE TABLE learning_sessions" in statement for statement in statements)
    assert any("CREATE TABLE code_lab_submission_attempts" in statement for statement in statements)
    assert any("CREATE TABLE code_lab_submissions" in statement for statement in statements)
    assert any("attempt_id" in statement for statement in statements)
    assert any("style_hint_stats" in statement for statement in statements)
    assert any("style_hints" in statement for statement in statements)
    assert any("'code_lab'" in statement for statement in statements)
    assert not any("'CODE_LAB'" in statement for statement in statements)
    assert any("CREATE TABLE materials" in statement for statement in statements)
    assert any("CREATE TABLE material_segments" in statement for statement in statements)
    assert any("CREATE TABLE material_question_answers" in statement for statement in statements)
    assert any("CREATE TABLE agent_traces" in statement for statement in statements)
    assert any("CREATE TABLE backflow_signals" in statement for statement in statements)
    assert any("CREATE TABLE learning_source_segments" in statement for statement in statements)
    assert any("CREATE TABLE learning_source_embeddings" in statement for statement in statements)
    assert any("embedding vector" in statement for statement in statements)
    assert any("CREATE TABLE node_conversations" in statement for statement in statements)
    assert any("CREATE TABLE node_conversation_messages" in statement for statement in statements)
    assert any("CREATE TABLE agent_runs" in statement for statement in statements)
    assert any("CREATE TABLE agent_tasks" in statement for statement in statements)
    assert any("CREATE TABLE agent_task_dependencies" in statement for statement in statements)
    assert any("CREATE TABLE agent_proposals" in statement for statement in statements)


def test_can_construct_first_happy_path_graph() -> None:
    """验证 408 循环的核心实体图可完整构建（Happy Path）。

    构建从 LearningSession → StudentProfile → LearningPath →
    LearningPathNode → LearningPack → ResourceItem → AsyncTask →
    CodeLabSubmission → ResourceFeedback → NodeFeedback 的完整链。
    """
    session = LearningSession(student_id="demo_student")
    profile = StudentProfile(
        student_id="demo_student",
        learning_session=session,
        version=1,
        summary="树递归基例薄弱。",
    )
    path = LearningPath(
        learning_session=session,
        profile_id=profile.id,
        version=1,
        rationale="先补二叉树前序遍历。",
    )
    node = LearningPathNode(
        learning_path=path,
        position=1,
        node_type="remedial",
        module="tree_binary_tree",
        title="二叉树前序遍历",
        knowledge_node_refs=["KB/tree_binary_tree/preorder_recursive"],
    )
    pack = LearningPack(
        learning_session=session,
        learning_path_node_id=node.id,
        version=1,
        status=LearningPackStatus.READY,
    )
    code_lab = ResourceItem(
        learning_pack=pack,
        position=1,
        type=ResourceType.CODE_LAB,
        title="二叉树前序遍历函数补全",
        content={"functionName": "preorder_traversal"},
        source_refs=["KB/tree_binary_tree/preorder_recursive"],
    )
    task = AsyncTask(
        learning_session_id=session.id,
        kind=TaskKind.CODE_LAB_SUBMISSION,
        status=TaskStatus.COMPLETED,
        result={"submissionId": "demo"},
    )
    attempt = CodeLabSubmissionAttempt(
        learning_session_id=session.id,
        resource_item=code_lab,
        status=CodeSubmissionAttemptStatus.ACCEPTED,
        raw_code="def preorder_traversal(root):\n    return []",
        input_mode=CodeSubmissionInputMode.FUNCTION_DEFINITION,
        normalizer_version="preorder_normalizer_v1",
        violations=[],
    )
    submission = CodeLabSubmission(
        learning_session_id=session.id,
        attempt=attempt,
        resource_item=code_lab,
        async_task=task,
        status=CodeSubmissionStatus.COMPLETED,
        raw_code="def preorder_traversal(root):\n    return []",
        normalized_code="def preorder_traversal(root):\n    return []",
        input_mode=CodeSubmissionInputMode.FUNCTION_DEFINITION,
        normalizer_version="preorder_normalizer_v1",
        passed=False,
        failed_cases=["standard_tree"],
        error_mode_tags=["RECURSION_ORDER_WRONG"],
        style_hints=[],
        source_refs=[
            "KB/tree_binary_tree/preorder_recursive",
            "KB/error_patterns/recursion_order_wrong",
        ],
    )
    source_segment = LearningSourceSegment(
        source_type="certified_material",
        source_kind="certified_textbook",
        source_id="CM/for-rag/2026-data-structure",
        segment_id="CM/for-rag/2026-data-structure#page:014:segment:0001",
        title="2026数据结构考研复习指导",
        label="2026数据结构考研复习指导 p.14",
        module="linear_list",
        knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
        page_start=14,
        page_end=14,
        text="数据结构包括逻辑结构、存储结构和数据的运算。",
        char_count=23,
        content_hash="0" * 64,
        source_metadata={"quality": "reviewed_ocr"},
    )
    embedding = LearningSourceEmbedding(
        source_segment=source_segment,
        provider="openai",
        model="text-embedding-3-small",
        dimensions=1536,
        embedding=None,
        content_hash="0" * 64,
        status="pending",
        error="",
    )
    resource_feedback = ResourceFeedback(
        learning_session_id=session.id,
        resource_item=code_lab,
        usefulness="useful",
        perceived_difficulty="hard",
        quality_issues=[],
    )
    node_feedback = NodeFeedback(
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        practice_performance={"passed": False},
        self_assessed_mastery="low",
        time_spent_seconds=900,
    )
    agent_run = AgentRun(
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        trigger_type=AgentRunTriggerType.CONVERSATION_TURN,
        trigger_ref_type="node_conversation_message",
        trigger_ref_id=session.id,
        run_intent=AgentRunIntent.PRODUCE_ARTIFACT,
        mutation_scope=AgentRunMutationScope.RESOURCE_STUDIO,
        mutation_ref_type="learning_path_node",
        mutation_ref_id=node.id,
        capability_set="learning_page_resource_artifact",
        status=AgentRunStatus.RUNNING,
    )
    agent_task = AgentTask(
        agent_run=agent_run,
        async_task_id=task.id,
        agent_type="resource_generation_agent",
        task_name="generate_concept_explanation",
        status=AgentTaskStatus.QUEUED,
        capability_set="learning_page_resource_artifact",
        input={},
        output={},
        error={},
    )

    assert set(default_error_mode_stats()) == set(ERROR_MODE_TAGS)
    assert set(default_style_hint_stats()) == set(STYLE_HINT_TAGS)
    assert session.profiles == [profile]
    assert path.nodes == [node]
    assert pack.resources == [code_lab]
    assert attempt.code_submission is submission
    assert submission.raw_code.startswith("def preorder_traversal")
    assert submission.normalized_code.startswith("def preorder_traversal")
    assert resource_feedback.resource_item is code_lab
    assert node_feedback.practice_performance == {"passed": False}
    assert agent_run.tasks == [agent_task]


def test_database_health_check_reports_ok_for_working_session() -> None:
    """验证 db 健康检查在连接正常时返回 (True, \"ok\")。"""

    class FakeSession:
        def execute(self, statement: object) -> None:
            assert "SELECT 1" in str(statement)

    assert check_database_connection(FakeSession()) == (True, "ok")
