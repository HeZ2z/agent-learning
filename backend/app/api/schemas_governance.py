"""Governance API schemas for Critic/Council governance review."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CriticReviewResult(BaseModel):
    """单个 Critic 审阅结果。"""
    perspective: str  # "fact_consistency" | "resource_usability"
    hard_constraint_result: str = Field(alias="hardConstraintResult", default="passed")
    fact_accuracy: str = Field(alias="factAccuracy", default="passed")
    resource_quality: str = Field(alias="resourceQuality", default="passed")
    student_fit: str = Field(alias="studentFit", default="passed")
    confidence: float = 0.0
    findings: list[dict[str, Any]] = Field(default_factory=list)
    failure_level: str | None = Field(default=None)
    revision_decision: str = Field(alias="revisionDecision", default="pass")
    needs_council: bool = Field(alias="needsCouncil", default=False)
    evidence_refs: list[str] = Field(alias="evidenceRefs", default_factory=list)
    model_config = ConfigDict(populate_by_name=True)


class GovernanceReviewRead(BaseModel):
    """治理审阅记录投影。"""
    review_id: str = Field(alias="reviewId")
    resource_version_id: str = Field(alias="resourceVersionId")
    agent_run_id: str = Field(alias="agentRunId")
    council_task_id: str | None = Field(alias="councilTaskId", default=None)
    attempt: int
    status: str
    failure_level: str | None = Field(default=None)
    revision_decision: str | None = Field(alias="revisionDecision", default=None)
    reviewed_content_hash: str | None = Field(alias="reviewedContentHash", default=None)
    created_at: datetime = Field(alias="createdAt")
    completed_at: datetime | None = Field(alias="completedAt", default=None)
    findings: dict[str, Any] | None = None
    council_decision: dict[str, Any] | None = Field(alias="councilDecision", default=None)
    model_config = ConfigDict(populate_by_name=True)


class GovernanceResourceVersionRead(BaseModel):
    """资源版本治理状态投影。"""
    version_id: str = Field(alias="versionId")
    resource_type: str = Field(alias="resourceType")
    version: int
    generation_status: str = Field(alias="generationStatus")
    governance_status: str = Field(alias="governanceStatus")
    revision_number: int = Field(alias="revisionNumber", default=0)
    parent_version_id: str | None = Field(alias="parentVersionId", default=None)
    content_hash: str | None = Field(alias="contentHash", default=None)
    title: str
    latest_review: GovernanceReviewRead | None = Field(alias="latestReview", default=None)
    created_at: datetime = Field(alias="createdAt")
    model_config = ConfigDict(populate_by_name=True)


class GovernanceReviewTimelineEvent(BaseModel):
    """治理审阅时间线事件。"""
    event_type: str = Field(alias="eventType")
    agent: str
    action: str
    summary: str
    created_at: datetime = Field(alias="createdAt")
    model_config = ConfigDict(populate_by_name=True)


class GovernanceReviewTimeline(BaseModel):
    """治理审阅时间线。"""
    review_id: str = Field(alias="reviewId")
    events: list[GovernanceReviewTimelineEvent] = Field(default_factory=list)
    model_config = ConfigDict(populate_by_name=True)
