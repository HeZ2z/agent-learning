"""Resource Studio API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ── Citation ─────────────────────────────────────────────────────────

class StudioCitationLocator(BaseModel):
    kind: str  # "segment"
    source_id: str = Field(alias="sourceId")
    segment_id: str = Field(alias="segmentId")
    model_config = ConfigDict(populate_by_name=True)


class StudioCitation(BaseModel):
    citation_id: str = Field(alias="citationId")
    source_type: str = Field(alias="sourceType")
    source_ref: str = Field(alias="sourceRef")
    label: str
    snippet: str
    locator: StudioCitationLocator
    model_config = ConfigDict(populate_by_name=True)


# ── Version ──────────────────────────────────────────────────────────

class ResourceStudioVersionRead(BaseModel):
    version_id: str = Field(alias="versionId")
    type: str
    version: int
    status: str
    title: str
    content: dict[str, Any] | None = None
    citations: list[StudioCitation] | None = None
    generation_source: str | None = Field(alias="generationSource", default=None)
    agent_run_id: str | None = Field(alias="agentRunId", default=None)
    created_at: datetime = Field(alias="createdAt")
    model_config = ConfigDict(populate_by_name=True)


class ResourceStudioVersionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=80)
    prompt: str | None = Field(default=None, max_length=2000)
    source_message_id: str | None = Field(alias="sourceMessageId", default=None)
    model_config = ConfigDict(populate_by_name=True)


class ResourceStudioAsyncVersionCreateResponse(BaseModel):
    agent_run_id: str = Field(alias="agentRunId")
    status: str
    events_url: str = Field(alias="eventsUrl")
    model_config = ConfigDict(populate_by_name=True)


class ResourceStudioVersionUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=80)

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("title must not be blank")
        return stripped


class ResourceStudioVersionFeedbackCreate(BaseModel):
    helpfulness: str | None = Field(default=None, max_length=32)
    perceived_difficulty: str | None = Field(alias="perceivedDifficulty", default=None, max_length=64)
    quality_issues: list[str] = Field(alias="qualityIssues", default_factory=list, max_length=10)
    comment: str | None = Field(default=None, max_length=1000)
    model_config = ConfigDict(populate_by_name=True)


class ResourceStudioVersionFeedbackRead(BaseModel):
    id: str
    learning_session_id: str = Field(alias="learningSessionId")
    learning_path_node_id: str = Field(alias="learningPathNodeId")
    resource_type: str = Field(alias="resourceType")
    version_id: str = Field(alias="versionId")
    helpfulness: str | None = None
    perceived_difficulty: str | None = Field(alias="perceivedDifficulty", default=None)
    quality_issues: list[str] = Field(alias="qualityIssues", default_factory=list)
    comment: str
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    model_config = ConfigDict(populate_by_name=True)


# ── Item (one resource type in the studio) ───────────────────────────

class ResourceStudioItemRead(BaseModel):
    type: str
    status: str  # "not_generated" | "ready"
    recommended: bool = False
    recommendation_reason: str | None = Field(alias="recommendationReason", default=None)
    current_version: ResourceStudioVersionRead | None = Field(alias="currentVersion", default=None)
    version_count: int = Field(alias="versionCount", default=0)
    model_config = ConfigDict(populate_by_name=True)


# ── Studio View ──────────────────────────────────────────────────────

class ResourceStudioView(BaseModel):
    node_id: str = Field(alias="nodeId")
    items: list[ResourceStudioItemRead]
    model_config = ConfigDict(populate_by_name=True)


# ── Version List (paginated) ─────────────────────────────────────────

class ResourceStudioVersionList(BaseModel):
    items: list[ResourceStudioVersionRead]
    total: int
    limit: int
    offset: int
    model_config = ConfigDict(populate_by_name=True)


# ── Knowledge Structure Content ──────────────────────────────────────

class KnowledgeStructureNode(BaseModel):
    id: str
    label: str
    kind: str  # "current_node" | "prerequisite" | "next_node" | "related_node"
    module: str
    knowledge_node_refs: list[str] = Field(alias="knowledgeNodeRefs", default_factory=list)
    summary: str | None = None
    model_config = ConfigDict(populate_by_name=True)


class KnowledgeStructureEdge(BaseModel):
    id: str
    source: str
    target: str
    relation: str  # "prerequisite" | "next_learning_node" | "related"
    label: str | None = None
    model_config = ConfigDict(populate_by_name=True)


class KnowledgeStructureContent(BaseModel):
    focus_node_id: str = Field(alias="focusNodeId")
    nodes: list[KnowledgeStructureNode]
    edges: list[KnowledgeStructureEdge]
    model_config = ConfigDict(populate_by_name=True)
