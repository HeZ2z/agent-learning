from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.agent_runtime.action_registry import (
    ACTION_GENERATE_CONCEPT_EXPLANATION,
    require_system_action,
)
from app.agent_runtime.orchestration import create_concept_explanation_run
from app.agent_runtime.tools.vector_retrieval import retrieve_learning_source_citations
from app.agent_runtime.workers import resource_generation
from app.models.resource_studio import ResourceStudioVersion, ResourceStudioVersionFeedback
from app.models.runtime import (
    AgentRunEvent,
    AgentRunStatus,
    AgentTaskStatus,
    LearningPath,
    LearningPathNode,
    LearningSession,
    LearningSourceSegment,
    TaskStatus,
)
from app.services.resource_studio import submit_resource_studio_version_feedback


class FakeDb:
    def __init__(self) -> None:
        self.objects: dict[object, object] = {}
        self.added: list[object] = []

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            obj.id = uuid4()
        if hasattr(obj, "created_at") and getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(timezone.utc)
        if hasattr(obj, "updated_at") and getattr(obj, "updated_at", None) is None:
            obj.updated_at = datetime.now(timezone.utc)
        self.added.append(obj)
        self.objects[(obj.__class__, obj.id)] = obj

    def flush(self) -> None:
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                obj.id = uuid4()
            if hasattr(obj, "created_at") and getattr(obj, "created_at", None) is None:
                obj.created_at = datetime.now(timezone.utc)
            if hasattr(obj, "updated_at") and getattr(obj, "updated_at", None) is None:
                obj.updated_at = datetime.now(timezone.utc)
            self.objects[(obj.__class__, obj.id)] = obj

    def expire(self, obj: object) -> None:
        pass  # no-op for test; real SQLAlchemy marks the object for DB refresh

    def commit(self) -> None:
        self.flush()

    def refresh(self, obj: object) -> None:
        self.objects[(obj.__class__, obj.id)] = obj

    @contextmanager
    def begin_nested(self):
        yield

    def get(self, model: type, obj_id: object) -> object | None:
        return self.objects.get((model, obj_id))

    def scalar(self, statement: object) -> object | None:
        text = str(statement)
        if "max(agent_run_events.seq)" in text:
            seqs = [
                obj.seq
                for (model, _), obj in self.objects.items()
                if model is AgentRunEvent and getattr(obj, "seq", None) is not None
            ]
            return max(seqs) if seqs else None
        if "agent_run_events" in text:
            params = statement.compile().params  # type: ignore[attr-defined]
            event_type = next(
                (value for key, value in params.items() if "event_type" in key),
                None,
            )
            return next(
                (
                    obj.id
                    for (model, _), obj in self.objects.items()
                    if model is AgentRunEvent and obj.event_type == event_type
                ),
                None,
            )
        if "node_conversations" in text:
            return None
        if "max(resource_studio_versions.version)" in text:
            return None
        if "resource_studio_versions" in text:
            return next(
                (
                    obj
                    for (model, _), obj in self.objects.items()
                    if model is ResourceStudioVersion
                ),
                None,
            )
        return None

    def scalars(self, statement: object):
        text = str(statement)
        if "learning_source_segments" in text:
            return FakeScalarResult(
                [
                    obj
                    for (model, _), obj in self.objects.items()
                    if model is LearningSourceSegment
                ]
            )
        return FakeScalarResult([])

    def execute(self, statement: object):
        return FakeScalarResult([])


class FakeScalarResult:
    def __init__(self, rows: list[object]) -> None:
        self.rows = rows

    def all(self) -> list[object]:
        return self.rows

    def __iter__(self):
        return iter(self.rows)


def _seed_runtime_graph(db: FakeDb):
    session = LearningSession(student_id="student")
    session.id = uuid4()
    path = LearningPath(learning_session_id=session.id, version=1, rationale="")
    path.id = uuid4()
    node = LearningPathNode(
        learning_path_id=path.id,
        position=1,
        node_type="remedial",
        module="tree_binary_tree",
        title="二叉树遍历",
        knowledge_node_refs=["KB/tree_binary_tree/tree_traversal"],
    )
    node.id = uuid4()
    session.current_learning_path_id = path.id
    segment = LearningSourceSegment(
        source_type="certified_material",
        source_kind="certified_textbook",
        source_id="CM/test",
        segment_id="KB/tree_binary_tree/tree_traversal#segment:definition",
        title="二叉树遍历",
        label="二叉树遍历 · 定义",
        module="tree_binary_tree",
        knowledge_node_refs=["KB/tree_binary_tree/tree_traversal"],
        text="二叉树遍历是按某种规则访问每个节点。",
        char_count=20,
        content_hash="0" * 64,
        source_metadata={},
    )
    segment.id = uuid4()
    for obj in [session, path, node, segment]:
        db.objects[(obj.__class__, obj.id)] = obj
    return session, node


