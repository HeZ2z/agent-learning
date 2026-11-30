"""真实 Celery worker 编排端到端测试。

覆盖场景（P0-1 ~ P0-6）：
1. Generate → 2 Critic Tasks → aggregate → active（正常通过）
2. 冲突 → Council → handle（Council 裁决）
3. 修订 → 新版本 → 下一轮 Critic（Owner revision 循环）
4. 技术失败不 active（Critic LLM 失败导致 critic_unavailable）
5. 任一 Critic 技术失败 + 另一通过 → critic_unavailable（不是 pass）
6. Snapshot 缺失/不匹配 → 技术失败

使用真实 SQLAlchemy Session（SQLite 内存）模拟 Celery worker 行为，
验证所有状态转换、版本激活、governance_status 和 AgentRun 完成。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent_runtime.celery_app import celery_app
from app.db.base import Base
from app.models.resource_studio import (
    GovernanceReview,
    GovernanceReviewTask,
    ResourceStudioGenerationSource,
    ResourceStudioItemType,
    ResourceStudioVersion,
)
from app.models.runtime import (
    AgentRun,
    AgentRunIntent,
    AgentRunMutationScope,
    AgentRunStatus,
    AgentRunTriggerType,
    AgentTask,
    AgentTaskDependency,
    AgentTaskDependencyPolicy,
    AgentTaskStatus,
    AsyncTask,
    TaskKind,
    TaskStatus,
)
from app.services.governance import (
    MAX_GOVERNANCE_REVISIONS,
    COUNCIL_CONFIDENCE_THRESHOLD,
    GovernanceCoordinator,
    build_critic_idempotency_key,
    compute_content_hash,
    compute_snapshot_hash,
)


# ── SQLite JSONB compile helper ────────────────────────────────────


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler: Any, **kw: Any) -> str:
    return "JSON"


# ── Fixtures ───────────────────────────────────────────────────────


@pytest.fixture()
def db_session() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)
    return None  # type: ignore[return-value]


# ── Helpers ────────────────────────────────────────────────────────


def _make_agent_run(db: Session, **overrides: Any) -> AgentRun:
    """Create a minimal AgentRun for governance tests."""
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
        status=AgentRunStatus.WAITING_FOR_GOVERNANCE,
    )
    params.update(overrides)
    run = AgentRun(**params)
    db.add(run)
    db.flush()
    return run


def _make_resource_version(
    db: Session,
    agent_run_id: UUID | None = None,
    *,
    version_number: int = 1,
    governance_status: str = "draft",
    revision_number: int = 0,
    content: dict[str, Any] | None = None,
    citations: list[dict[str, Any]] | None = None,
    content_hash: str | None = None,
    review_input_snapshot: dict[str, Any] | None = None,
    parent_version_id: UUID | None = None,
) -> ResourceStudioVersion:
    """Create a minimal ResourceStudioVersion for governance tests."""
    if content is None:
        content = {"title": "测试", "summary": "测试摘要", "explanation": "测试解释", "key_points": ["点1"]}
    if citations is None:
        citations = [{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}]
    if content_hash is None:
        content_hash = compute_content_hash("concept_explanation", content, citations)

    ver = ResourceStudioVersion(
        agent_run_id=agent_run_id or uuid4(),
        learning_session_id=uuid4(),
        learning_path_node_id=uuid4(),
        resource_type="concept_explanation",
        version=version_number,
        generation_status="ready",
        governance_status=governance_status,
        title="测试版本",
        content=content,
        citations=citations,
        content_hash=content_hash,
        generation_source=ResourceStudioGenerationSource.AGENT_RUNTIME.value,
        generation_input={},
        revision_number=revision_number,
        parent_version_id=parent_version_id,
        review_input_snapshot=review_input_snapshot,
        review_input_snapshot_hash=compute_snapshot_hash(review_input_snapshot) if review_input_snapshot else None,
    )
    db.add(ver)
    db.flush()
    return ver


def _make_resource_generation_task(db: Session, run: AgentRun) -> AgentTask:
    """Create a completed resource generation task."""
    async_task = AsyncTask(
        learning_session_id=run.learning_session_id,
        kind=TaskKind.AGENT_TASK,
        status=TaskStatus.COMPLETED,
        stage="completed",
        attempts=1,
        max_attempts=3,
    )
    db.add(async_task)
    db.flush()
    task = AgentTask(
        agent_run_id=run.id,
        async_task_id=async_task.id,
        agent_type="resource_generation_agent",
        task_name="generate_concept_explanation",
        status=AgentTaskStatus.COMPLETED,
        capability_set="learning_page_resource_artifact",
        idempotency_key=str(uuid4()),
        input={},
        output={"resourceStudioVersionId": str(uuid4()), "resourceType": "concept_explanation", "title": "测试"},
    )
    db.add(task)
    db.flush()
    run.status = AgentRunStatus.WAITING_FOR_GOVERNANCE
    db.commit()
    return task


def _make_critic_task(
    db: Session,
    run: AgentRun,
    review: GovernanceReview,
    version: ResourceStudioVersion,
    perspective: str,
    *,
    status: AgentTaskStatus = AgentTaskStatus.QUEUED,
    output: dict[str, Any] | None = None,
    failure_type: str | None = None,
) -> AgentTask:
    """Create a critic task for testing."""
    async_task = AsyncTask(
        learning_session_id=run.learning_session_id,
        kind=TaskKind.AGENT_TASK,
        status=TaskStatus.QUEUED if status == AgentTaskStatus.QUEUED else TaskStatus.COMPLETED,
        stage="queued",
        attempts=1 if status in (AgentTaskStatus.COMPLETED, AgentTaskStatus.FAILED) else 0,
        max_attempts=3,
    )
    db.add(async_task)
    db.flush()
    task = AgentTask(
        agent_run_id=run.id,
        async_task_id=async_task.id,
        agent_type="critic_agent",
        task_name=f"critic_review_{perspective}",
        status=status,
        capability_set="learning_page_resource_artifact",
        # Use a unique idempotency key per test invocation to avoid collision
        # with tasks already created by start_review / start_next_review.
        idempotency_key=str(uuid4()),
        input={
            "perspective": perspective,
            "resourceVersionId": str(version.id),
            "contentHash": version.content_hash,
            "reviewId": str(review.id),
            "agentRunId": str(run.id),
        },
        output=output or {},
        failure_type=failure_type,
    )
    db.add(task)
    db.flush()
    gvt = GovernanceReviewTask(
        review_id=review.id,
        task_id=task.id,
        role="critic",
        perspective=perspective,
    )
    db.add(gvt)
    db.flush()
    return task


def _make_simple_review(
    db: Session,
    run: AgentRun,
    version: ResourceStudioVersion,
    *,
    attempt: int = 1,
    status: str = "evaluating",
) -> GovernanceReview:
    """Create a GovernanceReview with empty critic tasks (not linked)."""
    review = GovernanceReview(
        resource_version_id=version.id,
        agent_run_id=run.id,
        attempt=attempt,
        status=status,
        reviewed_content_hash=version.content_hash,
    )
    db.add(review)
    db.flush()
    return review


def _simulate_critic_completion(
    db: Session,
    task: AgentTask,
    *,
    hard_constraint_result: str = "passed",
    revision_decision: str = "pass",
    confidence: float = 0.95,
    failure_level: str | None = None,
    needs_council: bool = False,
) -> None:
    """Simulate a critic completing by updating its task output and status."""
    task.status = AgentTaskStatus.COMPLETED
    task.output = {
        "criticReviewResult": {
            "perspective": task.input.get("perspective"),
            "hardConstraintResult": hard_constraint_result,
            "confidence": confidence,
            "revisionDecision": revision_decision,
            "failureLevel": failure_level,
            "needsCouncil": needs_council,
            "findings": [],
        },
        "resourceVersionId": task.input.get("resourceVersionId"),
        "perspective": task.input.get("perspective"),
    }
    task.completed_at = datetime.now(timezone.utc)
    if task.async_task_id:
        at = db.get(AsyncTask, task.async_task_id)
        if at:
            at.status = TaskStatus.COMPLETED
            at.completed_at = datetime.now(timezone.utc)
    db.commit()


def _simulate_critic_failure(
    db: Session,
    task: AgentTask,
    failure_type: str = "critic_unavailable",
    error_msg: str = "Critic unavailable",
) -> None:
    """Simulate a critic failing technically."""
    task.status = AgentTaskStatus.FAILED
    task.failure_type = failure_type
    task.error = {"message": error_msg}
    task.completed_at = datetime.now(timezone.utc)
    if task.async_task_id:
        at = db.get(AsyncTask, task.async_task_id)
        if at:
            at.status = TaskStatus.FAILED
            at.completed_at = datetime.now(timezone.utc)
    db.commit()


# ═══════════════════════════════════════════════════════════════════
# 1. Generate → 2 Critic Tasks → aggregate → active
# ═══════════════════════════════════════════════════════════════════


class TestGenerateToActive:
    """生成→2 Critic Task→aggregate→active 完整闭环。"""

    def test_full_pass_flow(self, db_session: sessionmaker[Session]) -> None:
        """两个 Critic 都通过 → review passed → version active → run completed."""
        with db_session() as db:
            run = _make_agent_run(db)
            version = _make_resource_version(db, run.id)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            # Both critics complete successfully
            critic_tasks = (
                db.query(AgentTask)
                .filter(AgentTask.agent_type == "critic_agent")
                .all()
            )
            assert len(critic_tasks) == 2

            # Simulate both critics completing
            for ct in critic_tasks:
                _simulate_critic_completion(db, ct, revision_decision="pass")

            # Trigger aggregate from second critic's completion path
            result = coordinator.aggregate_review(review)

            # Verify: review passed, version active, run completed
            assert result.status == "passed"
            assert result.revision_decision == "pass"

            db.refresh(version)
            assert version.governance_status == "active"

            db.refresh(run)
            assert run.status == AgentRunStatus.COMPLETED
            assert run.outcome_type == "governance_passed"

    def test_aggregate_after_both_critics_pass(self, db_session: sessionmaker[Session]) -> None:
        """aggregate_review 在两个 Critic 都完成后将版本置为 active."""
        with db_session() as db:
            run = _make_agent_run(db)
            version = _make_resource_version(db, run.id)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            # start_review already created 2 critic tasks — query and complete them
            critic_tasks = (
                db.query(AgentTask)
                .filter(AgentTask.agent_type == "critic_agent")
                .all()
            )
            assert len(critic_tasks) == 2

            for ct in critic_tasks:
                _simulate_critic_completion(db, ct, revision_decision="pass")

            result = coordinator.aggregate_review(review)

            # Review must be passed and version active
            assert result.status == "passed"
            db.refresh(version)
            assert version.governance_status == "active"
            db.refresh(run)
            assert run.status == AgentRunStatus.COMPLETED


# ═══════════════════════════════════════════════════════════════════
# 2. 冲突 → Council → handle
# ═══════════════════════════════════════════════════════════════════


class TestConflictToCouncil:
    """Critic 冲突 → Council 裁决 → handle_council_decision。"""

    def test_conflict_triggers_council(self, db_session: sessionmaker[Session]) -> None:
        """Low confidence triggers council_pending."""
        with db_session() as db:
            run = _make_agent_run(db)
            version = _make_resource_version(db, run.id)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            # start_review created 2 critic tasks — query and complete, one with low confidence
            critic_tasks = (
                db.query(AgentTask)
                .filter(AgentTask.agent_type == "critic_agent")
                .order_by(AgentTask.task_name)
                .all()
            )
            assert len(critic_tasks) == 2

            _simulate_critic_completion(db, critic_tasks[0], revision_decision="pass", confidence=0.95)
            _simulate_critic_completion(db, critic_tasks[1], revision_decision="pass", confidence=0.65)  # Below 0.8 threshold

            result = coordinator.aggregate_review(review)

            # Low confidence (0.65 < 0.8) triggers council
            assert result.status == "council_pending"
            assert result.revision_decision == "needs_council"

    def test_council_decision_pass_activates(self, db_session: sessionmaker[Session]) -> None:
        """Council 裁决 pass → version active, run completed."""
        with db_session() as db:
            run = _make_agent_run(db)
            version = _make_resource_version(db, run.id)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            result = coordinator.handle_council_decision(
                review, run, version,
                {"decision": "pass", "finalDecision": "pass", "councilDecision": "approve", "summary": "Council approved"},
            )

            assert result == "pass"
            db.refresh(version)
            assert version.governance_status == "active"
            db.refresh(run)
            assert run.status == AgentRunStatus.COMPLETED

    def test_council_decision_revision_triggers_owner_revision(self, db_session: sessionmaker[Session]) -> None:
        """Council 裁决 revision → review status revision_required, revision task created."""
        with db_session() as db:
            run = _make_agent_run(db, status=AgentRunStatus.GOVERNING)
            version = _make_resource_version(db, run.id, revision_number=0)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            result = coordinator.handle_council_decision(
                review, run, version,
                {"decision": "owner_revision", "finalDecision": "owner_revision", "councilDecision": "owner_revision", "summary": "Need revision"},
            )

            assert result == "revise"
            db.refresh(review)
            assert review.status == "revision_required"

            # Ensure revision task can be created
            revision_task = coordinator.create_revision_task(review, run, version)
            assert revision_task is not None
            assert revision_task.agent_type == "resource_generation_agent"
            assert revision_task.task_name == "owner_revision"


# ═══════════════════════════════════════════════════════════════════
# 3. 修订 → 新版本 → 下一轮 Critic
# ═══════════════════════════════════════════════════════════════════


class TestRevisionRound:
    """修订版本 → start_next_review → 下一轮 Critic。"""

    def test_start_next_review_dispatches_critic_tasks(self, db_session: sessionmaker[Session]) -> None:
        """start_next_review 为修订版本创建并派发两个新的 CriticTask。"""
        with db_session() as db:
            run = _make_agent_run(db, status=AgentRunStatus.GOVERNING)
            db.flush()

            # Create parent version (revision_number=0)
            content = {"body": "original"}
            citations = [{"citationId": "cit_1"}]
            content_hash_val = compute_content_hash("concept_explanation", content, citations)
            parent = _make_resource_version(
                db, run.id,
                version_number=1, revision_number=0,
                content=content, citations=citations,
                content_hash=content_hash_val,
            )

            # Create new version (revision 1)
            new_content = dict(content)
            new_content["_revisionNote"] = "Owner revision #1"
            new_content_hash = compute_content_hash("concept_explanation", new_content, citations)
            new_version = _make_resource_version(
                db, run.id,
                version_number=2, revision_number=1,
                content=new_content, citations=citations,
                content_hash=new_content_hash,
                governance_status="draft",
            )
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "修订版本",
                "content": new_version.content,
                "citations": new_version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_next_review(run, parent, new_version, review_input_snapshot=snapshot)

            assert review.status == "evaluating"
            assert review.attempt == 1  # next_attempt = parent.revision_number + 1 = 0 + 1 = 1

            # Two critic tasks should exist for the new version
            critic_tasks = (
                db.query(AgentTask)
                .filter(AgentTask.agent_type == "critic_agent")
                .all()
            )
            assert len(critic_tasks) == 2

            # Verify the critic tasks reference the new version
            for ct in critic_tasks:
                assert ct.input["resourceVersionId"] == str(new_version.id)

            # Verify new version has snapshot
            db.refresh(new_version)
            assert new_version.review_input_snapshot is not None
            assert new_version.review_input_snapshot_hash is not None

    def test_revision_then_critics_then_active(self, db_session: sessionmaker[Session]) -> None:
        """修订版本完成下一轮 Critic 通过 → version active."""
        with db_session() as db:
            run = _make_agent_run(db, status=AgentRunStatus.GOVERNING)
            db.flush()

            content = {"body": "original", "key_points": ["point1"]}
            citations = [{"citationId": "cit_1", "sourceRef": "ref_1", "sourceType": "knowledge_node", "label": "测试", "snippet": "测试", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}]
            content_hash_val = compute_content_hash("concept_explanation", content, citations)
            parent = _make_resource_version(
                db, run.id,
                version_number=1, revision_number=0,
                content=content, citations=citations,
                content_hash=content_hash_val,
            )

            # A completed revision produces the next draft version.
            new_content = dict(content)
            new_content["summary"] = "修订后摘要"
            new_version = _make_resource_version(
                db, run.id,
                version_number=2, revision_number=1,
                content=new_content, citations=citations,
                content_hash=compute_content_hash("concept_explanation", new_content, citations),
                governance_status="draft",
                parent_version_id=parent.id,
            )
            db.flush()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "修订版本",
                "content": new_version.content,
                "citations": new_version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_next_review(run, parent, new_version, review_input_snapshot=snapshot)

            # Complete both critics for the new version (use tasks created by start_next_review)
            critic_tasks = (
                db.query(AgentTask)
                .filter(AgentTask.agent_type == "critic_agent")
                .all()
            )
            assert len(critic_tasks) == 2
            for ct in critic_tasks:
                _simulate_critic_completion(db, ct, revision_decision="pass")

            result = coordinator.aggregate_review(review)

            assert result.status == "passed"
            db.refresh(new_version)
            assert new_version.governance_status == "active"
            db.refresh(run)
            assert run.status == AgentRunStatus.COMPLETED


class TestGovernanceDispatchBookkeeping:
    """Governance dispatch validates dependencies and persists failures."""

    @staticmethod
    def _start_review(
        db: Session,
        *,
        completed_critics: int,
    ) -> tuple[GovernanceCoordinator, AgentRun, ResourceStudioVersion, GovernanceReview]:
        run = _make_agent_run(db, status=AgentRunStatus.GOVERNING)
        version = _make_resource_version(db, run.id)
        db.commit()

        coordinator = GovernanceCoordinator(db)
        snapshot = {
            "resourceType": "concept_explanation",
            "title": "测试版本",
            "content": version.content,
            "citations": version.citations,
            "agentTaskId": str(uuid4()),
            "agentRunId": str(run.id),
        }
        review = coordinator.start_review(run, version, review_input_snapshot=snapshot)
        critic_tasks = (
            db.query(AgentTask)
            .filter(AgentTask.agent_type == "critic_agent")
            .order_by(AgentTask.task_name)
            .all()
        )
        assert len(critic_tasks) == 2
        for index, critic_task in enumerate(critic_tasks):
            if index < completed_critics:
                _simulate_critic_completion(db, critic_task, revision_decision="pass")
            else:
                _simulate_critic_failure(db, critic_task)
        return coordinator, run, version, review

    def test_council_task_not_dispatched_when_dependency_failed(
        self,
        db_session: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dispatch_calls: list[str] = []
        monkeypatch.setattr(
            celery_app,
            "send_task",
            lambda name, *args, **kwargs: dispatch_calls.append(name),
        )
        with db_session() as db:
            coordinator, run, version, review = self._start_review(
                db, completed_critics=1
            )
            dispatch_calls.clear()

            council_task = coordinator.create_council_task(review, run, version)

            assert council_task is not None
            db.refresh(council_task)
            assert dispatch_calls == []
            assert council_task.status == AgentTaskStatus.FAILED
            assert council_task.failure_type == "dependency_not_satisfied"
            assert "dependency tasks did not complete" in council_task.error["message"]

            async_task = db.get(AsyncTask, council_task.async_task_id)
            assert async_task is not None
            assert async_task.status == TaskStatus.FAILED
            assert async_task.stage == "dependency_not_satisfied"
            assert "dependency tasks did not complete" in async_task.error

    def test_revision_task_is_queued_after_dependencies_succeed(
        self,
        db_session: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dispatch_calls: list[str] = []
        monkeypatch.setattr(
            celery_app,
            "send_task",
            lambda name, *args, **kwargs: dispatch_calls.append(name),
        )
        with db_session() as db:
            coordinator, run, version, review = self._start_review(
                db, completed_critics=2
            )
            dispatch_calls.clear()

            revision_task = coordinator.create_revision_task(review, run, version)

            assert revision_task is not None
            dependencies = (
                db.query(AgentTaskDependency)
                .filter(AgentTaskDependency.task_id == revision_task.id)
                .all()
            )
            assert len(dependencies) == 2
            assert all(
                dependency.dependency_policy is AgentTaskDependencyPolicy.ALL_SUCCESS
                for dependency in dependencies
            )
            db.refresh(revision_task)
            assert revision_task.status == AgentTaskStatus.QUEUED
            assert dispatch_calls == ["revision_agent.revise"]
            async_task = db.get(AsyncTask, revision_task.async_task_id)
            assert async_task is not None
            assert async_task.status == TaskStatus.QUEUED

    def test_dispatch_failure_is_persisted(
        self,
        db_session: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(celery_app, "send_task", lambda *args, **kwargs: None)
        with db_session() as db:
            coordinator, run, version, review = self._start_review(
                db, completed_critics=2
            )

            def _fail_dispatch(*args: object, **kwargs: object) -> None:
                raise RuntimeError("redis down")

            monkeypatch.setattr(celery_app, "send_task", _fail_dispatch)
            council_task = coordinator.create_council_task(review, run, version)

            assert council_task is not None
            db.refresh(council_task)
            assert council_task.status == AgentTaskStatus.FAILED
            assert council_task.failure_type == "dispatch_failed"
            assert "redis down" in council_task.error["message"]

            async_task = db.get(AsyncTask, council_task.async_task_id)
            assert async_task is not None
            assert async_task.status == TaskStatus.FAILED
            assert async_task.stage == "dispatch_failed"
            assert "redis down" in async_task.error


# ═══════════════════════════════════════════════════════════════════
# 4. 技术失败不 active
# ═══════════════════════════════════════════════════════════════════


class TestTechnicalFailureNotActive:
    """技术失败 = critic_unavailable, 不 active。"""

    def test_all_critics_fail_technically(self, db_session: sessionmaker[Session]) -> None:
        """所有 Critic 技术失败 → critic_unavailable, version 不 active."""
        with db_session() as db:
            run = _make_agent_run(db)
            version = _make_resource_version(db, run.id)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            # Both critics (already created by start_review) fail technically
            critic_tasks = (
                db.query(AgentTask)
                .filter(AgentTask.agent_type == "critic_agent")
                .all()
            )
            assert len(critic_tasks) == 2
            for ct in critic_tasks:
                _simulate_critic_failure(db, ct, failure_type="critic_unavailable")

            result = coordinator.aggregate_review(review)

            assert result.status == "critic_unavailable"
            assert result.revision_decision == "critic_unavailable"
            db.refresh(version)
            assert version.governance_status != "active"

    def test_one_critic_fails_other_passes_not_active(self, db_session: sessionmaker[Session]) -> None:
        """一个 Critic 技术失败，一个通过 → critic_unavailable，不是 pass."""
        with db_session() as db:
            run = _make_agent_run(db)
            version = _make_resource_version(db, run.id)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            # start_review created 2 critic tasks — one passes, one fails
            critic_tasks = (
                db.query(AgentTask)
                .filter(AgentTask.agent_type == "critic_agent")
                .order_by(AgentTask.task_name)
                .all()
            )
            assert len(critic_tasks) == 2

            _simulate_critic_completion(db, critic_tasks[0], revision_decision="pass")
            _simulate_critic_failure(db, critic_tasks[1], failure_type="critic_unavailable")

            result = coordinator.aggregate_review(review)

            # Must NOT be pass
            assert result.status == "critic_unavailable"
            assert result.revision_decision == "critic_unavailable"
            db.refresh(version)
            assert version.governance_status != "active"

    def test_hard_constraint_block_not_active(self, db_session: sessionmaker[Session]) -> None:
        """硬约束失败 → block, 不 active."""
        with db_session() as db:
            run = _make_agent_run(db)
            version = _make_resource_version(db, run.id)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            # start_review created 2 critic tasks — one blocks, one passes
            critic_tasks = (
                db.query(AgentTask)
                .filter(AgentTask.agent_type == "critic_agent")
                .order_by(AgentTask.task_name)
                .all()
            )
            assert len(critic_tasks) == 2

            _simulate_critic_completion(db, critic_tasks[0], hard_constraint_result="failed", revision_decision="block", confidence=1.0, failure_level="critical")
            _simulate_critic_completion(db, critic_tasks[1], revision_decision="pass")

            result = coordinator.aggregate_review(review)

            assert result.status == "blocked"
            assert result.revision_decision == "block"
            db.refresh(version)
            assert version.governance_status != "active"


# ═══════════════════════════════════════════════════════════════════
# 5. Snapshot integrity
# ═══════════════════════════════════════════════════════════════════


class TestSnapshotIntegrity:
    """Snapshot 缺失/不匹配 → 技术失败。"""

    def test_missing_snapshot_raises(self, db_session: sessionmaker[Session]) -> None:
        """review_input_snapshot 缺失 → critic 抛出 ValueError."""
        from app.agent_runtime.workers.critic import _execute_critic_review

        with db_session() as db:
            run = _make_agent_run(db, status=AgentRunStatus.GOVERNING)
            version = _make_resource_version(db, run.id, review_input_snapshot=None)
            db.commit()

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
            db.commit()

            with pytest.raises(ValueError, match="review_input_snapshot is missing"):
                _execute_critic_review(db, run, task)

    def test_snapshot_hash_mismatch_raises(self, db_session: sessionmaker[Session]) -> None:
        """review_input_snapshot_hash 不匹配 → critic 抛出 ValueError."""
        from app.agent_runtime.workers.critic import _execute_critic_review

        with db_session() as db:
            run = _make_agent_run(db, status=AgentRunStatus.GOVERNING)
            snapshot = {"content": {}, "citations": []}
            wrong_hash = "0" * 64
            version = _make_resource_version(
                db, run.id,
                review_input_snapshot=snapshot,
            )
            # Manually corrupt the hash
            version.review_input_snapshot_hash = wrong_hash
            db.commit()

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
            db.commit()

            with pytest.raises(ValueError, match="review_input_snapshot_hash mismatch"):
                _execute_critic_review(db, run, task)

    def test_snapshot_content_used_by_critic(self, db_session: sessionmaker[Session]) -> None:
        """Critic 使用 snapshot 中的 content/citations, 而不是实时 version 字段。"""
        from unittest.mock import patch

        from app.agent_runtime.workers.critic import _execute_critic_review

        with db_session() as db:
            run = _make_agent_run(db, status=AgentRunStatus.GOVERNING)
            snapshot_content = {"title": "snapshot-based", "summary": "来自快照", "explanation": "snapshot", "key_points": ["snap"]}
            snapshot_citations = [{"citationId": "cit_snap", "sourceRef": "ref_snap", "sourceType": "knowledge_node", "label": "snap", "snippet": "snap", "locator": {"kind": "segment", "sourceId": "src", "segmentId": "s1"}}]
            snapshot = {
                "content": snapshot_content,
                "citations": snapshot_citations,
                "resourceType": "concept_explanation",
                "title": "snapshot-title",
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }

            # Version has different content, but snapshot has the correct one
            live_content = {"title": "live", "summary": "实时数据"}
            version = _make_resource_version(
                db, run.id,
                content=live_content,
                citations=[],
                review_input_snapshot=snapshot,
            )
            db.commit()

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
                    "contentHash": version.content_hash,
                    "reviewId": str(uuid4()),
                    "agentRunId": str(run.id),
                },
                output={},
            )
            db.add(task)
            db.commit()

            # Critic will fail on LLM unavailable, but hard constraint check
            # should use snapshot content (which has all required fields)
            import app.agent_runtime.workers.critic as critic_mod
            with patch.object(critic_mod.settings, "llm_api_key", None):
                with pytest.raises(critic_mod.CriticAgentUnavailableError):
                    # If critic were using live content, it would fail hard constraint
                    # for missing fields. Using snapshot content, hard constraints pass.
                    _execute_critic_review(db, run, task)


# ═══════════════════════════════════════════════════════════════════
# 6. 幂等性
# ═══════════════════════════════════════════════════════════════════


class TestIdempotentAggregate:
    """aggregate_review 和 handle_council_decision 幂等。"""

    def test_aggregate_review_idempotent(self, db_session: sessionmaker[Session]) -> None:
        """重复调用 aggregate_review 不改变已完成的审阅。"""
        with db_session() as db:
            run = _make_agent_run(db)
            version = _make_resource_version(db, run.id)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            # Complete both critics (already created by start_review) and aggregate
            critic_tasks = (
                db.query(AgentTask)
                .filter(AgentTask.agent_type == "critic_agent")
                .all()
            )
            assert len(critic_tasks) == 2
            for ct in critic_tasks:
                _simulate_critic_completion(db, ct, revision_decision="pass")

            result1 = coordinator.aggregate_review(review)
            assert result1.status == "passed"

            # Second call should return the same (idempotent)
            result2 = coordinator.aggregate_review(review)
            assert result2.status == "passed"
            assert result2.id == result1.id

    def test_handle_council_decision_idempotent(self, db_session: sessionmaker[Session]) -> None:
        """重复调用 handle_council_decision 不改变已完成的运行。"""
        with db_session() as db:
            run = _make_agent_run(db)
            version = _make_resource_version(db, run.id)
            db.commit()

            coordinator = GovernanceCoordinator(db)
            snapshot = {
                "resourceType": "concept_explanation",
                "title": "测试版本",
                "content": version.content,
                "citations": version.citations,
                "agentTaskId": str(uuid4()),
                "agentRunId": str(run.id),
            }
            review = coordinator.start_review(run, version, review_input_snapshot=snapshot)

            result1 = coordinator.handle_council_decision(
                review, run, version,
                {"decision": "pass", "finalDecision": "pass", "councilDecision": "approve", "summary": "ok"},
            )
            assert result1 == "pass"

            # Second call should return the same
            db.refresh(review)
            db.refresh(run)
            db.refresh(version)
            result2 = coordinator.handle_council_decision(
                review, run, version,
                {"decision": "pass", "finalDecision": "pass", "councilDecision": "approve", "summary": "ok"},
            )
            assert result2 == "pass"
            db.refresh(version)
            assert version.governance_status == "active"
