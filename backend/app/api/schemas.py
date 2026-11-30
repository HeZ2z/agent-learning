"""Public API response models.

These models keep the FastAPI OpenAPI schema aligned with the JSON projections
returned by the learning loop services. They intentionally describe the public
contract rather than mirroring ORM models.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class FlexibleApiModel(ApiModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class ErrorResponse(ApiModel):
    error: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(ApiModel):
    status: Literal["ok"]


class DatabaseHealthResponse(ApiModel):
    status: Literal["ok", "error"]
    database: str


class JudgeHealthResponse(ApiModel):
    """Read-only readiness payload for code-lab judging."""

    status: Literal["healthy", "degraded", "unavailable"]
    piston_reachable: bool
    configured_runtime: str
    runtime_installed: bool
    piston_version: str | None = None
    latency_ms: int
    error: str | None = None


class LearningResourceItemView(FlexibleApiModel):
    resource_item_id: str = Field(alias="resourceItemId")
    type: str
    title: str
    source_refs: list[str] = Field(alias="sourceRefs")
    completion_status: str = Field(alias="completionStatus")


class LearningPackView(ApiModel):
    learning_pack_id: str = Field(alias="learningPackId")
    learning_path_node_id: str = Field(alias="learningPathNodeId")
    status: str
    generation_source: str = Field(alias="generationSource")
    fallback_reason: str | None = Field(None, alias="fallbackReason")
    resources: list[LearningResourceItemView]


class ProfileSignalOption(ApiModel):
    id: str
    label: str


class ProfileSignalsView(ApiModel):
    weak_modules: list[ProfileSignalOption] = Field(default_factory=list, alias="weakModules")
    stuck_point_types: list[ProfileSignalOption] = Field(default_factory=list, alias="stuckPointTypes")


class PathWeaknessAnchorView(ApiModel):
    weak_module_id: str = Field(alias="weakModuleId")
    anchor_path_node_id: str = Field(alias="anchorPathNodeId")
    related_path_node_ids: list[str] = Field(default_factory=list, alias="relatedPathNodeIds")
    anchor_status: Literal["active", "upcoming", "reinforced"] = Field(alias="anchorStatus")
    reason_code: Literal[
        "first_accessible_unfinished_node",
        "first_upcoming_unfinished_node",
        "last_completed_related_node",
    ] = Field(alias="reasonCode")
    reason: str


class LearningSessionView(ApiModel):
    session_id: str = Field(alias="sessionId")
    student_id: str = Field(alias="studentId")
    state: str
    current_profile_id: str | None = Field(None, alias="currentProfileId")
    current_learning_path_id: str | None = Field(None, alias="currentLearningPathId")
    current_learning_pack: LearningPackView | None = Field(None, alias="currentLearningPack")
    next_action: str = Field(alias="nextAction")
    next_action_target_node_id: str | None = Field(None, alias="nextActionTargetNodeId")
    capabilities: dict[str, bool] = Field(default_factory=dict)
    path_nodes: list[dict[str, Any]] = Field(default_factory=list, alias="pathNodes")
    profile_signals: ProfileSignalsView = Field(default_factory=ProfileSignalsView, alias="profileSignals")
    path_weakness_anchors: list[PathWeaknessAnchorView] = Field(default_factory=list, alias="pathWeaknessAnchors")
    profiling_provider: str | None = Field(None, alias="profilingProvider")


class PathNodeView(ApiModel):
    id: str
    title: str
    module: str
    status: str
    accessible: bool
    track: str
    best_score: int | None = Field(None, alias="bestScore")


class OpenPathNodeResponse(ApiModel):
    node: PathNodeView
    session: LearningSessionView


class DiagnosisOptionView(ApiModel):
    value: str
    label: str


class DiagnosisQuestionView(ApiModel):
    question_id: str = Field(alias="questionId")
    module: str
    knowledge_point_id: str = Field(alias="knowledgePointId")
    question_type: str = Field(alias="questionType")
    prompt: str
    options: list[DiagnosisOptionView]
    tags: list[str]
    difficulty: str


class DiagnosisQuestionsResponse(ApiModel):
    questions: list[DiagnosisQuestionView]


class TaskView(FlexibleApiModel):
    task_id: str = Field(alias="taskId")
    kind: str
    status: str
    stage: str
    message: str


class CodeLabSubmissionView(FlexibleApiModel):
    submission_id: str = Field(alias="submissionId")
    status: str
    passed: bool | None
    failed_cases: list[str] = Field(alias="failedCases")
    error_mode_tags: list[str] = Field(alias="errorModeTags")
    style_hints: list[str] = Field(alias="styleHints")
    source_refs: list[str] = Field(alias="sourceRefs")


# Shared error responses for OpenAPI documentation
COMMON_ERROR_RESPONSES: dict[int, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "Resource not found"},
    409: {"model": ErrorResponse, "description": "Conflict with current session state"},
    422: {"model": ErrorResponse, "description": "Validation failed"},
    503: {"model": ErrorResponse, "description": "Service capability unavailable"},
}


class WorkspaceResponse(FlexibleApiModel):
    session: LearningSessionView
    knowledge_panel: dict[str, Any] = Field(alias="knowledgePanel")
    resource_panel: dict[str, Any] = Field(alias="resourcePanel")
    action_state: dict[str, Any] = Field(alias="actionState")
    node_summary: dict[str, Any] | None = Field(None, alias="nodeSummary")
    practice_panel: dict[str, Any] | None = Field(None, alias="practicePanel")
    feedback_state: dict[str, Any] | None = Field(None, alias="feedbackState")
