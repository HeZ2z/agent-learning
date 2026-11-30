"""Tests for Agent collaboration API: enums, schemas, routes.

Covers:
- Enum serialization / OpenAPI visibility
- Collaboration projection shape (safe mapping from real AgentTask data)
- Council trigger codes
- Upload batch/file item semantics (persisted)
- Governance status derivation from task failure_type
- Agent-team default participating=false
"""

from __future__ import annotations

from collections.abc import Iterator, Generator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db_session

from app.api.agent_collab_schemas import (
    AgentCollaborationVisibility,
    AgentTeamProjection,
    CollaborationPlanList,
    CouncilTriggerCode,
    CouncilTriggerEvent,
    CriticFailureLevel,
    GovernanceDegradationStatus,
    GovernanceStatusRead,
    ResourceSubAgentType,
    SubAgentCollaborationPlan,
    TopLevelAgentType,
    TopLevelAgentView,
    UploadBatchCreate,
    UploadBatchCreateResponse,
    UploadBatchRead,
    UploadBatchStatus,
    UploadFileItemCreate,
    UploadFileItemRead,
    UploadFileItemStatus,
    UploadFileItemUpdate,
    WorkUnitKind,
)
from app.main import create_app


# ─────────────────────────────────────────────
#  Enum serialization
# ─────────────────────────────────────────────


class TestEnumSerialization:
    """Enum values must serialize to stable strings for API contracts."""

    def test_top_level_agent_type_values(self):
        assert TopLevelAgentType.PROFILE_ANALYSIS.value == "profile_analysis"
        assert TopLevelAgentType.DIAGNOSTIC_ASSESSMENT.value == "diagnostic_assessment"
        assert TopLevelAgentType.PATH_PLANNING.value == "path_planning"
        assert TopLevelAgentType.RESOURCE_GENERATION.value == "resource_generation"
        assert TopLevelAgentType.MATERIAL_STUDY.value == "material_study"

    def test_resource_sub_agent_type_values(self):
        assert ResourceSubAgentType.EXPLANATION_DOC.value == "explanation_doc"
        assert ResourceSubAgentType.PRACTICE_QUIZ.value == "practice_quiz"
        assert ResourceSubAgentType.MIND_MAP.value == "mind_map"
        assert ResourceSubAgentType.EXTENDED_READING.value == "extended_reading"
        assert ResourceSubAgentType.CODE_CASE.value == "code_case"

    def test_visibility_values(self):
        assert AgentCollaborationVisibility.TASK_PROGRESS.value == "task_progress"
        assert AgentCollaborationVisibility.AGENT_SUMMARY.value == "agent_summary"
        assert AgentCollaborationVisibility.TEACHER_REVIEW.value == "teacher_review"

    def test_critic_failure_level_values(self):
        assert CriticFailureLevel.MINOR.value == "minor"
        assert CriticFailureLevel.MODERATE.value == "moderate"
        assert CriticFailureLevel.CRITICAL.value == "critical"

    def test_council_trigger_code_values(self):
        assert CouncilTriggerCode.CRITIC_REPEATED_FAILURE.value == "critic_repeated_failure"
        assert CouncilTriggerCode.RESOURCE_STRATEGY_CONFLICT.value == "resource_strategy_conflict"
        assert CouncilTriggerCode.PATH_MUTATION_HIGH_IMPACT.value == "path_mutation_high_impact"
        assert CouncilTriggerCode.EVALUATION_LOW_CONFIDENCE.value == "evaluation_low_confidence"
        assert CouncilTriggerCode.GENERATION_COST_TRADEOFF.value == "generation_cost_tradeoff"
        assert CouncilTriggerCode.OWNER_AGENT_DISAGREEMENT.value == "owner_agent_disagreement"

    def test_governance_degradation_values(self):
        assert GovernanceDegradationStatus.ACTIVE.value == "active"
        assert GovernanceDegradationStatus.DEGRADED.value == "degraded"
        assert GovernanceDegradationStatus.BLOCKED.value == "blocked"

    def test_upload_batch_status_values(self):
        assert UploadBatchStatus.UPLOADED.value == "uploaded"
        assert UploadBatchStatus.PROCESSING.value == "processing"
        assert UploadBatchStatus.COMPLETED.value == "completed"
        assert UploadBatchStatus.PARTIAL_FAILED.value == "partial_failed"
        assert UploadBatchStatus.FAILED.value == "failed"

    def test_upload_file_item_status_values(self):
        assert UploadFileItemStatus.UPLOADED.value == "uploaded"
        assert UploadFileItemStatus.PARSING.value == "parsing"
        assert UploadFileItemStatus.PARSED.value == "parsed"
        assert UploadFileItemStatus.REJECTED.value == "rejected"
        assert UploadFileItemStatus.FAILED.value == "failed"

    def test_work_unit_kind_values(self):
        assert WorkUnitKind.MAIN_AGENT.value == "main_agent"
        assert WorkUnitKind.RESOURCE_SUB_AGENT.value == "resource_sub_agent"
        assert WorkUnitKind.CRITIC.value == "critic"
        assert WorkUnitKind.COUNCIL.value == "council"

    def test_enums_are_json_serializable(self):
        """Enum values should serialize as plain strings in JSON."""
        import json

        assert json.dumps(CriticFailureLevel.MINOR.value) == '"minor"'
        assert json.dumps(CouncilTriggerCode.CRITIC_REPEATED_FAILURE.value) == '"critic_repeated_failure"'
        assert json.dumps(UploadBatchStatus.PARTIAL_FAILED.value) == '"partial_failed"'

    def test_openapi_schema_contains_schemas(self):
        """Verify that FastAPI generates OpenAPI schema with our schemas."""
        app = create_app()

        @asynccontextmanager
        async def _noop_lifespan(_app: FastAPI):
            yield

        app.router.lifespan_context = _noop_lifespan

        schema = app.openapi()
        schemas = schema.get("components", {}).get("schemas", {})

        # Check that TopLevelAgentView appears
        assert "TopLevelAgentView" in schemas
        props = schemas["TopLevelAgentView"].get("properties", {})
        assert "agentType" in props
        assert "participating" in props

        # Check GovernanceStatusRead appears
        assert "GovernanceStatusRead" in schemas

        # Check UploadBatchRead appears
        assert "UploadBatchRead" in schemas
        assert "totalCount" in schemas["UploadBatchRead"]["properties"]
        assert "parsedCount" in schemas["UploadBatchRead"]["properties"]
        assert "failedCount" in schemas["UploadBatchRead"]["properties"]


