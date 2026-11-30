"""Agent runtime API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AgentTaskRead(BaseModel):
    id: str
    agent_type: str = Field(alias="agentType")
    task_name: str = Field(alias="taskName")
    status: str
    async_task_id: str | None = Field(alias="asyncTaskId", default=None)
    output: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] = Field(default_factory=dict)
    model_config = ConfigDict(populate_by_name=True)


class AgentRunRead(BaseModel):
    id: str
    learning_session_id: str = Field(alias="learningSessionId")
    learning_path_node_id: str | None = Field(alias="learningPathNodeId", default=None)
    trigger_type: str = Field(alias="triggerType")
    run_intent: str = Field(alias="runIntent")
    mutation_scope: str = Field(alias="mutationScope")
    status: str
    outcome_type: str | None = Field(alias="outcomeType", default=None)
    failure_type: str | None = Field(alias="failureType", default=None)
    failure_summary: str | None = Field(alias="failureSummary", default=None)
    created_at: datetime = Field(alias="createdAt")
    started_at: datetime | None = Field(alias="startedAt", default=None)
    completed_at: datetime | None = Field(alias="completedAt", default=None)
    model_config = ConfigDict(populate_by_name=True)


class AgentRunTasksRead(BaseModel):
    items: list[AgentTaskRead]
    model_config = ConfigDict(populate_by_name=True)


class NodeConversationMessageRead(BaseModel):
    id: str
    role: str
    content: str
    status: str
    finish_reason: str | None = Field(alias="finishReason", default=None)
    source_refs: list[dict[str, Any]] = Field(alias="sourceRefs", default_factory=list)
    agent_run_id: str | None = Field(alias="agentRunId", default=None)
    created_at: datetime = Field(alias="createdAt")
    model_config = ConfigDict(populate_by_name=True)


class NodeConversationRead(BaseModel):
    conversation_id: str = Field(alias="conversationId")
    learning_session_id: str = Field(alias="learningSessionId")
    learning_path_node_id: str = Field(alias="learningPathNodeId")
    messages: list[NodeConversationMessageRead]
    model_config = ConfigDict(populate_by_name=True)