def test_concept_explanation_run_uses_registered_action_definition() -> None:
    """The only system action entry point resolves its fields from the registry."""
    db = FakeDb()
    session, node = _seed_runtime_graph(db)

    run, task, _ = create_concept_explanation_run(
        db,  # type: ignore[arg-type]
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        prompt="帮我讲一下遍历",
    )

    action = require_system_action(ACTION_GENERATE_CONCEPT_EXPLANATION)
    assert run.action_type == ACTION_GENERATE_CONCEPT_EXPLANATION
    assert run.run_intent.value == action.run_intent
    assert run.mutation_scope.value == action.mutation_scope
    assert run.capability_set == action.capability_set
    assert task.capability_set == action.capability_set


def test_concept_explanation_worker_creates_ready_version(monkeypatch: pytest.MonkeyPatch) -> None:
    db = FakeDb()
    session, node = _seed_runtime_graph(db)

    run, task, async_task = create_concept_explanation_run(
        db,  # type: ignore[arg-type]
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        prompt="帮我讲一下遍历",
    )

    def fake_generate(*args, **kwargs):
        return (
            "二叉树遍历讲解",
            {
                "title": "二叉树遍历讲解",
                "summary": "解释遍历是什么。",
                "explanation": "遍历就是按规则访问每个节点。",
                "key_points": ["访问每个节点", "规则决定顺序", "常用于递归"],
            },
        )

    monkeypatch.setattr(resource_generation, "_generate_content_with_llm", fake_generate)

    result = resource_generation.run_generate_concept_explanation(db, task.id)  # type: ignore[arg-type]

    versions = [
        obj
        for (model, _), obj in db.objects.items()
        if model is ResourceStudioVersion
    ]
    assert len(versions) == 1
    assert versions[0].resource_type == "concept_explanation"
    assert result["resourceType"] == "concept_explanation"
    assert run.status == AgentRunStatus.GOVERNING
    assert task.status == AgentTaskStatus.COMPLETED
    assert async_task.status == TaskStatus.COMPLETED

    # Regression: the worker passes agent_run_id=run.id through _generate_and_persist
    # → tool_pool → create_resource_studio_version handler → create_concept_explanation_version.
    # The persisted version must retain the FK back to the AgentRun.
    assert versions[0].agent_run_id == run.id

    events = _events(db)
    assert [event.event_type for event in events] == [
        "turn_started",
        "agent_step_started",
        "agent_step_started",
        "artifact_created",
        "turn_completed",
    ]
    assert [event.seq for event in events] == [1, 2, 3, 4, 5]
    artifact_event = events[3]
    assert artifact_event.payload == {
        "resourceStudioVersionId": str(versions[0].id),
        "resourceType": "concept_explanation",
        "title": versions[0].title,
    }
    assert all(event.visibility == "student" for event in events)


def test_concept_explanation_worker_failure_creates_no_version(monkeypatch: pytest.MonkeyPatch) -> None:
    db = FakeDb()
    session, node = _seed_runtime_graph(db)
    run, task, async_task = create_concept_explanation_run(
        db,  # type: ignore[arg-type]
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        prompt="帮我讲一下遍历",
    )

    def fake_generate(*args, **kwargs):
        return (
            "坏输出",
            {
                "title": "坏输出",
                "summary": "缺少引用时应失败",
                "explanation": "x",
                "key_points": ["x"],
                "mastery_delta": {"tree": 1},
            },
        )

    monkeypatch.setattr(resource_generation, "_generate_content_with_llm", fake_generate)

    with pytest.raises(Exception):
        resource_generation.run_generate_concept_explanation(db, task.id)  # type: ignore[arg-type]

    versions = [
        obj
        for (model, _), obj in db.objects.items()
        if model is ResourceStudioVersion
    ]
    assert versions == []
    assert run.status == AgentRunStatus.FAILED
    assert task.status == AgentTaskStatus.FAILED
    assert async_task.status == TaskStatus.FAILED
    assert [event.event_type for event in _events(db)][-1] == "turn_failed"