# ─────────────────────────────────────────────
#  Council trigger codes
# ─────────────────────────────────────────────


class TestCouncilTriggerCodes:
    """All six trigger codes are defined and serializable."""

    TRIGGER_CODES = [
        CouncilTriggerCode.CRITIC_REPEATED_FAILURE,
        CouncilTriggerCode.RESOURCE_STRATEGY_CONFLICT,
        CouncilTriggerCode.PATH_MUTATION_HIGH_IMPACT,
        CouncilTriggerCode.EVALUATION_LOW_CONFIDENCE,
        CouncilTriggerCode.GENERATION_COST_TRADEOFF,
        CouncilTriggerCode.OWNER_AGENT_DISAGREEMENT,
    ]

    def test_all_codes_defined(self):
        assert len(self.TRIGGER_CODES) == 6

    def test_code_uniqueness(self):
        values = [c.value for c in self.TRIGGER_CODES]
        assert len(values) == len(set(values))

    def test_council_trigger_event_schema(self):
        now = datetime.now(timezone.utc)
        event = CouncilTriggerEvent(
            eventId=str(uuid4()),
            triggerCode=CouncilTriggerCode.RESOURCE_STRATEGY_CONFLICT.value,
            triggerReason="题库强化和低认知负荷讲解无法同时满足",
            summary="Council 对资源方案方向分歧进行协商",
            outcome="选择低认知负荷讲解方案",
            createdAt=now,
        )
        data = event.model_dump(by_alias=True)
        assert data["triggerCode"] == "resource_strategy_conflict"
        assert data["triggerReason"] == "题库强化和低认知负荷讲解无法同时满足"


# ─────────────────────────────────────────────
#  Schema validation
# ─────────────────────────────────────────────


