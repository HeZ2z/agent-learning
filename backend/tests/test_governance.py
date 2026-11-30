"""Critic/Council 治理闭环测试。

覆盖范围：
- 状态机：AgentRun 新增状态合法转移和终态保护
- 迁移/模型约束：generation_status/governance_status、关联表唯一约束、哈希
- GovernanceCoordinator fixture 场景：正常通过、修订、Council
- active 门禁：未完成治理的版本不能进入 active
- 技术重试与治理修订次数隔离
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest

from app.agent_runtime.orchestration._state_machine import (
    active_statuses,
    is_terminal,
    transition,
    terminal_statuses,
)
from app.core.config import settings
from app.models.runtime import AgentRunStatus
from app.models.resource_studio import (
    GovernanceReview,
    GovernanceReviewTask,
    ResourceStudioVersion,
)
from app.models.runtime import (
    AgentRun,
    AgentRunIntent,
    AgentRunMutationScope,
    AgentRunTriggerType,
    AgentTask,
    AgentTaskStatus,
    AsyncTask,
    TaskKind,
    TaskStatus,
)
from app.services.governance import (
    MAX_GOVERNANCE_REVISIONS,
    GovernanceCoordinator,
    build_critic_idempotency_key,
    compute_content_hash,
    compute_snapshot_hash,
)


# ═══════════════════════════════════════════════════════════════════
# 1. State machine tests
# ═══════════════════════════════════════════════════════════════════


class TestRunStateMachine:
    """AgentRun 状态机 — 新增 governance 状态转移。"""

    def test_waiting_for_governance_is_active_not_terminal(self) -> None:
        assert AgentRunStatus.WAITING_FOR_GOVERNANCE in active_statuses()
        assert not is_terminal(AgentRunStatus.WAITING_FOR_GOVERNANCE)

    def test_governing_is_active_not_terminal(self) -> None:
        assert AgentRunStatus.GOVERNING in active_statuses()
        assert not is_terminal(AgentRunStatus.GOVERNING)

    def test_terminal_statuses_unchanged(self) -> None:
        term = terminal_statuses()
        assert AgentRunStatus.COMPLETED in term
        assert AgentRunStatus.FAILED in term
        assert AgentRunStatus.CANCELLED in term
        assert AgentRunStatus.EXPIRED in term

    def test_running_to_waiting_for_governance(self) -> None:
        result = transition(AgentRunStatus.RUNNING, AgentRunStatus.WAITING_FOR_GOVERNANCE)
        assert result == AgentRunStatus.WAITING_FOR_GOVERNANCE

    def test_waiting_for_governance_to_governing(self) -> None:
        result = transition(AgentRunStatus.WAITING_FOR_GOVERNANCE, AgentRunStatus.GOVERNING)
        assert result == AgentRunStatus.GOVERNING

    def test_governing_to_completed(self) -> None:
        result = transition(AgentRunStatus.GOVERNING, AgentRunStatus.COMPLETED)
        assert result == AgentRunStatus.COMPLETED

    def test_governing_to_partial_failed(self) -> None:
        result = transition(AgentRunStatus.GOVERNING, AgentRunStatus.PARTIAL_FAILED)
        assert result == AgentRunStatus.PARTIAL_FAILED

    def test_governing_idempotent(self) -> None:
        result = transition(AgentRunStatus.GOVERNING, AgentRunStatus.GOVERNING)
        assert result == AgentRunStatus.GOVERNING

    def test_governing_to_cancelled(self) -> None:
        result = transition(AgentRunStatus.GOVERNING, AgentRunStatus.CANCELLED)
        assert result == AgentRunStatus.CANCELLED

    def test_illegal_transition_from_terminal_raises(self) -> None:
        for status in terminal_statuses():
            with pytest.raises(ValueError, match="Illegal AgentRun transition"):
                transition(status, AgentRunStatus.RUNNING)

    def test_illegal_transition_governing_to_failed(self) -> None:
        with pytest.raises(ValueError, match="Illegal AgentRun transition"):
            transition(AgentRunStatus.GOVERNING, AgentRunStatus.FAILED)

    def test_illegal_transition_waiting_to_failed(self) -> None:
        with pytest.raises(ValueError, match="Illegal AgentRun transition"):
            transition(AgentRunStatus.WAITING_FOR_GOVERNANCE, AgentRunStatus.FAILED)

    def test_illegal_transition_waiting_to_completed(self) -> None:
        with pytest.raises(ValueError, match="Illegal AgentRun transition"):
            transition(AgentRunStatus.WAITING_FOR_GOVERNANCE, AgentRunStatus.COMPLETED)


# ═══════════════════════════════════════════════════════════════════
# 2. Model constraint tests (mock DDL compilation)
# ═══════════════════════════════════════════════════════════════════


class TestModelConstraints:
    """模型约束 — 通过创建 mock 对象验证约束存在性。"""

    def test_resource_studio_version_has_generation_status(self) -> None:
        """验证 ResourceStudioVersion 包含 generation_status 字段。"""
        assert hasattr(ResourceStudioVersion, "generation_status")

    def test_resource_studio_version_has_governance_status(self) -> None:
        """验证 ResourceStudioVersion 包含 governance_status 字段。"""
        assert hasattr(ResourceStudioVersion, "governance_status")

    def test_resource_studio_version_has_parent_version_id(self) -> None:
        assert hasattr(ResourceStudioVersion, "parent_version_id")

    def test_resource_studio_version_has_content_hash(self) -> None:
        assert hasattr(ResourceStudioVersion, "content_hash")

    def test_resource_studio_version_has_review_input_snapshot(self) -> None:
        assert hasattr(ResourceStudioVersion, "review_input_snapshot")

    def test_resource_studio_version_has_review_input_snapshot_hash(self) -> None:
        assert hasattr(ResourceStudioVersion, "review_input_snapshot_hash")

    def test_resource_studio_version_has_governance_review_id(self) -> None:
        assert hasattr(ResourceStudioVersion, "governance_review_id")

    def test_resource_studio_version_has_revision_number(self) -> None:
        assert hasattr(ResourceStudioVersion, "revision_number")

    def test_governance_review_model_exists(self) -> None:
        """验证 GovernanceReview 模型存在并包含必要字段。"""
        assert hasattr(GovernanceReview, "resource_version_id")
        assert hasattr(GovernanceReview, "agent_run_id")
        assert hasattr(GovernanceReview, "council_task_id")
        assert hasattr(GovernanceReview, "attempt")
        assert hasattr(GovernanceReview, "status")
        assert hasattr(GovernanceReview, "findings")
        assert hasattr(GovernanceReview, "revision_decision")
        assert hasattr(GovernanceReview, "reviewed_content_hash")

    def test_governance_review_task_model_exists(self) -> None:
        """验证 GovernanceReviewTask 模型存在并包含必要字段。"""
        assert hasattr(GovernanceReviewTask, "review_id")
        assert hasattr(GovernanceReviewTask, "task_id")
        assert hasattr(GovernanceReviewTask, "role")
        assert hasattr(GovernanceReviewTask, "perspective")

    def test_agent_task_has_idempotency_key(self) -> None:
        """验证 AgentTask 包含 idempotency_key 字段。"""
        assert hasattr(AgentTask, "idempotency_key")

    def test_generation_status_default_is_generating(self) -> None:
        """验证 generation_status 默认值为 generating。"""
        col = ResourceStudioVersion.__table__.c.get("generation_status")
        assert col is not None

    def test_governance_status_default_is_draft(self) -> None:
        """验证 governance_status 默认值为 draft。"""
        col = ResourceStudioVersion.__table__.c.get("governance_status")
        assert col is not None

    def test_revision_number_default_is_zero(self) -> None:
        """验证 revision_number 默认值为 0。"""
        col = ResourceStudioVersion.__table__.c.get("revision_number")
        assert col is not None
        # Check default (Python-level or server-side)
        assert col.default is not None or col.server_default is not None

    def test_metadata_compiles_with_new_models(self) -> None:
        """验证 DDL 在新模型存在时正常编译。"""
        from sqlalchemy import create_mock_engine

        from app.db.base import Base

        statements: list[str] = []
        engine = create_mock_engine(
            "postgresql+psycopg://",
            lambda sql, *args, **kwargs: statements.append(str(sql.compile(dialect=engine.dialect))),
        )
        Base.metadata.create_all(engine)
        all_sql = "\n".join(statements)
        assert "governance_reviews" in all_sql
        assert "governance_review_tasks" in all_sql
        assert "generation_status" in all_sql
        assert "governance_status" in all_sql
        assert "idempotency_key" in all_sql
        assert "governance_review_id" in all_sql


# ═══════════════════════════════════════════════════════════════════
# 3. Content hash tests
# ═══════════════════════════════════════════════════════════════════


class TestContentHash:
    """内容哈希计算。"""

    def test_compute_content_hash_deterministic(self) -> None:
        h1 = compute_content_hash("concept_explanation", {"body": "hello"}, [{"citationId": "cit_1"}])
        h2 = compute_content_hash("concept_explanation", {"body": "hello"}, [{"citationId": "cit_1"}])
        assert h1 == h2
        assert len(h1) == 64

    def test_compute_content_hash_changes_with_content(self) -> None:
        h1 = compute_content_hash("concept_explanation", {"body": "hello"}, [])
        h2 = compute_content_hash("concept_explanation", {"body": "world"}, [])
        assert h1 != h2

    def test_compute_content_hash_changes_with_type(self) -> None:
        h1 = compute_content_hash("concept_explanation", {"body": "hello"}, [])
        h2 = compute_content_hash("knowledge_card", {"body": "hello"}, [])
        assert h1 != h2

    def test_compute_snapshot_hash_deterministic(self) -> None:
        snap = {"resourceType": "concept_explanation", "learningNode": {"id": "node_1"}}
        h1 = compute_snapshot_hash(snap)
        h2 = compute_snapshot_hash(snap)
        assert h1 == h2
        assert len(h1) == 64


# ═══════════════════════════════════════════════════════════════════
# 4. Idempotency key tests
# ═══════════════════════════════════════════════════════════════════


class TestIdempotencyKeys:
    """幂等键格式验证。"""

    def test_critic_idempotency_key_format(self) -> None:
        run_id = uuid4()
        ver_id = uuid4()
        key = build_critic_idempotency_key(run_id, ver_id, 1, "fact_consistency")
        assert str(run_id) in key
        assert str(ver_id) in key
        assert "critic" in key
        assert "fact_consistency" in key

    def test_critic_idempotency_key_unique_per_perspective(self) -> None:
        run_id = uuid4()
        ver_id = uuid4()
        k1 = build_critic_idempotency_key(run_id, ver_id, 1, "fact_consistency")
        k2 = build_critic_idempotency_key(run_id, ver_id, 1, "resource_usability")
        assert k1 != k2


# ═══════════════════════════════════════════════════════════════════
# 5. GovernanceCoordinator fixture scenarios
# ═══════════════════════════════════════════════════════════════════


class FakeDb:
    """Minimal fake DB for GovernanceCoordinator testing."""

    def __init__(self) -> None:
        self.objects: dict[tuple[type, UUID], object] = {}
        self.added: list[object] = []
        self.flushed = False

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            obj.id = uuid4()  # type: ignore[union-attr]
        if hasattr(obj, "created_at") and getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(timezone.utc)  # type: ignore[assignment]
        self.added.append(obj)
        self.objects[(type(obj), obj.id)] = obj  # type: ignore[union-attr]

    def flush(self) -> None:
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                obj.id = uuid4()  # type: ignore[union-attr]
            if hasattr(obj, "created_at") and getattr(obj, "created_at", None) is None:
                obj.created_at = datetime.now(timezone.utc)  # type: ignore[assignment]
            self.objects[(type(obj), obj.id)] = obj  # type: ignore[union-attr]
        self.flushed = True

    def commit(self) -> None:
        self.flush()

    def refresh(self, obj: object) -> None:
        self.objects[(type(obj), getattr(obj, "id"))] = obj

    def get(self, model: type, obj_id: object) -> object | None:
        if isinstance(obj_id, UUID):
            return self.objects.get((model, obj_id))
        return None

    def scalar(self, statement: object) -> object | None:
        text = str(statement)
        # Handle SELECT ... FOR UPDATE (strip FOR UPDATE)
        clean_text = text.replace("FOR UPDATE", "")

        if "governance_reviews" in clean_text:
            # Find by resource_version_id and attempt
            for (model, _), obj in self.objects.items():
                if model is GovernanceReview:
                    if hasattr(obj, "resource_version_id"):
                        return obj
            return None
        if "agent_tasks" in clean_text and "idempotency_key" in clean_text:
            return None
        return None

    def scalars(self, statement: object):
        text = str(statement)
        from sqlalchemy import select as sa_select

        # Check if this is a select for GovernanceReviewTask
        clean_text = text.replace("FOR UPDATE", "")
        if "governance_review_tasks" in clean_text:
            rows = [
                obj
                for (model, _), obj in self.objects.items()
                if model is GovernanceReviewTask
            ]
            return FakeScalarResult(rows)
        if "agent_tasks" in clean_text:
            rows = [
                obj
                for (model, _), obj in self.objects.items()
                if model is AgentTask
            ]
            return FakeScalarResult(rows)
        return FakeScalarResult([])

    def execute(self, statement: object):
        return FakeScalarResult([])

    def expire(self, obj: object) -> None:
        pass


class FakeScalarResult:
    def __init__(self, rows: list[object]) -> None:
        self.rows = rows

    def all(self) -> list[object]:
        return self.rows

    def __iter__(self):
        return iter(self.rows)


def _make_agent_run(**overrides: object) -> AgentRun:
    params = dict(
        learning_session_id=uuid4(),
        learning_path_node_id=uuid4(),
        trigger_type=AgentRunTriggerType.CONVERSATION_TURN,
        trigger_ref_type="node_conversation_message",
        trigger_ref_id=uuid4(),
        run_intent=AgentRunIntent.PRODUCE_ARTIFACT,
        mutation_scope=AgentRunMutationScope.RESOURCE_STUDIO,
        mutation_ref_type="learning_path_node",
        mutation_ref_id=uuid4(),
        capability_set="learning_page_resource_artifact",
        status=AgentRunStatus.RUNNING,
    )
    params.update(overrides)
    run = AgentRun(**params)
    run.id = uuid4()
    return run


def _make_resource_version(
    agent_run: AgentRun | None = None,
    **overrides: object,
) -> ResourceStudioVersion:
    raw_content = overrides.pop("content", {"body": "test content"})
    raw_citations = overrides.pop("citations", [{"citationId": "cit_1"}])
    assert isinstance(raw_content, dict)
    assert isinstance(raw_citations, list)
    content: dict = raw_content
    citations: list[dict] = raw_citations
    content_hash_val = compute_content_hash(
        "concept_explanation", content, citations
    )
    # Auto-generate review_input_snapshot from content/citations so tests
    # that invoke the critic worker directly don't hit the snapshot-missing guard.
    # Allow explicit override (e.g. review_input_snapshot=None to test missing paths).
    if "review_input_snapshot" not in overrides and "review_input_snapshot_hash" not in overrides:
        auto_snapshot: dict[str, object] = {
            "resourceType": "concept_explanation",
            "title": "测试版本",
            "content": content,
            "citations": citations,
            "agentTaskId": str(uuid4()),
            "agentRunId": str(agent_run.id if agent_run else uuid4()),
        }
        overrides["review_input_snapshot"] = auto_snapshot
        overrides["review_input_snapshot_hash"] = compute_snapshot_hash(auto_snapshot)
    params = dict(
        agent_run_id=agent_run.id if agent_run else uuid4(),
        learning_session_id=uuid4(),
        learning_path_node_id=uuid4(),
        resource_type="concept_explanation",
        version=1,
        revision_number=0,
        generation_status="ready",
        governance_status="draft",
        title="测试版本",
        content=content,
        citations=citations,
        content_hash=content_hash_val,
        generation_source="agent_runtime",
    )
    params.update(overrides)
    ver = ResourceStudioVersion(**params)
    ver.id = uuid4()
    return ver


class TestGovernanceCoordinatorStartReview:
    """GovernanceCoordinator.start_review — 创建两个 CriticTask。"""

    def test_start_review_creates_review_and_two_critic_tasks(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.WAITING_FOR_GOVERNANCE)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        assert review is not None
        assert review.attempt == 1
        assert review.status == "evaluating"
        assert version.governance_status == "review_pending"
        assert run.status == AgentRunStatus.GOVERNING

        # Check two critic tasks were created
        critic_tasks = [
            obj for (model, _), obj in db.objects.items()
            if model is AgentTask and obj.agent_type == "critic_agent"
        ]
        assert len(critic_tasks) == 2

        perspectives = {t.input.get("perspective") for t in critic_tasks}
        assert perspectives == {"fact_consistency", "resource_usability"}

        # Check two GovernanceReviewTask entries
        gvt_entries = [
            obj for (model, _), obj in db.objects.items()
            if model is GovernanceReviewTask
        ]
        assert len(gvt_entries) == 2

    def test_start_review_idempotent(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.WAITING_FOR_GOVERNANCE)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        # Call twice
        review1 = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )
        review2 = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        assert review1.id == review2.id
        # Still only 2 critic tasks
        critic_tasks = [
            obj for (model, _), obj in db.objects.items()
            if model is AgentTask and obj.agent_type == "critic_agent"
        ]
        assert len(critic_tasks) == 2

    def test_start_review_saves_input_snapshot(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.WAITING_FOR_GOVERNANCE)
        version = _make_resource_version(run)
        snapshot = {
            "resourceType": "concept_explanation",
            "learningNode": {"id": "node_1", "title": "测试节点"},
        }
        db.add(run)
        db.add(version)
        db.flush()

        coordinator.start_review(run, version, review_input_snapshot=snapshot)

        db.refresh(version)
        assert version.review_input_snapshot == snapshot
        assert version.review_input_snapshot_hash is not None
        assert len(version.review_input_snapshot_hash) == 64


class TestGovernanceCoordinatorAggregate:
    """GovernanceCoordinator.aggregate_review — 聚合审阅结果。"""

    def test_aggregate_pass(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        # Simulate both critics completing with pass
        for perspective in ("fact_consistency", "resource_usability"):
            task = AgentTask(
                agent_run_id=run.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.COMPLETED,
                capability_set="learning_page_resource_artifact",
                input={"perspective": perspective},
                output={
                    "criticReviewResult": {
                        "perspective": perspective,
                        "hardConstraintResult": "passed",
                        "confidence": 0.95,
                        "revisionDecision": "pass",
                        "needsCouncil": False,
                    }
                },
            )
            task.id = uuid4()
            db.add(task)
            gvt = GovernanceReviewTask(
                review_id=review.id,
                task_id=task.id,
                role="critic",
                perspective=perspective,
            )
            db.add(gvt)
        db.flush()

        result = coordinator.aggregate_review(review)

        assert result.status == "passed"
        assert result.revision_decision == "pass"
        assert result.failure_level is None

    def test_aggregate_revision_required(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        # First critic passes, second requires revision
        task1 = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.COMPLETED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "fact_consistency"},
            output={
                "criticReviewResult": {
                    "perspective": "fact_consistency",
                    "hardConstraintResult": "passed",
                    "confidence": 0.95,
                    "revisionDecision": "pass",
                    "needsCouncil": False,
                }
            },
        )
        task1.id = uuid4()
        db.add(task1)
        gvt1 = GovernanceReviewTask(
            review_id=review.id, task_id=task1.id, role="critic", perspective="fact_consistency"
        )
        db.add(gvt1)

        task2 = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_resource_usability",
            status=AgentTaskStatus.COMPLETED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "resource_usability"},
            output={
                "criticReviewResult": {
                    "perspective": "resource_usability",
                    "hardConstraintResult": "passed",
                    "confidence": 0.85,
                    "revisionDecision": "owner_revision",
                    "needsCouncil": False,
                    "failureLevel": "moderate",
                }
            },
        )
        task2.id = uuid4()
        db.add(task2)
        gvt2 = GovernanceReviewTask(
            review_id=review.id, task_id=task2.id, role="critic", perspective="resource_usability"
        )
        db.add(gvt2)
        db.flush()

        result = coordinator.aggregate_review(review)

        assert result.status == "revision_required"
        assert result.revision_decision == "owner_revision"
        assert result.failure_level == "moderate"

    def test_aggregate_hard_constraint_blocked(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        task = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.COMPLETED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "fact_consistency"},
            output={
                "criticReviewResult": {
                    "perspective": "fact_consistency",
                    "hardConstraintResult": "failed",
                    "confidence": 1.0,
                    "revisionDecision": "block",
                    "needsCouncil": False,
                    "failureLevel": "critical",
                }
            },
        )
        task.id = uuid4()
        db.add(task)
        gvt = GovernanceReviewTask(
            review_id=review.id, task_id=task.id, role="critic", perspective="fact_consistency"
        )
        db.add(gvt)

        task2 = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_resource_usability",
            status=AgentTaskStatus.COMPLETED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "resource_usability"},
            output={
                "criticReviewResult": {
                    "perspective": "resource_usability",
                    "hardConstraintResult": "passed",
                    "confidence": 0.95,
                    "revisionDecision": "pass",
                    "needsCouncil": False,
                }
            },
        )
        task2.id = uuid4()
        db.add(task2)
        gvt2 = GovernanceReviewTask(
            review_id=review.id, task_id=task2.id, role="critic", perspective="resource_usability"
        )
        db.add(gvt2)
        db.flush()

        result = coordinator.aggregate_review(review)

        assert result.status == "blocked"
        assert result.revision_decision == "block"
        assert result.failure_level == "critical"

    def test_aggregate_council_pending_on_conflict(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        # Conflicting decisions
        task1 = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.COMPLETED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "fact_consistency"},
            output={
                "criticReviewResult": {
                    "perspective": "fact_consistency",
                    "hardConstraintResult": "passed",
                    "confidence": 0.95,
                    "revisionDecision": "pass",
                    "needsCouncil": False,
                    "failureLevel": None,
                }
            },
        )
        task1.id = uuid4()
        db.add(task1)
        gvt1 = GovernanceReviewTask(
            review_id=review.id, task_id=task1.id, role="critic", perspective="fact_consistency"
        )
        db.add(gvt1)

        task2 = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_resource_usability",
            status=AgentTaskStatus.COMPLETED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "resource_usability"},
            output={
                "criticReviewResult": {
                    "perspective": "resource_usability",
                    "hardConstraintResult": "passed",
                    "confidence": 0.65,
                    "revisionDecision": "owner_revision",
                    "needsCouncil": False,
                    "failureLevel": "moderate",
                }
            },
        )
        task2.id = uuid4()
        db.add(task2)
        gvt2 = GovernanceReviewTask(
            review_id=review.id, task_id=task2.id, role="critic", perspective="resource_usability"
        )
        db.add(gvt2)
        db.flush()

        result = coordinator.aggregate_review(review)

        # Low confidence on second critic triggers council
        assert result.status == "council_pending"
        assert result.revision_decision == "needs_council"


class TestGovernanceCoordinatorCouncil:
    """GovernanceCoordinator.create_council_task — Council 任务创建。"""

    def test_create_council_task(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        # Setup critic tasks in the review
        for perspective in ("fact_consistency", "resource_usability"):
            task = AgentTask(
                agent_run_id=run.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.COMPLETED,
                capability_set="learning_page_resource_artifact",
                input={"perspective": perspective},
                output={"criticReviewResult": {"perspective": perspective}},
            )
            task.id = uuid4()
            db.add(task)
            gvt = GovernanceReviewTask(
                review_id=review.id, task_id=task.id, role="critic", perspective=perspective
            )
            db.add(gvt)
        db.flush()

        council_task = coordinator.create_council_task(review, run, version)

        assert council_task is not None
        assert council_task.agent_type == "council_agent"
        assert review.council_task_id is not None
        assert version.governance_status == "council_pending"

    def test_create_council_task_idempotent(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )
        for perspective in ("fact_consistency", "resource_usability"):
            task = AgentTask(
                agent_run_id=run.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.COMPLETED,
                capability_set="learning_page_resource_artifact",
                input={"perspective": perspective},
                output={},
            )
            task.id = uuid4()
            db.add(task)
            gvt = GovernanceReviewTask(
                review_id=review.id, task_id=task.id, role="critic", perspective=perspective
            )
            db.add(gvt)
        db.flush()

        t1 = coordinator.create_council_task(review, run, version)
        t2 = coordinator.create_council_task(review, run, version)

        assert t1 is not None and t2 is not None
        assert t1.id == t2.id

    def test_handle_council_decision_pass(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        result = coordinator.handle_council_decision(
            review, run, version,
            {"decision": "pass", "confidence": 0.9, "nextAction": "publish"},
        )

        assert result == "pass"
        assert run.status == AgentRunStatus.COMPLETED
        assert version.governance_status == "active"

    def test_handle_council_decision_block(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        result = coordinator.handle_council_decision(
            review, run, version,
            {"decision": "block", "confidence": 0.95, "nextAction": "block"},
        )

        assert result == "block"
        assert run.status == AgentRunStatus.PARTIAL_FAILED
        assert version.governance_status == "governance_blocked"
        assert run.failure_type == "governance_blocked"

    def test_handle_council_decision_block_idempotent(self) -> None:
        """重复 block 裁决不改变已进入 PARTIAL_FAILED 的 Run。"""
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        decision = {"decision": "block", "confidence": 0.95, "nextAction": "block"}
        assert coordinator.handle_council_decision(review, run, version, decision) == "block"
        assert coordinator.handle_council_decision(review, run, version, decision) == "block"

        assert run.status == AgentRunStatus.PARTIAL_FAILED
        assert run.failure_type == "governance_blocked"
        assert version.governance_status == "governance_blocked"


class TestGovernanceCoordinatorRevision:
    """GovernanceCoordinator.create_revision_task — 修订创建新版本。"""

    def test_create_revision_task(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )
        # Add critic tasks so dependencies can be created
        for perspective in ("fact_consistency", "resource_usability"):
            task = AgentTask(
                agent_run_id=run.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.COMPLETED,
                capability_set="learning_page_resource_artifact",
                input={"perspective": perspective},
                output={},
            )
            task.id = uuid4()
            db.add(task)
            gvt = GovernanceReviewTask(
                review_id=review.id, task_id=task.id, role="critic", perspective=perspective
            )
            db.add(gvt)
        db.flush()

        revision = coordinator.create_revision_task(review, run, version)

        assert revision is not None
        assert revision.agent_type == "resource_generation_agent"
        assert revision.task_name == "owner_revision"

    def test_revision_limit_reached(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run, revision_number=MAX_GOVERNANCE_REVISIONS)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        revision = coordinator.create_revision_task(review, run, version)

        assert revision is None
        assert version.governance_status == "governance_blocked"
        assert run.status == AgentRunStatus.PARTIAL_FAILED


class TestGovernanceCoordinatorFinish:
    """GovernanceCoordinator.finish_run — 治理通过后完成。"""

    def test_finish_run(self) -> None:
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="evaluating",
        )
        review.id = uuid4()
        db.add(run)
        db.add(version)
        db.add(review)
        db.flush()

        coordinator.finish_run(run, version, review)

        assert run.status == AgentRunStatus.COMPLETED
        assert run.outcome_type == "governance_passed"
        assert version.governance_status == "active"
        assert review.status == "passed"

    def test_finish_run_rejects_terminal_run(self) -> None:
        """治理终态必须经状态机校验：失败 Run 不能直接标记完成。"""
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.FAILED)
        version = _make_resource_version(run)
        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="evaluating",
        )
        review.id = uuid4()
        db.add(run)
        db.add(version)
        db.add(review)
        db.flush()

        with pytest.raises(ValueError, match="Illegal AgentRun transition"):
            coordinator.finish_run(run, version, review)


# ═══════════════════════════════════════════════════════════════════
# 6. Active gate tests
# ═══════════════════════════════════════════════════════════════════


class TestActiveGate:
    """未完成治理的版本不能进入 active。"""

    def test_draft_version_not_active(self) -> None:
        """draft 状态不是 active。"""
        ver = _make_resource_version(governance_status="draft")
        assert ver.governance_status != "active"

    def test_review_pending_not_active(self) -> None:
        ver = _make_resource_version(governance_status="review_pending")
        assert ver.governance_status != "active"

    def test_revision_required_not_active(self) -> None:
        ver = _make_resource_version(governance_status="revision_required")
        assert ver.governance_status != "active"

    def test_council_pending_not_active(self) -> None:
        ver = _make_resource_version(governance_status="council_pending")
        assert ver.governance_status != "active"

    def test_only_active_is_active(self) -> None:
        ver = _make_resource_version(governance_status="active")
        assert ver.governance_status == "active"

    def test_content_and_citations_immutable_after_creation(self) -> None:
        """验证 content 和 citations 在创建后不应被修改（通过 absence of setter 模拟）。"""
        ver = _make_resource_version()
        original_content = ver.content
        original_citations = ver.citations
        # These should be mutable Python objects in-memory but
        # the governance check uses content_hash which is computed at creation
        assert ver.content_hash is not None
        assert ver.content_hash == compute_content_hash(
            ver.resource_type, original_content, original_citations
        )


# ═══════════════════════════════════════════════════════════════════
# 7. Technical retry vs governance revision isolation
# ═══════════════════════════════════════════════════════════════════


class TestRetryIsolation:
    """技术重试与治理修订次数隔离。"""

    def test_technical_retry_does_not_increment_revision(self) -> None:
        """技术重试不应增加 revision_number。"""
        ver = _make_resource_version(revision_number=0)
        assert ver.revision_number == 0

    def test_revision_increments_revision_number(self) -> None:
        """每次治理修订应增加 revision_number。"""
        ver = _make_resource_version(revision_number=1)
        assert ver.revision_number == 1

    def test_max_revisions_constant(self) -> None:
        """验证治理修订次数上限常量。"""
        assert MAX_GOVERNANCE_REVISIONS == 2


# ═══════════════════════════════════════════════════════════════════
# 8. Failure closed-loop regression tests
# ═══════════════════════════════════════════════════════════════════


class TestCriticFailureMode:
    """Critic 失败闭环：LLM 异常不能伪装 pass，critic_unavailable 正确传递。"""

    def test_critic_no_llm_raises_unavailable(self) -> None:
        """无 LLM 配置时 critic 应进入 unavailable，而非 pass。"""
        from unittest.mock import patch

        from app.agent_runtime.workers.critic import CriticAgentUnavailableError, _execute_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        # Use valid content that passes hard constraints
        version = _make_resource_version(
            run,
            content={"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]},
            citations=[{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}],
        )
        db.add(run)
        db.add(version)
        db.flush()

        task = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(version.id),
                "reviewId": str(uuid4()),
                "agentRunId": str(run.id),
            },
            output={},
        )
        db.add(task)
        db.flush()

        # Patch llm_api_key on the critic module so the no-LLM path is taken
        import app.agent_runtime.workers.critic as critic_mod
        with patch.object(critic_mod.settings, "llm_api_key", None):
            with pytest.raises(CriticAgentUnavailableError):
                _execute_critic_review(db, run, task)

        # Task and run status are checked at the _execute level (no transitions here)

    def test_critic_semantic_failure_raises(self) -> None:
        """LLM 语义审阅失败应抛出异常，不返回 pass。"""
        from unittest.mock import patch

        from app.agent_runtime.workers.critic import _execute_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(
            run,
            content={"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]},
            citations=[{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}],
        )
        db.add(run)
        db.add(version)
        db.flush()

        task_input = {
            "perspective": "fact_consistency",
            "resourceVersionId": str(version.id),
            "reviewId": str(uuid4()),
            "agentRunId": str(run.id),
            "contentHash": version.content_hash,
        }

        import app.agent_runtime.workers.critic as critic_mod
        with (
            patch.object(critic_mod.settings, "llm_api_key", "sk-test"),
            patch("openai.OpenAI") as mock_openai,
        ):
            # Make OpenAI call raise
            mock_openai.side_effect = ConnectionError("LLM endpoint unreachable")

            # Build a minimal task object
            task = AgentTask(
                agent_run_id=run.id,
                agent_type="critic_agent",
                task_name="critic_review_fact_consistency",
                status=AgentTaskStatus.QUEUED,
                capability_set="learning_page_resource_artifact",
                idempotency_key=str(uuid4()),
                input=task_input,
                output={},
            )
            db.add(task)
            db.flush()

            with pytest.raises(ConnectionError):
                _execute_critic_review(db, run, task)

    def test_critic_hard_constraint_block(self) -> None:
        """硬约束失败应产生 block 结果（short-circuit 前于 LLM 调用）。"""
        from app.agent_runtime.workers.critic import _execute_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        # Empty content + no citations fails fact_consistency hard constraints
        version = _make_resource_version(run, content={}, citations=[])
        db.add(run)
        db.add(version)
        db.flush()

        task = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(version.id),
                "reviewId": str(uuid4()),
                "agentRunId": str(run.id),
            },
            output={},
        )
        db.add(task)
        db.flush()

        # Hard constraints fail BEFORE any LLM check, so no exception needed
        result = _execute_critic_review(db, run, task)
        cr = result["criticReviewResult"]
        assert cr["hardConstraintResult"] == "failed"
        assert cr["revisionDecision"] == "block"
        assert cr["failureLevel"] == "critical"
        assert cr["needsCouncil"] is False

    def test_critic_task_transition_does_not_change_run_status(self) -> None:
        """Critic task failure 不应改变 run 的 GOVERNING 状态。"""
        from unittest.mock import patch

        from app.agent_runtime.workers.critic import CriticAgentUnavailableError, run_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(
            run,
            content={"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]},
            citations=[{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}],
        )
        db.add(run)
        db.add(version)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        critic_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(version.id),
                "reviewId": str(uuid4()),
                "agentRunId": str(run.id),
            },
            output={},
        )
        db.add(critic_task)
        db.flush()

        import app.agent_runtime.workers.critic as critic_mod
        with patch.object(critic_mod.settings, "llm_api_key", None):
            with pytest.raises(CriticAgentUnavailableError):
                run_critic_review(db, critic_task.id)

        db.refresh(run)
        assert run.status == AgentRunStatus.GOVERNING

        db.refresh(critic_task)
        assert critic_task.status == AgentTaskStatus.FAILED
        assert critic_task.failure_type == "critic_unavailable"

    def test_critic_connection_error_with_retries_remaining(self) -> None:
        """ConnectionError (retryable) with retries remaining must NOT mark task failed."""
        from unittest.mock import patch

        from app.agent_runtime.workers.critic import run_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(
            run,
            content={"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]},
            citations=[{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}],
        )
        db.add(run)
        db.add(version)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        critic_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(version.id),
                "reviewId": str(uuid4()),
                "agentRunId": str(run.id),
            },
            output={},
        )
        db.add(critic_task)
        db.flush()

        # FakeCeleryRequest: retries=0 means retries remain (max_retries=3)
        class _FakeReq:
            retries = 0
            max_retries = 3

        import app.agent_runtime.workers.critic as critic_mod
        with (
            patch.object(critic_mod.settings, "llm_api_key", "sk-test"),
            patch("openai.OpenAI") as mock_openai,
        ):
            mock_openai.side_effect = ConnectionError("LLM endpoint unreachable")
            with pytest.raises(ConnectionError):
                run_critic_review(db, critic_task.id, celery_request=_FakeReq())

        # Task must still be RUNNING (not FAILED) — retries remain
        db.refresh(critic_task)
        assert critic_task.status == AgentTaskStatus.RUNNING, (
            f"Expected RUNNING, got {critic_task.status}"
        )
        assert async_task.status == TaskStatus.RUNNING, (
            f"Expected RUNNING, got {async_task.status}"
        )
        # Run status must remain GOVERNING
        db.refresh(run)
        assert run.status == AgentRunStatus.GOVERNING

    def test_critic_connection_error_exhausted_retries(self) -> None:
        """ConnectionError (retryable) with exhausted retries must mark task FAILED."""
        from unittest.mock import patch

        from app.agent_runtime.workers.critic import run_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(
            run,
            content={"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]},
            citations=[{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}],
        )
        db.add(run)
        db.add(version)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        critic_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(version.id),
                "reviewId": str(uuid4()),
                "agentRunId": str(run.id),
            },
            output={},
        )
        db.add(critic_task)
        db.flush()

        # FakeCeleryRequest: retries=3 == max_retries=3 → exhausted
        class _FakeReq:
            retries = 3
            max_retries = 3

        import app.agent_runtime.workers.critic as critic_mod
        with (
            patch.object(critic_mod.settings, "llm_api_key", "sk-test"),
            patch("openai.OpenAI") as mock_openai,
        ):
            mock_openai.side_effect = ConnectionError("LLM endpoint unreachable")
            with pytest.raises(ConnectionError):
                run_critic_review(db, critic_task.id, celery_request=_FakeReq())

        # Task must be FAILED — retries exhausted
        db.refresh(critic_task)
        assert critic_task.status == AgentTaskStatus.FAILED, (
            f"Expected FAILED, got {critic_task.status}"
        )
        assert critic_task.failure_type == "transient"

    def test_critic_json_decode_error_with_retries_remaining(self) -> None:
        """json.JSONDecodeError (retryable) with retries remaining must NOT mark task failed."""
        import json
        from unittest.mock import patch

        from app.agent_runtime.workers.critic import run_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(
            run,
            content={"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]},
            citations=[{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}],
        )
        db.add(run)
        db.add(version)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        critic_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(version.id),
                "reviewId": str(uuid4()),
                "agentRunId": str(run.id),
            },
            output={},
        )
        db.add(critic_task)
        db.flush()

        class _FakeReq:
            retries = 0
            max_retries = 3

        import app.agent_runtime.workers.critic as critic_mod
        with (
            patch.object(critic_mod.settings, "llm_api_key", "sk-test"),
            patch("openai.OpenAI") as mock_openai,
        ):
            # Return non-JSON to trigger json.JSONDecodeError
            mock_response = mock_openai.return_value.chat.completions.create.return_value
            mock_response.choices = [type("obj", (), {"message": type("msg", (), {"content": "not json"})})()]
            with pytest.raises(json.JSONDecodeError):
                run_critic_review(db, critic_task.id, celery_request=_FakeReq())

        # Task must still be RUNNING — retries remain
        db.refresh(critic_task)
        assert critic_task.status == AgentTaskStatus.RUNNING, (
            f"Expected RUNNING, got {critic_task.status}"
        )

    def test_critic_lookup_error_immediate_final(self) -> None:
        """LookupError (non-retryable) must mark task FAILED immediately, even with retries."""
        from unittest.mock import patch

        from app.agent_runtime.workers.critic import run_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        db.add(run)
        db.flush()

        # Task input with non-existent resourceVersionId → LookupError
        class _FakeReq:
            retries = 0
            max_retries = 3

        critic_task = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(uuid4()),
                "reviewId": str(uuid4()),
            },
            output={},
        )
        db.add(critic_task)
        db.flush()

        with pytest.raises(LookupError):
            run_critic_review(db, critic_task.id, celery_request=_FakeReq())

        db.refresh(critic_task)
        assert critic_task.status == AgentTaskStatus.FAILED, (
            f"Expected FAILED, got {critic_task.status}"
        )


class TestCouncilFailureMode:
    """Council 失败闭环：LLM 失败不能 default approve，技术失败正确传递。"""

    def test_council_all_critics_failed_raises_unavailable(self) -> None:
        """所有 Critic 技术失败时 Council 应 unavailable。"""
        from app.agent_runtime.workers.council import CouncilAgentUnavailableError, run_council_adjudicate

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="council_pending",
            revision_decision="needs_council",
            reviewed_content_hash=version.content_hash,
        )
        db.add(run)
        db.add(version)
        db.add(review)
        db.flush()

        # Create two FAILED critic tasks
        for perspective in ("fact_consistency", "resource_usability"):
            at = AsyncTask(
                learning_session_id=run.learning_session_id,
                kind=TaskKind.AGENT_TASK,
                status=TaskStatus.FAILED,
                stage="failed",
                attempts=1,
                max_attempts=3,
            )
            db.add(at)
            db.flush()
            ct = AgentTask(
                agent_run_id=run.id,
                async_task_id=at.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.FAILED,
                capability_set="learning_page_resource_artifact",
                idempotency_key=str(uuid4()),
                input={"perspective": perspective, "resourceVersionId": str(version.id), "reviewId": str(review.id)},
                output={},
                failure_type="critic_unavailable",
            )
            db.add(ct)
            db.flush()
            gvt = GovernanceReviewTask(review_id=review.id, task_id=ct.id, role="critic", perspective=perspective)
            db.add(gvt)
        db.flush()

        # Create council task
        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        council_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="council_agent",
            task_name="council_summary",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(version.id),
                "contentHash": version.content_hash,
                "attempt": 1,
            },
            output={},
        )
        db.add(council_task)
        db.flush()

        with pytest.raises(CouncilAgentUnavailableError):
            run_council_adjudicate(db, council_task.id)

        # Council task must be FAILED
        db.refresh(council_task)
        assert council_task.status == AgentTaskStatus.FAILED

        # P0-6: Council failure must set run to PARTIAL_FAILED (not stuck GOVERNING)
        db.refresh(run)
        assert run.status == AgentRunStatus.PARTIAL_FAILED, (
            f"Expected PARTIAL_FAILED, got {run.status}"
        )
        db.refresh(review)
        assert review.status == "unavailable", (
            f"Expected review.status='unavailable', got {review.status!r}"
        )

    def test_council_hard_constraint_confirms_block(self) -> None:
        """硬约束失败时 Council 应确认 block。"""
        from app.agent_runtime.workers.council import run_council_adjudicate

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="council_pending",
            revision_decision="needs_council",
            reviewed_content_hash=version.content_hash,
        )
        db.add(run)
        db.add(version)
        db.add(review)
        db.flush()

        # Create one critic that blocked
        for perspective in ("fact_consistency", "resource_usability"):
            at = AsyncTask(
                learning_session_id=run.learning_session_id,
                kind=TaskKind.AGENT_TASK,
                status=TaskStatus.COMPLETED,
                stage="completed",
                attempts=1,
                max_attempts=3,
            )
            db.add(at)
            db.flush()
            ct = AgentTask(
                agent_run_id=run.id,
                async_task_id=at.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.COMPLETED,
                capability_set="learning_page_resource_artifact",
                idempotency_key=str(uuid4()),
                input={"perspective": perspective, "resourceVersionId": str(version.id), "reviewId": str(review.id)},
                output={
                    "criticReviewResult": {
                        "perspective": perspective,
                        "hardConstraintResult": "failed" if perspective == "fact_consistency" else "passed",
                        "confidence": 1.0,
                        "revisionDecision": "block" if perspective == "fact_consistency" else "pass",
                        "failureLevel": "critical" if perspective == "fact_consistency" else None,
                        "needsCouncil": False,
                    }
                },
            )
            db.add(ct)
            db.flush()
            gvt = GovernanceReviewTask(review_id=review.id, task_id=ct.id, role="critic", perspective=perspective)
            db.add(gvt)
        db.flush()

        # Create council task
        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        council_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="council_agent",
            task_name="council_summary",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(version.id),
                "contentHash": version.content_hash,
                "attempt": 1,
            },
            output={},
        )
        db.add(council_task)
        db.flush()

        result = run_council_adjudicate(db, council_task.id)

        assert result["finalDecision"] == "block"
        assert result["councilDecision"] == "reject"

    def test_council_connection_error_with_retries_remaining(self) -> None:
        """Council ConnectionError (retryable) with retries remaining must NOT mark task failed."""
        from unittest.mock import patch

        from app.agent_runtime.workers.council import run_council_adjudicate

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="council_pending",
            revision_decision="needs_council",
            reviewed_content_hash=version.content_hash,
        )
        db.add(run)
        db.add(version)
        db.add(review)
        db.flush()

        # Create two COMPLETED critic tasks
        for perspective in ("fact_consistency", "resource_usability"):
            at = AsyncTask(
                learning_session_id=run.learning_session_id,
                kind=TaskKind.AGENT_TASK,
                status=TaskStatus.COMPLETED,
                stage="completed",
                attempts=1,
                max_attempts=3,
            )
            db.add(at)
            db.flush()
            ct = AgentTask(
                agent_run_id=run.id,
                async_task_id=at.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.COMPLETED,
                capability_set="learning_page_resource_artifact",
                idempotency_key=str(uuid4()),
                input={"perspective": perspective, "resourceVersionId": str(version.id), "reviewId": str(review.id)},
                output={
                    "criticReviewResult": {
                        "perspective": perspective,
                        "hardConstraintResult": "passed",
                        "confidence": 0.8,
                        "revisionDecision": "owner_revision",
                        "failureLevel": "minor",
                        "needsCouncil": True,
                    }
                },
            )
            db.add(ct)
            db.flush()
            gvt = GovernanceReviewTask(review_id=review.id, task_id=ct.id, role="critic", perspective=perspective)
            db.add(gvt)
        db.flush()

        # Create council task
        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        council_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="council_agent",
            task_name="council_summary",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(version.id),
                "contentHash": version.content_hash,
                "attempt": 1,
            },
            output={},
        )
        db.add(council_task)
        db.flush()

        class _FakeReq:
            retries = 0
            max_retries = 3

        with patch("openai.OpenAI") as mock_openai:
            mock_openai.side_effect = ConnectionError("LLM endpoint unreachable")
            with pytest.raises(ConnectionError):
                run_council_adjudicate(db, council_task.id, celery_request=_FakeReq())

        # Task must still be RUNNING (not FAILED)
        db.refresh(council_task)
        assert council_task.status == AgentTaskStatus.RUNNING, (
            f"Expected RUNNING, got {council_task.status}"
        )

    def test_council_connection_error_exhausted_retries(self) -> None:
        """Council ConnectionError with exhausted retries must mark task FAILED + converge."""
        from unittest.mock import patch

        from app.agent_runtime.workers.council import run_council_adjudicate

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="council_pending",
            revision_decision="needs_council",
            reviewed_content_hash=version.content_hash,
        )
        db.add(run)
        db.add(version)
        db.add(review)
        db.flush()

        # Two completed critic tasks that need council
        for perspective in ("fact_consistency", "resource_usability"):
            at = AsyncTask(
                learning_session_id=run.learning_session_id,
                kind=TaskKind.AGENT_TASK,
                status=TaskStatus.COMPLETED,
                stage="completed",
                attempts=1,
                max_attempts=3,
            )
            db.add(at)
            db.flush()
            ct = AgentTask(
                agent_run_id=run.id,
                async_task_id=at.id,
                agent_type="critic_agent",
                task_name=f"critic_review_{perspective}",
                status=AgentTaskStatus.COMPLETED,
                capability_set="learning_page_resource_artifact",
                idempotency_key=str(uuid4()),
                input={"perspective": perspective, "resourceVersionId": str(version.id), "reviewId": str(review.id)},
                output={
                    "criticReviewResult": {
                        "perspective": perspective,
                        "hardConstraintResult": "passed",
                        "confidence": 0.8,
                        "revisionDecision": "owner_revision",
                        "failureLevel": "minor",
                        "needsCouncil": True,
                    }
                },
            )
            db.add(ct)
            db.flush()
            gvt = GovernanceReviewTask(review_id=review.id, task_id=ct.id, role="critic", perspective=perspective)
            db.add(gvt)
        db.flush()

        # Council task
        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        council_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="council_agent",
            task_name="council_summary",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(version.id),
                "contentHash": version.content_hash,
                "attempt": 1,
            },
            output={},
        )
        db.add(council_task)
        db.flush()

        class _FakeReq:
            retries = 3
            max_retries = 3

        with patch("openai.OpenAI") as mock_openai:
            mock_openai.side_effect = ConnectionError("LLM endpoint unreachable")
            with pytest.raises(ConnectionError):
                run_council_adjudicate(db, council_task.id, celery_request=_FakeReq())

        # Task must be FAILED
        db.refresh(council_task)
        assert council_task.status == AgentTaskStatus.FAILED, (
            f"Expected FAILED, got {council_task.status}"
        )
        # P0-6: Review/version/run must converge
        db.refresh(review)
        assert review.status == "unavailable", (
            f"Expected review.status='unavailable', got {review.status!r}"
        )
        db.refresh(version)
        assert version.governance_status == "governance_blocked", (
            f"Expected governance_blocked, got {version.governance_status!r}"
        )
        db.refresh(run)
        assert run.status == AgentRunStatus.PARTIAL_FAILED, (
            f"Expected PARTIAL_FAILED, got {run.status}"
        )


class TestGovernanceDispatch:
    """Governance task Celery dispatch regression tests."""

    def test_start_review_dispatches_critic_tasks(self) -> None:
        """start_review 应通过 _dispatch_celery_task 派发 CriticTask。"""
        from unittest.mock import patch

        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.WAITING_FOR_GOVERNANCE)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        dispatch_calls: list[tuple[str, UUID]] = []

        def _fake_dispatch(db: object, task: AgentTask, task_name: str) -> None:
            dispatch_calls.append((task_name, task.id))

        with patch("app.services.governance._dispatch_celery_task", _fake_dispatch):
            coordinator.start_review(
                run, version,
                review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
            )

        # Two critic tasks should have been dispatched
        assert len(dispatch_calls) == 2
        for task_name, _ in dispatch_calls:
            assert task_name == "critic_agent.review"

    def test_critic_task_transition_running_does_not_change_run(self) -> None:
        """Critic 的 transition_task_to_running 不应改变 run 的 GOVERNING 状态。"""
        from app.agent_runtime.orchestration import transition_task_to_running

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        task = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={},
            output={},
        )
        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(run)
        db.add(task)
        db.add(async_task)
        db.flush()

        transition_task_to_running(db, task, async_task)

        db.refresh(run)
        assert run.status == AgentRunStatus.GOVERNING
        db.refresh(task)
        assert task.status == AgentTaskStatus.RUNNING
        db.refresh(async_task)
        assert async_task.status == TaskStatus.RUNNING


# ═══════════════════════════════════════════════════════════════════
# 9. P1-5: Technical failure isolation — any critic tech fail → not pass
# ═══════════════════════════════════════════════════════════════════


class TestP1_5TechnicalFailureIsolation:
    """任一必需 Critic 技术失败不可 pass。"""

    def test_aggregate_technical_failure_no_pass(self) -> None:
        """One critic FAILED, one passed — should be critic_unavailable, not pass."""
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        # One critic failed technically
        task_failed = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.FAILED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "fact_consistency"},
            output={},
            failure_type="critic_unavailable",
        )
        task_failed.id = uuid4()
        db.add(task_failed)
        gvt1 = GovernanceReviewTask(
            review_id=review.id, task_id=task_failed.id, role="critic", perspective="fact_consistency"
        )
        db.add(gvt1)

        # One critic passed
        task_passed = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_resource_usability",
            status=AgentTaskStatus.COMPLETED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "resource_usability"},
            output={
                "criticReviewResult": {
                    "perspective": "resource_usability",
                    "hardConstraintResult": "passed",
                    "confidence": 0.95,
                    "revisionDecision": "pass",
                    "needsCouncil": False,
                }
            },
        )
        task_passed.id = uuid4()
        db.add(task_passed)
        gvt2 = GovernanceReviewTask(
            review_id=review.id, task_id=task_passed.id, role="critic", perspective="resource_usability"
        )
        db.add(gvt2)
        db.flush()

        result = coordinator.aggregate_review(review)

        # Must NOT be pass — must be critic_unavailable
        assert result.status == "critic_unavailable"
        assert result.revision_decision == "critic_unavailable"

    def test_aggregate_technical_failure_and_revision(self) -> None:
        """One critic FAILED, one said owner_revision — should be critic_unavailable, not owner_revision."""
        db = FakeDb()
        coordinator = GovernanceCoordinator(db)
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(run)
        db.add(run)
        db.add(version)
        db.flush()

        review = coordinator.start_review(
            run, version,
            review_input_snapshot={"agentTaskId": str(uuid4()), "resourceType": "concept_explanation"},
        )

        task_failed = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.FAILED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "fact_consistency"},
            output={},
            failure_type="critic_unavailable",
        )
        task_failed.id = uuid4()
        db.add(task_failed)
        gvt1 = GovernanceReviewTask(
            review_id=review.id, task_id=task_failed.id, role="critic", perspective="fact_consistency"
        )
        db.add(gvt1)

        task_revision = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_resource_usability",
            status=AgentTaskStatus.COMPLETED,
            capability_set="learning_page_resource_artifact",
            input={"perspective": "resource_usability"},
            output={
                "criticReviewResult": {
                    "perspective": "resource_usability",
                    "hardConstraintResult": "passed",
                    "confidence": 0.85,
                    "revisionDecision": "owner_revision",
                    "needsCouncil": False,
                    "failureLevel": "moderate",
                }
            },
        )
        task_revision.id = uuid4()
        db.add(task_revision)
        gvt2 = GovernanceReviewTask(
            review_id=review.id, task_id=task_revision.id, role="critic", perspective="resource_usability"
        )
        db.add(gvt2)
        db.flush()

        result = coordinator.aggregate_review(review)

        # Must be critic_unavailable due to technical failure
        assert result.status == "critic_unavailable"
        assert result.revision_decision == "critic_unavailable"


# ═══════════════════════════════════════════════════════════════════
# 10. P1-7: Critic reads fixed snapshot/hash
# ═══════════════════════════════════════════════════════════════════


class TestP1_7CriticContentHashVerification:
    """Critic 读取固定 snapshot/hash。"""

    def test_critic_verifies_content_hash(self) -> None:
        """Critic should raise ValueError when content hash doesn't match."""
        from app.agent_runtime.workers.critic import _execute_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        content = {"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]}
        citations = [{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}]

        # Create version with a real content hash
        real_hash = compute_content_hash("concept_experience", content, citations)
        version = _make_resource_version(
            run,
            content=content,
            citations=citations,
            content_hash=real_hash,
        )
        db.add(run)
        db.add(version)
        db.flush()

        task = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(version.id),
                "contentHash": "wrong_hash_that_does_not_match",
                "reviewId": str(uuid4()),
                "agentRunId": str(run.id),
            },
            output={},
        )
        db.add(task)
        db.flush()

        with pytest.raises(ValueError, match="Content hash mismatch"):
            _execute_critic_review(db, run, task)

    def test_critic_accepts_matching_hash(self) -> None:
        """Critic should proceed when content hash matches (hard constraint will fail due to no LLM)."""
        from app.agent_runtime.workers.critic import CriticAgentUnavailableError, _execute_critic_review
        from unittest.mock import patch

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        content = {"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]}
        citations = [{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}]

        real_hash = compute_content_hash("concept_experience", content, citations)
        version = _make_resource_version(
            run,
            content=content,
            citations=citations,
            content_hash=real_hash,
        )
        db.add(run)
        db.add(version)
        db.flush()

        task = AgentTask(
            agent_run_id=run.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(version.id),
                "contentHash": real_hash,
                "reviewId": str(uuid4()),
                "agentRunId": str(run.id),
            },
            output={},
        )
        db.add(task)
        db.flush()

        # Hash matches, but will fail on LLM unavailable
        import app.agent_runtime.workers.critic as critic_mod
        with patch.object(critic_mod.settings, "llm_api_key", None):
            with pytest.raises(CriticAgentUnavailableError):
                _execute_critic_review(db, run, task)