def test_cancelled_concept_explanation_worker_creates_no_version() -> None:
    db = FakeDb()
    session, node = _seed_runtime_graph(db)
    run, task, async_task = create_concept_explanation_run(
        db,  # type: ignore[arg-type]
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        prompt="帮我讲一下遍历",
    )
    # Simulate cancellation of run + task + async_task (mirrors cancel_agent_run logic)
    run.status = AgentRunStatus.CANCELLED
    task.status = AgentTaskStatus.CANCELLED
    async_task.status = TaskStatus.CANCELLED

    with pytest.raises(Exception):
        resource_generation.run_generate_concept_explanation(db, task.id)  # type: ignore[arg-type]

    versions = [obj for (model, _), obj in db.objects.items() if model is ResourceStudioVersion]
    assert versions == []
    # Creation wrote turn_started; the cancelled worker must not add steps.
    assert [event.event_type for event in _events(db)] == ["turn_started"]
    # Cancelled status must remain cancelled — not overwritten to failed/completed
    assert run.status == AgentRunStatus.CANCELLED
    assert task.status == AgentTaskStatus.CANCELLED
    assert async_task.status == TaskStatus.CANCELLED


def test_vector_retrieval_stays_inside_allowed_refs() -> None:
    db = FakeDb()
    _session, node = _seed_runtime_graph(db)
    outside_segment = LearningSourceSegment(
        source_type="certified_material",
        source_kind="certified_textbook",
        source_id="CM/outside",
        segment_id="KB/graph/dfs#segment:definition",
        title="图遍历",
        label="图遍历 · 定义",
        module="graph",
        knowledge_node_refs=["KB/graph/dfs"],
        text="图遍历不属于当前节点。",
        char_count=12,
        content_hash="1" * 64,
        source_metadata={},
    )
    outside_segment.id = uuid4()
    db.objects[(LearningSourceSegment, outside_segment.id)] = outside_segment

    citations = retrieve_learning_source_citations(db, node.id, query_text="遍历", top_k=5, allow_one_hop=False)  # type: ignore[arg-type]

    assert citations
    assert {citation.knowledge_node_id for citation in citations} == {"KB/tree_binary_tree/tree_traversal"}


def test_resource_studio_version_feedback_is_version_scoped() -> None:
    db = FakeDb()
    session, node = _seed_runtime_graph(db)
    version = ResourceStudioVersion(
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        resource_type="concept_explanation",
        version=1,
        generation_status="ready",
        governance_status="active",
        title="补充讲解卡",
        content={"title": "补充讲解卡"},
        citations=[],
        generation_source="llm",
        generation_input={},
    )
    version.id = uuid4()
    db.objects[(ResourceStudioVersion, version.id)] = version

    feedback = submit_resource_studio_version_feedback(
        db,  # type: ignore[arg-type]
        session.id,
        node.id,
        "concept_explanation",
        version.id,
        helpfulness="helpful",
        perceived_difficulty="just_right",
        quality_issues=["clear"],
        comment="讲得清楚",
    )

    feedback_rows = [obj for (model, _), obj in db.objects.items() if model is ResourceStudioVersionFeedback]
    assert len(feedback_rows) == 1
    assert feedback.version_id == str(version.id)
    assert feedback.helpfulness == "helpful"


class FakeCeleryRequest:
    """Minimal stand-in for Celery task request in retry-skip tests."""
    def __init__(self, retries: int = 0, max_retries: int = 3) -> None:
        self.retries = retries
        self.max_retries = max_retries


class FakeCeleryRequestWithoutMaxRetries:
    """Celery-like request where max_retries is not exposed on the request object."""
    def __init__(self, retries: int = 0) -> None:
        self.retries = retries


def test_timeout_error_with_retries_remaining_does_not_mark_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    """TimeoutError with retries remaining must NOT mark run/task/async_task as failed."""
    db = FakeDb()
    session, node = _seed_runtime_graph(db)
    run, task, async_task = create_concept_explanation_run(
        db,  # type: ignore[arg-type]
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        prompt="帮我讲一下遍历",
    )

    def fake_generate(*args: object, **kwargs: object) -> object:
        raise TimeoutError("LLM timed out")

    monkeypatch.setattr(resource_generation, "_generate_and_persist", fake_generate)

    celery_request = FakeCeleryRequest(retries=0, max_retries=3)

    with pytest.raises(TimeoutError):
        resource_generation.run_generate_concept_explanation(db, task.id, celery_request=celery_request)  # type: ignore[arg-type]

    assert run.status == AgentRunStatus.RUNNING
    assert task.status == AgentTaskStatus.RUNNING
    assert async_task.status == TaskStatus.RUNNING