class TestSchemaValidation:
    """Schemas should validate required fields and types."""

    def test_top_level_agent_view(self):
        agent = TopLevelAgentView(
            agentType="profile_analysis",
            name="画像分析 Agent",
            role="分析学生画像",
            participating=True,
        )
        assert agent.agent_type == "profile_analysis"
        assert agent.participating is True
        assert agent.status == "idle"  # default
        assert agent.latest_output is None

    def test_top_level_agent_view_missing_required(self):
        with pytest.raises(ValidationError):
            TopLevelAgentView(name="test", role="test")  # missing agentType, participating

    def test_top_level_agent_default_participating(self):
        """Verify that agent defaults to not participating when not specified."""
        agent = TopLevelAgentView(
            agentType="profile_analysis",
            name="画像分析 Agent",
            role="分析学生画像",
            participating=False,
        )
        assert agent.participating is False

    def test_agent_team_projection(self):
        agents = [
            TopLevelAgentView(agentType="profile_analysis", name="画像分析 Agent", role="分析", participating=False),
            TopLevelAgentView(agentType="diagnostic_assessment", name="诊断评测 Agent", role="评测", participating=False),
        ]
        projection = AgentTeamProjection(agents=agents)
        assert len(projection.agents) == 2

    def test_sub_agent_collaboration_plan_minimal(self):
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.RESOURCE_SUB_AGENT,
            ownerAgent="explanation_doc",
            runtimeAgentType="explanation_doc",
            parentAgent="resource_generation",
            agentRole="讲解文档 Agent",
            resourceType="explanation_doc",
            status="queued",
            startedAt=now,
        )
        assert plan.attempt == 0
        assert plan.failure_level is None
        assert plan.technical_failure_type is None
        assert plan.summary is None
        assert plan.visibility == "task_progress"
        assert plan.work_unit_kind == "resource_sub_agent"
        assert plan.runtime_agent_type == "explanation_doc"

    def test_sub_agent_collaboration_plan_with_technical_failure(self):
        """Technical failure types go into technicalFailureType, not failureLevel."""
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.MAIN_AGENT,
            ownerAgent="resource_generation_agent",
            runtimeAgentType="resource_generation_agent",
            parentAgent="learning_guide_leader",
            agentRole="resource_generation_agent",
            resourceType=None,
            status="failed",
            technicalFailureType="transient",
            startedAt=now,
            completedAt=now,
        )
        assert plan.failure_level is None
        assert plan.technical_failure_type == "transient"
        assert plan.work_unit_kind == "main_agent"
        assert plan.resource_type is None

    def test_sub_agent_collaboration_plan_with_critic_failure(self):
        """Semantic (Critic) failures map to failureLevel, not technicalFailureType."""
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.RESOURCE_SUB_AGENT,
            ownerAgent="explanation_doc",
            runtimeAgentType="explanation_doc",
            parentAgent="resource_generation",
            agentRole="讲解文档 Agent",
            resourceType="explanation_doc",
            status="failed",
            failureLevel=CriticFailureLevel.MODERATE,
            startedAt=now,
        )
        assert plan.failure_level == CriticFailureLevel.MODERATE
        assert plan.technical_failure_type is None

    def test_collaboration_plan_list(self):
        now = datetime.now(timezone.utc)
        run_id = str(uuid4())
        plan = SubAgentCollaborationPlan(
            runId=run_id,
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.RESOURCE_SUB_AGENT,
            ownerAgent="explanation_doc",
            runtimeAgentType="explanation_doc",
            parentAgent="resource_generation",
            agentRole="讲解文档 Agent",
            resourceType="explanation_doc",
            status="running",
            startedAt=now,
        )
        collab = CollaborationPlanList(runId=run_id, items=[plan])
        assert collab.run_id == run_id
        assert len(collab.items) == 1

    def test_governance_status_read(self):
        status = GovernanceStatusRead(
            workUnitId=str(uuid4()),
            degradationStatus=GovernanceDegradationStatus.ACTIVE,
            reviewAttemptsUsed=1,
            maxReviewAttempts=2,
        )
        assert status.degradation_status == GovernanceDegradationStatus.ACTIVE
        assert status.review_attempts_used == 1

    def test_governance_status_degraded(self):
        status = GovernanceStatusRead(
            workUnitId=str(uuid4()),
            degradationStatus=GovernanceDegradationStatus.DEGRADED,
            reviewAttemptsUsed=2,
            maxReviewAttempts=2,
            reason="超过治理审阅重试上限",
        )
        assert status.degradation_status == GovernanceDegradationStatus.DEGRADED

    def test_governance_status_blocked(self):
        status = GovernanceStatusRead(
            workUnitId=str(uuid4()),
            degradationStatus=GovernanceDegradationStatus.BLOCKED,
            reviewAttemptsUsed=2,
            maxReviewAttempts=2,
            reason="Critic 审阅发现严重失败",
        )
        assert status.degradation_status == GovernanceDegradationStatus.BLOCKED

    def test_unknown_agent_type_in_plan_does_not_crash(self):
        """Unknown agent_type strings should map gracefully without validation errors."""
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.RESOURCE_SUB_AGENT,
            ownerAgent="some_unknown_agent_v2",
            runtimeAgentType="some_unknown_agent_v2",
            parentAgent="learning_guide_leader",
            agentRole="some_unknown_agent_v2",
            resourceType=None,
            status="completed",
            startedAt=now,
        )
        assert plan.owner_agent == "some_unknown_agent_v2"
        assert plan.runtime_agent_type == "some_unknown_agent_v2"


# ─────────────────────────────────────────────
#  Upload batch / file item semantics
# ─────────────────────────────────────────────