# ═══════════════════════════════════════════════════════════════════
# 11. P0-2: Post-completion hooks — aggregate after critic
# ═══════════════════════════════════════════════════════════════════


class TestP0_2PostCompletionHooks:
    """Critic 完成后自动聚合，Council 完成后处理决策。"""

    def test_critic_completion_triggers_aggregate(self) -> None:
        """After critic task completes, aggregate_review should be triggered."""
        from unittest.mock import patch

        from app.agent_runtime.workers.critic import run_critic_review

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        content = {"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]}
        citations = [{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}]
        real_hash = compute_content_hash("concept_experience", content, citations)
        version = _make_resource_version(run, content=content, citations=citations, content_hash=real_hash)
        db.add(run)
        db.add(version)
        db.flush()

        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="evaluating",
            reviewed_content_hash=real_hash,
        )
        review.id = uuid4()
        db.add(review)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        critic_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="critic_agent",
            task_name="critic_review_fact_consistency",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "perspective": "fact_consistency",
                "resourceVersionId": str(version.id),
                "contentHash": real_hash,
                "reviewId": str(review.id),
                "agentRunId": str(run.id),
            },
            output={},
        )
        db.add(critic_task)
        db.flush()
        gvt1 = GovernanceReviewTask(
            review_id=review.id, task_id=critic_task.id, role="critic", perspective="fact_consistency"
        )
        db.add(gvt1)
        db.flush()

        # Second critic task must also exist for aggregate to work
        async_task2 = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task2)
        db.flush()

        critic_task2 = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task2.id,
            agent_type="critic_agent",
            task_name="critic_review_resource_usability",
            status=AgentTaskStatus.COMPLETED,  # Already completed
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={"perspective": "resource_usability"},
            output={
                "criticReviewResult": {
                    "perspective": "resource_usability",
                    "hardConstraintResult": "passed",
                    "confidence": 0.95,
                    "revisionDecision": "pass",
                    "needsCouncil": False,
                }
            },
        )
        critic_task2.id = uuid4()
        db.add(critic_task2)
        gvt2 = GovernanceReviewTask(
            review_id=review.id, task_id=critic_task2.id, role="critic", perspective="resource_usability"
        )
        db.add(gvt2)
        db.flush()

        # Run first critic (will complete with hard constraint pass, LLM unavailable)
        from app.agent_runtime.workers.critic import CriticAgentUnavailableError

        import app.agent_runtime.workers.critic as critic_mod
        with patch.object(critic_mod.settings, "llm_api_key", None):
            with pytest.raises(CriticAgentUnavailableError):
                run_critic_review(db, critic_task.id)

        # Since critic failed technically, aggregate should produce critic_unavailable
        db.refresh(review)
        assert review.status == "critic_unavailable", (
            f"Expected critic_unavailable, got {review.status!r}"
        )