def test_timeout_error_without_request_max_retries_uses_configured_retry_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """TimeoutError retry detection must still work when Celery request lacks max_retries."""
    db = FakeDb()
    session, node = _seed_runtime_graph(db)
    run, task, async_task = create_concept_explanation_run(
        db,  # type: ignore[arg-type]
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        prompt="帮我讲一下遍历",
    )

    def fake_generate(*args: object, **kwargs: object) -> object:
        raise TimeoutError("LLM timed out")

    monkeypatch.setattr(resource_generation, "_generate_and_persist", fake_generate)

    with pytest.raises(TimeoutError):
        resource_generation.run_generate_concept_explanation(
            db,
            task.id,
            celery_request=FakeCeleryRequestWithoutMaxRetries(retries=0),
        )  # type: ignore[arg-type]

    assert run.status == AgentRunStatus.RUNNING
    assert task.status == AgentTaskStatus.RUNNING
    assert async_task.status == TaskStatus.RUNNING


def test_non_timeout_exception_with_retries_remaining_marks_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-TimeoutError exception (not in autoretry_for) must mark failed even if retries remain."""
    db = FakeDb()
    session, node = _seed_runtime_graph(db)
    run, task, async_task = create_concept_explanation_run(
        db,  # type: ignore[arg-type]
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        prompt="帮我讲一下遍历",
    )

    def fake_generate(*args: object, **kwargs: object) -> object:
        raise ValueError("unexpected error")

    monkeypatch.setattr(resource_generation, "_generate_and_persist", fake_generate)

    celery_request = FakeCeleryRequest(retries=0, max_retries=3)

    with pytest.raises(ValueError):
        resource_generation.run_generate_concept_explanation(db, task.id, celery_request=celery_request)  # type: ignore[arg-type]

    assert run.status == AgentRunStatus.FAILED
    assert task.status == AgentTaskStatus.FAILED
    assert async_task.status == TaskStatus.FAILED


def test_timeout_error_exhausted_retries_marks_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    """TimeoutError when max retries exhausted must mark run/task/async_task as failed."""
    db = FakeDb()
    session, node = _seed_runtime_graph(db)
    run, task, async_task = create_concept_explanation_run(
        db,  # type: ignore[arg-type]
        learning_session_id=session.id,
        learning_path_node_id=node.id,
        prompt="帮我讲一下遍历",
    )

    def fake_generate(*args: object, **kwargs: object) -> object:
        raise TimeoutError("LLM timed out")

    monkeypatch.setattr(resource_generation, "_generate_and_persist", fake_generate)

    celery_request = FakeCeleryRequest(retries=3, max_retries=3)

    with pytest.raises(TimeoutError):
        resource_generation.run_generate_concept_explanation(db, task.id, celery_request=celery_request)  # type: ignore[arg-type]

    assert run.status == AgentRunStatus.FAILED
    assert task.status == AgentTaskStatus.FAILED
    assert async_task.status == TaskStatus.FAILED


def test_concept_explanation_llm_request_uses_json_object_response_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = FakeDb()
    session, node = _seed_runtime_graph(db)
    calls: list[dict] = []

    class FakeMessage:
        content = (
            '{"title":"讲解卡","content":{"title":"讲解卡","summary":"解释问题",'
            '"explanation":"主体讲解","key_points":["要点一"]}}'
        )

    class FakeChoice:
        message = FakeMessage()

    class FakeResponse:
        choices = [FakeChoice()]

    class FakeCompletions:
        def create(self, **kwargs):
            calls.append(kwargs)
            return FakeResponse()

    class FakeChat:
        completions = FakeCompletions()

    class FakeOpenAI:
        def __init__(self, **_kwargs):
            self.chat = FakeChat()

    monkeypatch.setattr(resource_generation, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(resource_generation.settings, "llm_api_key", "test-key")

    title, content = resource_generation._generate_content_with_llm(  # type: ignore[attr-defined]
        db,  # type: ignore[arg-type]
        session_id=session.id,
        node_id=node.id,
        prompt="保存为卡片",
        source_message=None,
        citations=[],
    )

    assert title == "讲解卡"
    assert content["title"] == "讲解卡"
    assert calls[0]["response_format"] == {"type": "json_object"}
    assert calls[0]["max_tokens"] == 4096


def _events(db: FakeDb) -> list[AgentRunEvent]:
    """Return events in append order (FakeDb preserves insertion order)."""
    return [obj for obj in db.added if isinstance(obj, AgentRunEvent)]