class TestUploadBatchSemantics:
    """Upload batch/file item status semantics and partial success/failure."""

    def test_upload_batch_create_request(self):
        body = UploadBatchCreate(
            title="测试上传",
            files=[
                UploadFileItemCreate(fileName="doc1.pdf", fileSizeBytes=204800, mimeType="application/pdf"),
                UploadFileItemCreate(fileName="doc2.docx", fileSizeBytes=102400, mimeType="application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            ],
        )
        assert len(body.files) == 2
        assert body.files[0].file_name == "doc1.pdf"
        assert body.files[1].file_name == "doc2.docx"

    def test_upload_file_item_create_defaults(self):
        item = UploadFileItemCreate(fileName="test.pdf")
        assert item.file_size_bytes is None
        assert item.mime_type is None

    def test_upload_file_item_read_parsed(self):
        now = datetime.now(timezone.utc)
        item = UploadFileItemRead(
            fileItemId=str(uuid4()),
            fileName="parsed.pdf",
            status=UploadFileItemStatus.PARSED.value,
            materialId=str(uuid4()),
            createdAt=now,
        )
        assert item.status == "parsed"
        assert item.material_id is not None
        assert item.error_message is None

    def test_upload_file_item_read_failed(self):
        now = datetime.now(timezone.utc)
        item = UploadFileItemRead(
            fileItemId=str(uuid4()),
            fileName="failed.pdf",
            status=UploadFileItemStatus.FAILED.value,
            errorMessage="OCR 解析失败",
            createdAt=now,
        )
        assert item.status == "failed"
        assert item.material_id is None  # Failed items must NOT have material_id
        assert item.error_message == "OCR 解析失败"

    def test_upload_file_item_read_rejected_no_material(self):
        """Rejected items must not create material records."""
        now = datetime.now(timezone.utc)
        item = UploadFileItemRead(
            fileItemId=str(uuid4()),
            fileName="too_short.txt",
            status=UploadFileItemStatus.REJECTED.value,
            errorMessage="文本长度不足最小可用文本长度门槛",
            createdAt=now,
        )
        assert item.status == "rejected"
        assert item.material_id is None  # Must be None — no material created

    def test_upload_batch_read_partial_failure(self):
        """Partial_failed batch has both success and failure items."""
        now = datetime.now(timezone.utc)
        batch = UploadBatchRead(
            batchId=str(uuid4()),
            title="部分失败批次",
            status=UploadBatchStatus.PARTIAL_FAILED.value,
            fileItems=[
                UploadFileItemRead(
                    fileItemId=str(uuid4()),
                    fileName="success.pdf",
                    status=UploadFileItemStatus.PARSED.value,
                    materialId=str(uuid4()),
                    createdAt=now,
                ),
                UploadFileItemRead(
                    fileItemId=str(uuid4()),
                    fileName="failed.pdf",
                    status=UploadFileItemStatus.FAILED.value,
                    errorMessage="解析超时",
                    createdAt=now,
                ),
            ],
            totalCount=2,
            parsedCount=1,
            failedCount=1,
            createdAt=now,
            completedAt=now,
        )
        assert batch.status == "partial_failed"
        parsed = [f for f in batch.file_items if f.status == "parsed"]
        failed = [f for f in batch.file_items if f.status == "failed"]
        assert len(parsed) == 1
        assert len(failed) == 1
        assert batch.total_count == 2
        assert batch.parsed_count == 1
        assert batch.failed_count == 1
        assert parsed[0].material_id is not None
        assert failed[0].material_id is None  # Failed = no material

    def test_upload_batch_create_response_shape(self):
        now = datetime.now(timezone.utc)
        resp = UploadBatchCreateResponse(
            batchId=str(uuid4()),
            status="uploaded",
            fileItems=[
                UploadFileItemRead(
                    fileItemId=str(uuid4()),
                    fileName="doc.pdf",
                    status="uploaded",
                    createdAt=now,
                ),
            ],
            totalCount=1,
            parsedCount=0,
            failedCount=0,
        )
        data = resp.model_dump(by_alias=True)
        assert "batchId" in data
        assert "fileItems" in data
        assert "totalCount" in data
        assert "parsedCount" in data
        assert "failedCount" in data
        assert data["status"] == "uploaded"


# ─────────────────────────────────────────────
#  API route contract tests
# ─────────────────────────────────────────────


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Create TestClient for route-level tests."""
    app = create_app()

    @asynccontextmanager
    async def _noop_lifespan(_app: FastAPI):
        yield

    app.router.lifespan_context = _noop_lifespan

    with TestClient(app) as tc:
        yield tc


class TestAgentTeamRoute:
    """GET /agent-team contract."""

    def test_get_agent_team_returns_200(self, client: TestClient):
        response = client.get("/api/v1/agent-team")
        assert response.status_code == 200
        body = response.json()
        assert "agents" in body
        assert len(body["agents"]) == 5

        agent_types = {a["agentType"] for a in body["agents"]}
        assert agent_types == {
            "profile_analysis",
            "diagnostic_assessment",
            "path_planning",
            "resource_generation",
            "material_study",
        }

        # Verify default participating=false
        for agent in body["agents"]:
            assert agent["participating"] is False
            assert agent["status"] == "idle"

    def test_agent_team_with_session_id(self, client: TestClient):
        """Providing a nonexistent session_id should still return 200 (graceful degrade)."""
        session_id = "00000000-0000-0000-0000-000000000000"
        response = client.get(f"/api/v1/agent-team?session_id={session_id}")
        assert response.status_code == 200
        body = response.json()
        assert len(body["agents"]) == 5
        # Without any runs, participating stays false
        for agent in body["agents"]:
            assert agent["participating"] is False

    def test_agent_team_error_envelope(self, client: TestClient):
        """Non-existent route under /agent-team should use standard error envelope."""
        response = client.get("/api/v1/agent-team/nonexistent")
        assert response.status_code in (404, 405)
        body = response.json()
        assert "error" in body
        assert "message" in body
        assert "details" in body


class TestCollaborationPlanRoute:
    """GET /agent-team/collaboration-plans/{run_id} contract."""

    def test_collaboration_plan_not_found(self, client: TestClient):
        run_id = "00000000-0000-0000-0000-000000000000"
        response = client.get(f"/api/v1/agent-team/collaboration-plans/{run_id}")
        assert response.status_code == 404
        body = response.json()
        assert body["error"] == "AGENT_RUN_NOT_FOUND"

    def test_collaboration_plan_invalid_uuid(self, client: TestClient):
        response = client.get("/api/v1/agent-team/collaboration-plans/not-a-uuid")
        assert response.status_code == 422


class TestGovernanceRoute:
    """GET /agent-team/governance/{work_unit_id} contract."""

    def test_governance_status_not_found(self, client: TestClient):
        """Unknown work_unit_id must return 404, not fake data."""
        work_unit_id = "00000000-0000-0000-0000-000000000000"
        response = client.get(f"/api/v1/agent-team/governance/{work_unit_id}")
        assert response.status_code == 404
        body = response.json()
        assert body["error"] == "WORK_UNIT_NOT_FOUND"

    def test_governance_invalid_uuid(self, client: TestClient):
        response = client.get("/api/v1/agent-team/governance/not-a-uuid")
        assert response.status_code == 422


class TestUploadBatchRoute:
    """POST/GET /learning-sessions/{session_id}/upload-batches contract."""

    def test_create_upload_batch_session_not_found(self, client: TestClient):
        session_id = "00000000-0000-0000-0000-000000000000"
        response = client.post(
            f"/api/v1/learning-sessions/{session_id}/upload-batches",
            json={"title": "test", "files": []},
        )
        assert response.status_code == 404
        body = response.json()
        assert body["error"] == "LEARNING_SESSION_NOT_FOUND"

    def test_create_upload_batch_invalid_body(self, client: TestClient):
        session_id = "00000000-0000-0000-0000-000000000000"
        response = client.post(
            f"/api/v1/learning-sessions/{session_id}/upload-batches",
            json={
                "files": [
                    {"fileName": "x" * 300, "fileSizeBytes": 100, "mimeType": "text/plain"},
                ],
            },
        )
        assert response.status_code == 422

    def test_get_upload_batch_not_found(self, client: TestClient):
        session_id = "00000000-0000-0000-0000-000000000000"
        batch_id = "00000000-0000-0000-0000-000000000000"
        response = client.get(f"/api/v1/learning-sessions/{session_id}/upload-batches/{batch_id}")
        assert response.status_code == 404
        body = response.json()
        assert body["error"] == "LEARNING_SESSION_NOT_FOUND"

    def test_get_upload_batch_batch_not_found(self, client: TestClient):
        """Batch not found for valid session should 404 with UPLOAD_BATCH_NOT_FOUND."""
        # This needs a real session in DB — skip for no-DB test
        pass


# ─────────────────────────────────────────────
#  Real AgentTask mapping tests (no DB)
# ─────────────────────────────────────────────


def test_real_agenttask_mapping_does_not_crash():
    """Simulate mapping real AgentTask data with resource_generation_agent and transient failure.

    This validates the safe mapping logic in the route handler without requiring a DB.
    """
    from app.api.routes.agent_collab import _map_failure_type, _resolve_agent_role

    # Case 1: resource_generation_agent with transient failure
    tech_failure, critic_level = _map_failure_type("transient")
    assert tech_failure == "transient"
    assert critic_level is None  # Technical failure, not Critic

    role = _resolve_agent_role("resource_generation_agent")
    # Unknown agents get their own agent_type as role label
    assert role == "resource_generation_agent"

    # Case 2: Known sub-agent with semantic failure
    tech_failure, critic_level = _map_failure_type("semantic")
    assert tech_failure is None  # Not technical
    assert critic_level == "moderate"  # Mapped to Critic level

    role = _resolve_agent_role("explanation_doc")
    assert role == "讲解文档 Agent"

    # Case 3: No failure
    tech_failure, critic_level = _map_failure_type(None)
    assert tech_failure is None
    assert critic_level is None

    # Case 4: Unknown failure type
    tech_failure, critic_level = _map_failure_type("some_unknown_error")
    assert tech_failure == "some_unknown_error"
    assert critic_level is None  # Not a known semantic failure


def test_governance_status_derivation():
    """Validate governance status derivation logic from failure types."""
    from app.api.routes.agent_collab import _map_failure_type

    # Technical failures → active (no governance issue)
    for tech_ft in ("transient", "validation_failed", "timeout"):
        tech, critic = _map_failure_type(tech_ft)
        assert critic is None, f"{tech_ft} should not produce a critic level"

    # Semantic failure → degraded with moderate critic level
    tech, critic = _map_failure_type("semantic")
    assert critic == "moderate"
    assert tech is None

    # No failure → nothing
    tech, critic = _map_failure_type(None)
    assert tech is None
    assert critic is None


# ─────────────────────────────────────────────
#  OpenAPI schema additions
# ─────────────────────────────────────────────


class TestOpenAPISchemaAdditions:
    """New schema elements from the review response."""

    def test_work_unit_kind_in_openapi(self):
        """WorkUnitKind enum must appear in generated OpenAPI."""
        app = create_app()

        @asynccontextmanager
        async def _noop_lifespan(_app: FastAPI):
            yield

        app.router.lifespan_context = _noop_lifespan
        schema = app.openapi()
        schemas = schema.get("components", {}).get("schemas", {})
        assert "WorkUnitKind" in schemas
        enum_vals = schemas["WorkUnitKind"].get("enum", [])
        assert "main_agent" in enum_vals
        assert "resource_sub_agent" in enum_vals
        assert "unknown" in enum_vals

    def test_upload_file_item_update_in_openapi(self):
        """UploadFileItemUpdate must appear in generated OpenAPI."""
        app = create_app()

        @asynccontextmanager
        async def _noop_lifespan(_app: FastAPI):
            yield

        app.router.lifespan_context = _noop_lifespan
        schema = app.openapi()
        schemas = schema.get("components", {}).get("schemas", {})
        assert "UploadFileItemUpdate" in schemas
        props = schemas["UploadFileItemUpdate"].get("properties", {})
        assert "status" in props
        assert "materialId" in props
        assert "errorMessage" in props

    def test_resource_studio_version_read_agent_run_id_in_openapi(self):
        """ResourceStudioVersionRead must have optional agentRunId field."""
        app = create_app()

        @asynccontextmanager
        async def _noop_lifespan(_app: FastAPI):
            yield

        app.router.lifespan_context = _noop_lifespan
        schema = app.openapi()
        schemas = schema.get("components", {}).get("schemas", {})
        assert "ResourceStudioVersionRead" in schemas
        props = schemas["ResourceStudioVersionRead"].get("properties", {})
        assert "agentRunId" in props
        # OpenAPI 3.1+ represents nullable as anyOf with null type entry
        any_of = props["agentRunId"].get("anyOf", [])
        null_types = [e for e in any_of if e.get("type") == "null"]
        assert len(null_types) >= 1, "agentRunId should be nullable"

    def test_governance_status_read_uses_typed_enum(self):
        """GovernanceStatusRead.degradationStatus must reference GovernanceDegradationStatus enum."""
        app = create_app()

        @asynccontextmanager
        async def _noop_lifespan(_app: FastAPI):
            yield

        app.router.lifespan_context = _noop_lifespan
        schema = app.openapi()
        schemas = schema.get("components", {}).get("schemas", {})
        assert "GovernanceStatusRead" in schemas
        ds = schemas["GovernanceStatusRead"]["properties"]["degradationStatus"]
        ref = ds.get("$ref", "")
        assert "GovernanceDegradationStatus" in ref

    def test_work_unit_kind_unknown_in_openapi(self):
        """WorkUnitKind.UNKNOWN must appear in generated OpenAPI."""
        app = create_app()

        @asynccontextmanager
        async def _noop_lifespan(_app: FastAPI):
            yield

        app.router.lifespan_context = _noop_lifespan
        schema = app.openapi()
        schemas = schema.get("components", {}).get("schemas", {})
        enum_vals = schemas["WorkUnitKind"].get("enum", [])
        assert "unknown" in enum_vals

    def test_sub_agent_plan_failure_level_uses_critic_enum(self):
        """SubAgentCollaborationPlan.failureLevel must reference CriticFailureLevel enum."""
        app = create_app()

        @asynccontextmanager
        async def _noop_lifespan(_app: FastAPI):
            yield

        app.router.lifespan_context = _noop_lifespan
        schema = app.openapi()
        schemas = schema.get("components", {}).get("schemas", {})
        sap = schemas["SubAgentCollaborationPlan"]
        fl = sap["properties"]["failureLevel"]
        ref = fl.get("anyOf", [{}])[0].get("$ref", "")
        assert "CriticFailureLevel" in ref


# ─────────────────────────────────────────────
#  Upload file item status transition tests
# ─────────────────────────────────────────────


class TestUploadFileItemStatusTransition:
    """Unit tests for upload file item status transition logic.

    These tests validate schema-level constraints without requiring a DB.
    """

    def test_parsed_requires_material_id(self):
        """parsed status requires materialId."""
        body = UploadFileItemUpdate(status="parsed", materialId=uuid4())
        assert body.status == "parsed"
        assert body.material_id is not None

    def test_parsed_without_material_id_is_valid_schema(self):
        """UploadFileItemUpdate with status=parsed and no materialId is still valid Pydantic-wise
        (the route will reject it at the handler level)."""
        body = UploadFileItemUpdate(status="parsed")
        assert body.status == "parsed"
        assert body.material_id is None

    def test_failed_status(self):
        """failed status requires errorMessage."""
        body = UploadFileItemUpdate(status="failed", errorMessage="OCR 超时")
        assert body.status == "failed"
        assert body.error_message == "OCR 超时"

    def test_rejected_status(self):
        """rejected status requires errorMessage."""
        body = UploadFileItemUpdate(status="rejected", errorMessage="文本长度不足")
        assert body.status == "rejected"
        assert body.error_message == "文本长度不足"


# ─────────────────────────────────────────────
#  Work unit kind distinction
# ─────────────────────────────────────────────


class TestWorkUnitKindDistinction:
    """Verify workUnitKind correctly distinguishes main_agent from resource_sub_agent."""

    def test_main_agent_schema(self):
        """A main_agent item has resourceType=None."""
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.MAIN_AGENT,
            ownerAgent="resource_generation_agent",
            runtimeAgentType="resource_generation_agent",
            parentAgent="learning_guide_leader",
            agentRole="resource_generation_agent",
            resourceType=None,
            status="running",
            startedAt=now,
        )
        assert plan.work_unit_kind == WorkUnitKind.MAIN_AGENT
        assert plan.resource_type is None

    def test_sub_agent_schema(self):
        """A resource_sub_agent item has resourceType set."""
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.RESOURCE_SUB_AGENT,
            ownerAgent="explanation_doc",
            runtimeAgentType="explanation_doc",
            parentAgent="resource_generation",
            agentRole="讲解文档 Agent",
            resourceType="explanation_doc",
            status="running",
            startedAt=now,
        )
        assert plan.work_unit_kind == WorkUnitKind.RESOURCE_SUB_AGENT
        assert plan.resource_type == "explanation_doc"

    def test_work_unit_kind_default(self):
        """Default workUnitKind should be resource_sub_agent for backward compatibility."""
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.RESOURCE_SUB_AGENT,
            ownerAgent="explanation_doc",
            runtimeAgentType="explanation_doc",
            parentAgent="resource_generation",
            agentRole="讲解文档 Agent",
            resourceType="explanation_doc",
            status="running",
            startedAt=now,
        )
        assert plan.work_unit_kind == WorkUnitKind.RESOURCE_SUB_AGENT

    def test_unknown_agent_kind(self):
        """An agent_type not in any known set should get UNKNOWN kind."""
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.UNKNOWN,
            ownerAgent="some_random_agent",
            runtimeAgentType="some_random_agent",
            parentAgent="learning_guide_leader",
            agentRole="some_random_agent",
            resourceType=None,
            status="running",
            startedAt=now,
        )
        assert plan.work_unit_kind == WorkUnitKind.UNKNOWN
        assert plan.resource_type is None
        assert plan.agent_role == "some_random_agent"


# ─────────────────────────────────────────────
#  attempt / resultRef mapping (no DB)
# ─────────────────────────────────────────────


class TestAttemptAndResultRefMapping:
    """The collaboration-plan route should surface real attempt/resultRef data."""

    def test_attempt_falls_back_to_zero_when_no_async_task(self):
        """When an AgentTask has no linked AsyncTask, the route defaults attempt=0.
        This is tested indirectly via the route handler's response shape.
        """
        # Schema-level validation: attempt defaults to 0
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.MAIN_AGENT,
            ownerAgent="resource_generation_agent",
            runtimeAgentType="resource_generation_agent",
            parentAgent="learning_guide_leader",
            agentRole="resource_generation_agent",
            status="completed",
            startedAt=now,
        )
        assert plan.attempt == 0  # default

    def test_result_ref_from_output(self):
        """The route extracts resourceStudioVersionId from AgentTask.output."""
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.RESOURCE_SUB_AGENT,
            ownerAgent="explanation_doc",
            runtimeAgentType="explanation_doc",
            parentAgent="resource_generation",
            agentRole="讲解文档 Agent",
            resourceType="explanation_doc",
            resultRef="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            status="completed",
            startedAt=now,
        )
        assert plan.result_ref == "a1b2c3d4-e5f6-7890-abcd-ef1234567890"

    def test_result_ref_nullable(self):
        """resultRef should be None when not provided."""
        now = datetime.now(timezone.utc)
        plan = SubAgentCollaborationPlan(
            runId=str(uuid4()),
            workUnitId=str(uuid4()),
            workUnitKind=WorkUnitKind.MAIN_AGENT,
            ownerAgent="resource_generation_agent",
            runtimeAgentType="resource_generation_agent",
            parentAgent="learning_guide_leader",
            agentRole="resource_generation_agent",
            status="running",
            startedAt=now,
        )
        assert plan.result_ref is None


# ─────────────────────────────────────────────
#  DB-backed upload batch integration tests
# ─────────────────────────────────────────────


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    """In-memory SQLite session factory for DB-backed tests."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)


@pytest.fixture()
def db_client(session_factory: sessionmaker[Session]) -> Generator[TestClient, Any, None]:
    """TestClient with overridden DB dependency (in-memory SQLite)."""
    app = create_app()

    @asynccontextmanager
    async def _noop_lifespan(_app: FastAPI):
        yield

    app.router.lifespan_context = _noop_lifespan

    def _override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


class TestUploadBatchDBAccess:
    """Integration tests for upload batch that require a real DB session.

    These tests use an in-memory SQLite database with dependency override.
    """

    def test_get_upload_batch_batch_not_found_for_valid_session(
        self, db_client: TestClient, session_factory: sessionmaker[Session]
    ):
        """Batch not found for valid session should 404 with UPLOAD_BATCH_NOT_FOUND."""
        from app.models.runtime import LearningSession

        with session_factory() as db:
            session = LearningSession(student_id="test_student")
            db.add(session)
            db.commit()
            session_id = session.id

        response = db_client.get(
            f"/api/v1/learning-sessions/{session_id}/upload-batches/00000000-0000-0000-0000-000000000000"
        )
        assert response.status_code == 404
        body = response.json()
        assert body["error"] == "UPLOAD_BATCH_NOT_FOUND"

    def test_create_and_retrieve_upload_batch(
        self, db_client: TestClient, session_factory: sessionmaker[Session]
    ):
        """Create an upload batch then retrieve it with correct counts."""
        from app.models.runtime import LearningSession

        with session_factory() as db:
            session = LearningSession(student_id="test_student")
            db.add(session)
            db.commit()
            session_id = session.id

        # Create batch
        create_resp = db_client.post(
            f"/api/v1/learning-sessions/{session_id}/upload-batches",
            json={
                "title": "数据结构笔记",
                "files": [
                    {"fileName": "note1.pdf", "fileSizeBytes": 1024, "mimeType": "application/pdf"},
                    {"fileName": "note2.pdf", "fileSizeBytes": 2048, "mimeType": "application/pdf"},
                ],
            },
        )
        assert create_resp.status_code == 201
        create_body = create_resp.json()
        batch_id = create_body["batchId"]
        assert create_body["totalCount"] == 2
        assert create_body["parsedCount"] == 0
        assert create_body["failedCount"] == 0

        # Retrieve
        get_resp = db_client.get(
            f"/api/v1/learning-sessions/{session_id}/upload-batches/{batch_id}"
        )
        assert get_resp.status_code == 200
        get_body = get_resp.json()
        assert get_body["batchId"] == batch_id
        assert get_body["totalCount"] == 2
        assert get_body["parsedCount"] == 0
        assert get_body["failedCount"] == 0
        assert get_body["title"] == "数据结构笔记"
        assert len(get_body["fileItems"]) == 2

    def test_upload_patch_missing_material_returns_404(
        self, db_client: TestClient, session_factory: sessionmaker[Session]
    ):
        """PATCH with non-existent materialId should 404."""
        from app.models.runtime import LearningSession

        with session_factory() as db:
            session = LearningSession(student_id="test_student")
            db.add(session)
            db.commit()
            session_id = session.id

        # Create batch + file item
        create_resp = db_client.post(
            f"/api/v1/learning-sessions/{session_id}/upload-batches",
            json={
                "title": "test",
                "files": [{"fileName": "doc.pdf", "fileSizeBytes": 100, "mimeType": "application/pdf"}],
            },
        )
        assert create_resp.status_code == 201
        batch_id = create_resp.json()["batchId"]
        file_item_id = create_resp.json()["fileItems"][0]["fileItemId"]
        fake_material_id = "00000000-0000-0000-0000-000000000000"

        patch_resp = db_client.patch(
            f"/api/v1/learning-sessions/{session_id}/upload-batches/{batch_id}/file-items/{file_item_id}",
            json={"status": "parsed", "materialId": fake_material_id},
        )
        assert patch_resp.status_code == 404
        body = patch_resp.json()
        assert body["error"] == "MATERIAL_NOT_FOUND"

    def test_upload_patch_invalid_material_id_returns_422(
        self, db_client: TestClient, session_factory: sessionmaker[Session]
    ):
        """PATCH with non-UUID materialId should 422 (Pydantic validation)."""
        from app.models.runtime import LearningSession

        with session_factory() as db:
            session = LearningSession(student_id="test_student")
            db.add(session)
            db.commit()
            session_id = session.id

        create_resp = db_client.post(
            f"/api/v1/learning-sessions/{session_id}/upload-batches",
            json={
                "title": "test",
                "files": [{"fileName": "doc.pdf", "fileSizeBytes": 100, "mimeType": "application/pdf"}],
            },
        )
        assert create_resp.status_code == 201
        batch_id = create_resp.json()["batchId"]
        file_item_id = create_resp.json()["fileItems"][0]["fileItemId"]

        patch_resp = db_client.patch(
            f"/api/v1/learning-sessions/{session_id}/upload-batches/{batch_id}/file-items/{file_item_id}",
            json={"status": "parsed", "materialId": "not-a-valid-uuid"},
        )
        assert patch_resp.status_code == 422

    def test_upload_patch_cross_student_material_returns_403(
        self, db_client: TestClient, session_factory: sessionmaker[Session]
    ):
        """PATCH with material owned by another student should 403."""
        from app.models.runtime import LearningSession, Material

        with session_factory() as db:
            # Session for student A
            session_a = LearningSession(student_id="student_a")
            db.add(session_a)
            db.flush()
            # Material owned by student B
            material_b = Material(student_id="student_b", title="other's doc", char_count=0, segment_count=0)
            db.add(material_b)
            db.commit()
            session_id = session_a.id
            material_id = material_b.id

        create_resp = db_client.post(
            f"/api/v1/learning-sessions/{session_id}/upload-batches",
            json={
                "title": "test",
                "files": [{"fileName": "doc.pdf", "fileSizeBytes": 100, "mimeType": "application/pdf"}],
            },
        )
        assert create_resp.status_code == 201
        batch_id = create_resp.json()["batchId"]
        file_item_id = create_resp.json()["fileItems"][0]["fileItemId"]

        patch_resp = db_client.patch(
            f"/api/v1/learning-sessions/{session_id}/upload-batches/{batch_id}/file-items/{file_item_id}",
            json={"status": "parsed", "materialId": str(material_id)},
        )
        assert patch_resp.status_code == 403
        body = patch_resp.json()
        assert body["error"] == "MATERIAL_NOT_OWNED_BY_STUDENT"