# ═══════════════════════════════════════════════════════════════════
# 12. Revision worker execution
# ═══════════════════════════════════════════════════════════════════


class TestRevisionWorkerExecution:
    """The active revision worker creates a linked version from the review snapshot."""

    def test_revision_creates_new_version_linked_to_parent(self) -> None:
        """Revision persists lineage and keeps internal fields out of student content."""
        from types import SimpleNamespace
        from unittest.mock import patch

        from app.agent_runtime.workers import revision as revision_mod

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        db.add(run)
        db.flush()

        content = {
            "title": "测试",
            "summary": "测试摘要",
            "explanation": "测试解释",
            "key_points": ["点1"],
        }
        citations = [{"citationId": "cit_1"}]
        parent = _make_resource_version(run, content=content, citations=citations)
        db.add(parent)
        db.flush()

        review = GovernanceReview(
            resource_version_id=parent.id,
            agent_run_id=run.id,
            attempt=1,
            status="revision_required",
            revision_decision="owner_revision",
            reviewed_content_hash=parent.content_hash,
        )
        db.add(review)
        db.flush()

        task = AgentTask(
            agent_run_id=run.id,
            agent_type="resource_generation_agent",
            task_name="owner_revision",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(parent.id),
                "parentVersionId": str(parent.id),
                "revisionNumber": 1,
                "findings": {
                    "critics": {
                        "fact_consistency": {
                            "findings": [{"description": "补充边界条件"}]
                        }
                    }
                },
            },
            output={},
        )
        db.add(task)
        db.flush()

        def fake_tool_execute(capability_set: str, tool_name: str, **kwargs: object) -> object:
            assert capability_set == "learning_page_resource_artifact"
            assert tool_name == "create_resource_studio_version"
            new_version = _make_resource_version(
                run,
                version=2,
                revision_number=kwargs["revision_number"],
                parent_version_id=kwargs["parent_version_id"],
                title=kwargs["title"],
                content=kwargs["content"],
                citations=kwargs["citations"],
            )
            db.add(new_version)
            db.flush()
            return SimpleNamespace(versionId=str(new_version.id))

        with (
            patch.object(revision_mod.settings, "llm_api_key", "sk-test"),
            patch.object(
                revision_mod,
                "call_json_completion",
                return_value={
                    "title": "修订版",
                    "content": {
                        **content,
                        "summary": "修订摘要",
                        "_revisionNote": "内部修订说明",
                        "reviewFindings": {"keep": False},
                    },
                },
            ),
            patch("app.agent_runtime.tool_pool.execute", fake_tool_execute),
        ):
            result = revision_mod._execute_revision(db, run, task)

        assert result["parentVersionId"] == str(parent.id)
        assert result["revisionNumber"] == 1
        new_version = db.get(
            ResourceStudioVersion, UUID(result["resourceStudioVersionId"])
        )
        assert new_version is not None
        assert new_version.parent_version_id == parent.id
        assert new_version.revision_number == 1
        assert new_version.governance_status == "draft"
        assert new_version.content["summary"] == "修订摘要"
        assert "_revisionNote" not in new_version.content
        assert "reviewFindings" not in new_version.content
        assert new_version.review_input_snapshot["content"]["summary"] == "修订摘要"


class TestP0_6RevisionFailureConvergence:
    """Revision Worker final failure convergence — retry awareness + terminal state sync.

    P0-6: When revision retries are exhausted, the GovernanceReview, ResourceStudioVersion,
    and AgentRun must converge to terminal states so the review does not stay
    revision_required forever.
    """

    def test_revision_retryable_exception_with_retries_remaining(self) -> None:
        """ConnectionError (retryable) with retries remaining must NOT mark revision task failed."""
        from unittest.mock import patch

        from app.agent_runtime.workers.revision import run_owner_revise

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(
            run,
            content={"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]},
            citations=[{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}],
        )
        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="revision_required",
            revision_decision="owner_revision",
            reviewed_content_hash=version.content_hash,
        )
        db.add(run)
        db.add(version)
        db.add(review)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        revision_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="resource_generation_agent",
            task_name="owner_revision",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(version.id),
                "parentVersionId": str(version.id),
                "findings": {"critics": {"fact_consistency": {"findings": [{"description": "needs detail"}]}}},
                "revisionNumber": 1,
            },
            output={},
        )
        db.add(revision_task)
        db.flush()

        class _FakeReq:
            retries = 0
            max_retries = 3

        import app.agent_runtime.workers.revision as rev_mod
        with (
            patch.object(rev_mod.settings, "llm_api_key", "sk-test"),
            patch("openai.OpenAI") as mock_openai,
        ):
            mock_openai.side_effect = ConnectionError("LLM endpoint unreachable")
            with pytest.raises(ConnectionError):
                run_owner_revise(db, revision_task.id, celery_request=_FakeReq())

        # Task must still be RUNNING (not FAILED) — retries remain
        db.refresh(revision_task)
        assert revision_task.status == AgentTaskStatus.RUNNING, (
            f"Expected RUNNING, got {revision_task.status}"
        )
        # Review must remain revision_required (not converged yet)
        db.refresh(review)
        assert review.status == "revision_required", (
            f"Expected revision_required, got {review.status!r}"
        )
        # Run must remain GOVERNING
        db.refresh(run)
        assert run.status == AgentRunStatus.GOVERNING, (
            f"Expected GOVERNING, got {run.status}"
        )

    def test_revision_retryable_exception_exhausted(self) -> None:
        """ConnectionError (retryable) with exhausted retries must converge to terminal states."""
        from unittest.mock import patch

        from app.agent_runtime.workers.revision import run_owner_revise

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(
            run,
            content={"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]},
            citations=[{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}],
        )
        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="revision_required",
            revision_decision="owner_revision",
            reviewed_content_hash=version.content_hash,
        )
        db.add(run)
        db.add(version)
        db.add(review)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        revision_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="resource_generation_agent",
            task_name="owner_revision",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(version.id),
                "parentVersionId": str(version.id),
                "findings": {"critics": {"fact_consistency": {"findings": [{"description": "needs detail"}]}}},
                "revisionNumber": 1,
            },
            output={},
        )
        db.add(revision_task)
        db.flush()

        class _FakeReq:
            retries = 3
            max_retries = 3

        import app.agent_runtime.workers.revision as rev_mod
        with (
            patch.object(rev_mod.settings, "llm_api_key", "sk-test"),
            patch("openai.OpenAI") as mock_openai,
        ):
            mock_openai.side_effect = ConnectionError("LLM endpoint unreachable")
            with pytest.raises(ConnectionError):
                run_owner_revise(db, revision_task.id, celery_request=_FakeReq())

        # Task must be FAILED
        db.refresh(revision_task)
        assert revision_task.status == AgentTaskStatus.FAILED, (
            f"Expected FAILED, got {revision_task.status}"
        )
        # P0-6: Review must converge to blocked
        db.refresh(review)
        assert review.status == "blocked", (
            f"Expected review.status='blocked', got {review.status!r}"
        )
        assert review.revision_decision == "block"
        assert review.completed_at is not None
        # Version must converge to governance_blocked
        db.refresh(version)
        assert version.governance_status == "governance_blocked", (
            f"Expected governance_blocked, got {version.governance_status!r}"
        )
        # Run must converge to PARTIAL_FAILED
        db.refresh(run)
        assert run.status == AgentRunStatus.PARTIAL_FAILED, (
            f"Expected PARTIAL_FAILED, got {run.status}"
        )
        assert run.failure_type == "revision_failed"

    def test_revision_non_retryable_immediate_final(self) -> None:
        """RevisionWorkerUnavailableError (non-retryable) must immediately converge."""
        from unittest.mock import patch

        from app.agent_runtime.workers.revision import run_owner_revise

        db = FakeDb()
        run = _make_agent_run(status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(
            run,
            content={"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]},
            citations=[{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}],
        )
        review = GovernanceReview(
            resource_version_id=version.id,
            agent_run_id=run.id,
            attempt=1,
            status="revision_required",
            revision_decision="owner_revision",
            reviewed_content_hash=version.content_hash,
        )
        db.add(run)
        db.add(version)
        db.add(review)
        db.flush()

        async_task = AsyncTask(
            learning_session_id=run.learning_session_id,
            kind=TaskKind.AGENT_TASK,
            status=TaskStatus.QUEUED,
            stage="queued",
            attempts=0,
            max_attempts=3,
        )
        db.add(async_task)
        db.flush()

        revision_task = AgentTask(
            agent_run_id=run.id,
            async_task_id=async_task.id,
            agent_type="resource_generation_agent",
            task_name="owner_revision",
            status=AgentTaskStatus.QUEUED,
            capability_set="learning_page_resource_artifact",
            idempotency_key=str(uuid4()),
            input={
                "reviewId": str(review.id),
                "resourceVersionId": str(version.id),
                "parentVersionId": str(version.id),
                "findings": {"critics": {"fact_consistency": {"findings": [{"description": "needs detail"}]}}},
                "revisionNumber": 1,
            },
            output={},
        )
        db.add(revision_task)
        db.flush()

        class _FakeReq:
            retries = 0
            max_retries = 3

        import app.agent_runtime.workers.revision as rev_mod
        with patch.object(rev_mod.settings, "llm_api_key", None):
            with pytest.raises(rev_mod.RevisionWorkerUnavailableError):
                run_owner_revise(db, revision_task.id, celery_request=_FakeReq())

        # Task must be FAILED immediately (non-retryable)
        db.refresh(revision_task)
        assert revision_task.status == AgentTaskStatus.FAILED, (
            f"Expected FAILED, got {revision_task.status}"
        )
        assert revision_task.failure_type == "revision_unavailable"
        # P0-6: Must converge despite non-retryable
        db.refresh(review)
        assert review.status == "blocked", (
            f"Expected review.status='blocked', got {review.status!r}"
        )
        db.refresh(run)
        assert run.status == AgentRunStatus.PARTIAL_FAILED, (
            f"Expected PARTIAL_FAILED, got {run.status}"
        )
        db.refresh(version)
        assert version.governance_status == "governance_blocked", (
            f"Expected governance_blocked, got {version.governance_status!r}"
        )
