# Implementation Plan: 真实建档最小实现

> **历史状态说明**：本文档追溯 v0.1 从"固定演示学习包"到 `POST /profiling-submissions` 真实建档的过渡实现。当前建档流程已成主链路一部分（`POST /identity` → path page → profiling → diagnosis → path → learning）。
>
> 文中 `demo_student`、`LearnPage` 等引用属于当时实现上下文，保留供历史追溯，**不应作为当前验收的唯一依据**。当前路由模型见 `frontend/README.md`，身份 seam 见 ADR-0020。

## Overview

把当前硬编码的 `create_starter_learning_session()` 拆成真实建档入口：

```text
POST /api/v1/learning-sessions
  -> 只创建 LearningSession
  -> state=IDLE
  -> nextAction=submit_profiling

POST /api/v1/learning-sessions/{sessionId}/profiling-submissions
  -> 持久化 ProfilingSubmission
  -> RuleBasedProfileAnalysisService 生成 StudentProfile(v1)
  -> 生成已验收的 preorder LearningPath/LearningPack
  -> state=AWAITING_FEEDBACK
  -> nextAction=submit_code_lab
```

本计划只做真实建档最小实现，不接快速诊断、不接真实模型、不做五个主路径模块的动态路径规划。

## Current Facts

- `LearningSessionState` 已包含 `IDLE` 和 `AWAITING_FEEDBACK`，定义在 `backend/app/models/runtime.py:39`。
- `LearningSession` 已有 `current_profile_id`、`current_learning_path_id`、`current_learning_pack_id` 指针，定义从 `backend/app/models/runtime.py:155` 开始。
- `StudentProfile` 版本化模型已存在，定义从 `backend/app/models/runtime.py:229` 开始。
- 当前 `create_starter_learning_session()` 在 `backend/app/services/learning_sessions.py:83` 一次性创建会话、画像、路径、节点、学习包和资源。
- 当前 `get_learning_session_view()` 在 `backend/app/services/learning_sessions.py:163` 返回会话投影。
- 当前 `compute_next_action()` 在 `backend/app/services/learning_sessions.py:232` 只覆盖 code_lab 后的学习向导动作。
- 当前 `POST /learning-sessions` 路由在 `backend/app/api/routes/learning_sessions.py:95`，只接收 `studentId`。
- 当前前端起始页在 `frontend/src/pages/StartPage.tsx:82` 创建会话后直接进入学习页。
- 当前学习页已支持 `nextAction`、错题卡点解析、资源完成、节点反馈和闭环完成展示，相关逻辑在 `frontend/src/pages/LearnPage.tsx:187` 和 `frontend/src/pages/LearnPage.tsx:708`。

## Requirements Summary

1. `POST /learning-sessions` 只创建 **学习会话**，不创建画像、路径、学习包或资源项。
2. 新建会话的投影必须返回：

   ```json
   {
     "state": "IDLE",
     "currentProfileId": null,
     "currentLearningPathId": null,
     "currentLearningPack": null,
     "nextAction": "submit_profiling"
   }
   ```

3. 新增 `POST /learning-sessions/{sessionId}/profiling-submissions`，接收固定结构的 **建档问卷**。
4. 建档提交必须持久化为 `ProfilingSubmission`，作为 **建档画像证据**。
5. 只有 `ProfileAnalysisService` 边界可以把建档证据转成 `StudentProfileDraft`；v0.1 用确定性本地规则实现。
6. 建档成功同步创建 `StudentProfile(v1)`、第一条 `LearningPath`、第一个 `LearningPathNode`、第一个 `LearningPack` 和已验收的 preorder 资源。
7. 建档只允许在 `IDLE` 且无当前画像/路径/学习包时提交一次；重复提交返回 `409`。
8. 当前只支持建档驱动进入 `tree_binary_tree` preorder 闭环；选择其他合法主路径模块返回 `422 PROFILING_MODULE_NOT_AVAILABLE`。
9. 建档后不进入快速诊断，`nextAction` 直接变为 `submit_code_lab`。
10. 已验收的 code_lab -> mistake_analysis -> node_feedback 闭环不能回退。

## API Contract

### Create Learning Session

```text
POST /api/v1/learning-sessions
```

Request:

```json
{
  "studentId": "demo_student"
}
```

Response `201 Created`:

```json
{
  "sessionId": "...",
  "studentId": "demo_student",
  "state": "IDLE",
  "currentProfileId": null,
  "currentLearningPathId": null,
  "currentLearningPack": null,
  "nextAction": "submit_profiling"
}
```

### Submit Profiling

```text
POST /api/v1/learning-sessions/{sessionId}/profiling-submissions
```

Request:

```json
{
  "goal": {
    "exam": "408",
    "targetStage": "data_structure_review",
    "targetDate": null
  },
  "selfAssessment": {
    "weakModules": ["tree_binary_tree"],
    "comfortableModules": ["linear_list"],
    "stuckPointTypes": ["code_implementation", "recursion_understanding"]
  },
  "preferences": {
    "preferredResourceTypes": ["knowledge_card", "code_lab"],
    "pace": "normal",
    "explanationStyle": "step_by_step"
  },
  "constraints": {
    "dailyMinutes": 45
  },
  "notes": ""
}
```

Response `201 Created`:

```json
{
  "profilingSubmissionId": "...",
  "newProfileId": "...",
  "learningPathId": "...",
  "learningPackId": "...",
  "session": {
    "sessionId": "...",
    "studentId": "demo_student",
    "state": "AWAITING_FEEDBACK",
    "currentProfileId": "...",
    "currentLearningPathId": "...",
    "currentLearningPack": {
      "learningPackId": "...",
      "learningPathNodeId": "...",
      "status": "ready",
      "resources": []
    },
    "nextAction": "submit_code_lab"
  }
}
```

### Error Rules

| Case | Status | Error |
| --- | --- | --- |
| Session not found | 404 | `learning session not found` |
| Request shape invalid | 422 | FastAPI/Pydantic validation body |
| Session not in initial profiling state | 409 | `PROFILING_ALREADY_COMPLETED` |
| Legal module but no pack template available | 422 | `PROFILING_MODULE_NOT_AVAILABLE` |

Recommended module-not-available body:

```json
{
  "error": "PROFILING_MODULE_NOT_AVAILABLE",
  "message": "当前演示闭环只支持树与二叉树建档路径。",
  "details": {
    "selectedModules": ["sorting"],
    "currentlyAvailableModules": ["tree_binary_tree"],
    "supportedMainPathModules": [
      "linear_list",
      "stack_queue",
      "string",
      "tree_binary_tree",
      "sorting"
    ]
  }
}
```

## Backend Implementation

### Backend Review Notes Applied

This plan follows the existing backend shape instead of imposing a new architecture:

- Keep route handlers synchronous because the current FastAPI + SQLAlchemy stack uses sync `Session` and sync route functions.
- Keep route handlers thin: Pydantic validation, dependency injection, and HTTP exception mapping only.
- Keep all domain writes in service functions, with one transaction per action.
- Use SQLAlchemy 2 typed ORM style (`Mapped[...]`, `mapped_column(...)`) to match `backend/app/models/runtime.py`.
- Use database constraints for invariants that matter under concurrency; service guards are not the only protection.
- Preserve existing exception protocol: `LookupError` for 404, `LearningSessionConflictError` for 409, and a dedicated validation exception for structured 422 domain validation.

### Phase 1: Schema and Migration

**Files**

- `backend/app/models/runtime.py`
- `backend/app/models/__init__.py`
- `backend/alembic/versions/<new>_add_profiling_submissions.py`
- `backend/sql/README.md`
- new `backend/sql/alembic_head_<date>_0005.sql`

Add `ProfilingSubmission`:

```python
class ProfilingSubmission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "profiling_submissions"
    __table_args__ = (
        UniqueConstraint("learning_session_id", name="uq_profiling_submissions_session"),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=empty_dict, nullable=False)
    derived_profile_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
```

Add relationships only where useful for tests and navigation. Avoid overloading `StudentProfile` with raw evidence JSON. The unique constraint is intentional: v0.1 has exactly one initial profiling submission per learning session. Future re-profiling should use a new resource/action such as profile revisions, not multiple initial profiling submissions.

Migration requirements:

1. Create `profiling_submissions`.
2. Add indexes on `learning_session_id` and `student_id`.
3. Add nullable `derived_profile_id` FK to `student_profiles.id`.
4. Add unique constraint on `learning_session_id`.
5. Regenerate Alembic SQL snapshot and update `backend/sql/README.md`.
6. Do not edit historical SQL snapshots except when regenerating them is explicitly needed for migration consistency; add the new head snapshot for this migration.

### Phase 2: Route Schemas

**File**: `backend/app/api/routes/learning_sessions.py`

Keep route-layer Pydantic schemas near existing `CreateLearningSessionRequest` and `NodeFeedbackRequest`.

Suggested enums:

```python
class MainPathModule(StrEnum):
    LINEAR_LIST = "linear_list"
    STACK_QUEUE = "stack_queue"
    STRING = "string"
    TREE_BINARY_TREE = "tree_binary_tree"
    SORTING = "sorting"


class StuckPointType(StrEnum):
    CODE_IMPLEMENTATION = "code_implementation"
    RECURSION_UNDERSTANDING = "recursion_understanding"
    STEP_DERIVATION = "step_derivation"


class PreferredResourceType(StrEnum):
    PERSONALIZED_NOTE = "personalized_note"
    KNOWLEDGE_CARD = "knowledge_card"
    PRACTICE_QUIZ = "practice_quiz"
    CODE_LAB = "code_lab"
```

Request models:

```python
class ProfilingGoal(BaseModel):
    exam: str = Field("408", max_length=32)
    target_stage: str = Field(alias="targetStage", max_length=64)
    target_date: str | None = Field(None, alias="targetDate", max_length=32)


class ProfilingSelfAssessment(BaseModel):
    weak_modules: list[MainPathModule] = Field(alias="weakModules", min_length=1)
    comfortable_modules: list[MainPathModule] = Field(default_factory=list, alias="comfortableModules")
    stuck_point_types: list[StuckPointType] = Field(default_factory=list, alias="stuckPointTypes")


class ProfilingPreferences(BaseModel):
    preferred_resource_types: list[PreferredResourceType] = Field(
        default_factory=list,
        alias="preferredResourceTypes",
    )
    pace: str = Field("normal", max_length=32)
    explanation_style: str = Field("step_by_step", alias="explanationStyle", max_length=64)


class ProfilingConstraints(BaseModel):
    daily_minutes: int | None = Field(None, alias="dailyMinutes", ge=0, le=600)


class ProfilingSubmissionRequest(BaseModel):
    goal: ProfilingGoal
    self_assessment: ProfilingSelfAssessment = Field(alias="selfAssessment")
    preferences: ProfilingPreferences = Field(default_factory=ProfilingPreferences)
    constraints: ProfilingConstraints = Field(default_factory=ProfilingConstraints)
    notes: str = Field("", max_length=1000)
```

Route:

```python
@router.post(
    "/learning-sessions/{session_id}/profiling-submissions",
    status_code=status.HTTP_201_CREATED,
    response_model=None,
)
def create_profiling_submission(
    session_id: UUID,
    payload: ProfilingSubmissionRequest,
    db: Session = Depends(get_db_session),
    profile_analysis: ProfileAnalysisService = Depends(get_profile_analysis_service),
):
    ...
```

Route responsibilities:

- Parse and validate request shape.
- Map Pydantic request into service dataclass.
- Convert Pydantic enum values to plain strings before storing JSONB evidence.
- Convert `LookupError` to 404.
- Convert `LearningSessionConflictError` to 409.
- Convert `ProfilingSubmissionValidationError` to structured 422 JSON.
- Do not create ORM objects in the route.

Dependency injection:

```python
def get_profile_analysis_service() -> ProfileAnalysisService:
    return RuleBasedProfileAnalysisService()
```

Return structured 422 with `JSONResponse`, not `HTTPException(detail=...)`, when the body must have top-level `error`, `message`, and `details` fields.

Route mapper rule:

```python
def _profiling_submission_input(payload: ProfilingSubmissionRequest) -> ProfilingSubmissionInput:
    data = payload.model_dump(mode="json", by_alias=True)
    return ProfilingSubmissionInput(
        goal=data["goal"],
        self_assessment=data["selfAssessment"],
        preferences=data["preferences"],
        constraints=data["constraints"],
        notes=data["notes"],
    )
```

Using `mode="json"` avoids leaking enum objects into JSONB.

### Phase 3: Service Inputs and Profile Analysis Boundary

**File**: `backend/app/services/profile_analysis.py` (new)

Create dataclasses:

```python
@dataclass(frozen=True)
class ProfilingEvidence:
    goal: Mapping[str, object]
    self_assessment: Mapping[str, object]
    preferences: Mapping[str, object]
    constraints: Mapping[str, object]
    notes: str


@dataclass(frozen=True)
class StudentProfileDraft:
    summary: str
    goals: dict[str, object]
    resource_preferences: dict[str, object]
    weak_modules: list[dict[str, object]]
    stuck_point_types: list[dict[str, object]]
    knowledge_point_mastery: list[dict[str, object]]
    error_mode_stats: dict[str, int]
    style_hint_stats: dict[str, int]
    code_ability: dict[str, object]
    path_planning_hints: dict[str, object]
```

Protocol:

```python
class ProfileAnalysisService(Protocol):
    def create_initial_profile(
        self,
        *,
        student_id: str,
        learning_session_id: UUID,
        evidence: ProfilingEvidence,
        evidence_ref: str,
    ) -> StudentProfileDraft:
        ...
```

Rule-based implementation:

```python
class RuleBasedProfileAnalysisService:
    def create_initial_profile(...) -> StudentProfileDraft:
        ...
```

Rules:

1. `goals` comes from `goal`.
2. `resource_preferences.preferredTypes` comes from `preferences.preferredResourceTypes`.
3. `weak_modules` comes from self-assessed weak modules with conservative confidence, e.g. `0.55`.
4. `stuck_point_types` comes from self-assessed stuck point types with conservative confidence, e.g. `0.5`.
5. If `tree_binary_tree` is selected, seed `knowledgePointMastery` for `KB/tree/preorder_recursive` with conservative mastery/confidence.
6. `error_mode_stats` must use `default_error_mode_stats()` and all values remain zero.
7. `style_hint_stats` must use `default_style_hint_stats()` and all values remain zero.
8. `code_ability.status = "not_measured"`, `evidenceCount = 0`.
9. Include evidence refs such as `profiling_submission:{id}` in profile fields where existing schema supports refs.
10. Do not produce fake diagnosis report refs or code_lab refs.

Backend quality rules:

- This service must not import FastAPI route models.
- This service must not open or commit database transactions.
- This service should be deterministic and side-effect-free so tests can call it directly.
- Unknown enum strings should already be rejected by Pydantic; the analysis service can assume normalized values.

### Phase 4: Split Session Creation from Starter Graph Generation

**File**: `backend/app/services/learning_sessions.py`

Refactor current `create_starter_learning_session()` into smaller functions.

New behavior:

```python
def create_learning_session(db: Session, student_id: str) -> LearningSession:
    learning_session = LearningSession(
        student_id=student_id,
        state=LearningSessionState.IDLE,
    )
    db.add(learning_session)
    db.commit()
    db.refresh(learning_session)
    return learning_session
```

Keep starter graph helpers, but make them consume a real profile:

```python
def _create_preorder_learning_path_and_pack(
    db: Session,
    learning_session: LearningSession,
    profile: StudentProfile,
) -> tuple[LearningPath, LearningPack]:
    ...
```

This helper can reuse existing constants:

- `PREORDER_SOURCE_REFS` from `backend/app/services/learning_sessions.py:50`
- `STARTER_RESOURCES` from `backend/app/services/learning_sessions.py:52`

But it must not create `StudentProfile` itself.

Update `get_learning_session_view()`:

- Continue returning `currentLearningPack: null` when no pack exists.
- Continue returning `currentProfileId: null` and `currentLearningPathId: null` when absent.
- Keep `nextAction` computed by service.

Update `compute_next_action()`:

```python
if learning_session.state == LearningSessionState.IDLE:
    return "submit_profiling"
if learning_session.current_learning_pack_id is None:
    return "submit_profiling"
```

Then keep existing priority checks for post-pack flow:

1. Node completed -> `demo_loop_completed`
2. Uncompleted `mistake_analysis` -> `review_mistake_analysis`
3. No valid code_lab verdict -> `submit_code_lab`
4. Fallthrough -> `submit_node_feedback`

### Phase 5: Profiling Submission Service

**File**: `backend/app/services/learning_sessions.py`

Add service dataclasses or import them from a focused module:

```python
@dataclass(frozen=True)
class ProfilingSubmissionInput:
    goal: dict[str, object]
    self_assessment: dict[str, object]
    preferences: dict[str, object]
    constraints: dict[str, object]
    notes: str
```

Add domain validation error:

```python
class ProfilingSubmissionValidationError(Exception):
    def to_response_body(self) -> dict[str, object]:
        ...
```

Add:

```python
def submit_profiling(
    db: Session,
    session_id: UUID,
    payload: ProfilingSubmissionInput,
    profile_analysis: ProfileAnalysisService,
) -> dict[str, object]:
    ...
```

Transaction steps:

1. Load `LearningSession`; missing -> `LookupError("learning session not found")`.
2. Guard initial state:
   - `state == IDLE`
   - `current_profile_id is None`
   - `current_learning_path_id is None`
   - `current_learning_pack_id is None`
   Otherwise raise `LearningSessionConflictError("profiling already completed")`.
3. Validate module availability:
   - `weakModules` must include `tree_binary_tree`, or `stuckPointTypes` must include `code_implementation` / `recursion_understanding`.
   - If not, raise `ProfilingSubmissionValidationError("PROFILING_MODULE_NOT_AVAILABLE", ...)`.
4. Create `ProfilingSubmission` with raw evidence payload.
5. Flush to get `profiling_submission.id`.
6. Build `ProfilingEvidence`.
7. Call `profile_analysis.create_initial_profile(..., evidence_ref=f"profiling_submission:{id}")`.
8. Create `StudentProfile(version=1)` from draft.
9. Flush and set `profiling_submission.derived_profile_id = profile.id`.
10. Create preorder path and pack using `_create_preorder_learning_path_and_pack()`.
11. Set session pointers:
    - `current_profile_id`
    - `current_learning_path_id`
    - `current_learning_pack_id`
    - `state = AWAITING_FEEDBACK`
12. Commit.
13. Return ids plus updated `LearningSessionView`.

Important transaction rule: all writes happen before a single commit. On failure, there must be no partial `ProfilingSubmission`, `StudentProfile`, path, pack, or resource graph.

Concurrency rule:

- Keep the service-level guard for clear 409 errors.
- Also catch database `IntegrityError` from `uq_profiling_submissions_session` and translate it to `LearningSessionConflictError("profiling already completed")`.
- Do not rely on a pre-insert read alone for the one-submission invariant.

Transaction shape:

```python
try:
    ...
    db.commit()
except Exception:
    db.rollback()
    raise
```

Only call `get_learning_session_view()` after a successful commit or after a flush with all pointers set. Do not call helper functions that commit inside `submit_profiling()`.

### Phase 6: Tests

**Files**

- `backend/tests/test_learning_session_api.py`
- new `backend/tests/test_profile_analysis.py` if rule mapping deserves focused unit tests

Backend tests:

| Test | Assertion |
| --- | --- |
| `test_create_learning_session_starts_idle` | `state == "IDLE"`, pointers null, `nextAction == "submit_profiling"`, no profile/path/pack rows |
| `test_submit_profiling_creates_profile_path_pack` | `201`, returns `profilingSubmissionId`, `session.nextAction == "submit_code_lab"` |
| `test_submit_profiling_persists_submission` | `ProfilingSubmission.evidence` matches request, `derived_profile_id` points to v1 |
| `test_submit_profiling_profile_is_conservative` | error/style stats all zero, `codeAbility.status == "not_measured"` |
| `test_submit_profiling_rejects_repeat` | second POST returns 409 |
| `test_submit_profiling_unique_constraint_race_guard` | duplicate `ProfilingSubmission` integrity failure maps to 409 |
| `test_submit_profiling_rejects_unavailable_module` | sorting-only request returns 422 with `PROFILING_MODULE_NOT_AVAILABLE` |
| `test_submit_profiling_rollback_on_failure` | injected failing analysis service leaves no partial graph |
| `test_code_lab_after_profiling_still_works` | after profiling, existing code_lab submit path succeeds |
| `test_demo_loop_after_profiling_still_completes` | profiling -> failing code -> mistake_analysis -> node feedback -> `demo_loop_completed` |

Profile analysis unit tests:

| Test | Assertion |
| --- | --- |
| `test_rule_based_profile_from_tree_evidence` | creates tree weak module, preorder mastery, conservative confidence |
| `test_rule_based_profile_does_not_fake_code_evidence` | no nonzero error/style stats, code ability not measured |
| `test_rule_based_profile_preserves_preferences` | preferred resource types appear in `resource_preferences` |

### Phase 7: API Docs and Plan Docs

**Files**

- `docs/design/learning-session-api-v0.1.md`
- `docs/design/student-profile-schema-v0.1.md`
- `docs/adr/0006-action-driven-orchestrator-api.md`
- `docs/plan/README.md`

Required doc updates:

1. Replace fixed-template create-session behavior with IDLE + `submit_profiling`.
2. Add `POST /learning-sessions/{sessionId}/profiling-submissions`.
3. Document `ProfilingSubmission` as evidence entity.
4. Document `submit_profiling` in nextAction list.
5. Update ADR-0006 to say fixed template was valid for the first demo slice, but real profiling now splits session creation from evidence submission.

ADR decision:

Create a new ADR only if implementation reviewers think the endpoint split is surprising enough. Since ADR-0006 already captured the old temporary behavior, updating ADR-0006 plus design docs may be enough.

## Frontend Implementation

### React Review Notes Applied

This plan follows the Vercel React performance rules that matter for the current Vite/React app:

- Avoid request waterfalls: use `Promise.all` only for two or more independent requests; single-submit flows stay as one awaited request.
- Do not define React components inside other components. `ProfilingPage`, option groups, and field components must be module-scope functions or separate files.
- Put submit/create-session logic directly in event handlers, not in state-driven `useEffect` chains.
- Use functional `setState` whenever updating object/record state from its previous value.
- Use explicit ternary conditional rendering (`condition ? <X /> : null`) instead of `&&`.
- Do not add React Query or global state for this small single-session flow; derive routing from `learningSession.nextAction`.

### Phase 8: Types and API Client

**Files**

- `frontend/src/lib/types.ts`
- `frontend/src/lib/api/learning.ts`

Type changes:

```typescript
export type NextAction =
  | 'submit_profiling'
  | 'submit_code_lab'
  | 'review_mistake_analysis'
  | 'submit_node_feedback'
  | 'demo_loop_completed';
```

Add request/response types:

```typescript
export interface ProfilingSubmissionRequest {
  goal: {
    exam: '408';
    targetStage: string;
    targetDate: string | null;
  };
  selfAssessment: {
    weakModules: string[];
    comfortableModules: string[];
    stuckPointTypes: string[];
  };
  preferences: {
    preferredResourceTypes: string[];
    pace: string;
    explanationStyle: string;
  };
  constraints: {
    dailyMinutes: number | null;
  };
  notes: string;
}

export interface ProfilingSubmissionResponse {
  profilingSubmissionId: string;
  newProfileId: string;
  learningPathId: string;
  learningPackId: string;
  session: LearningSessionView;
}
```

Add client:

```typescript
export function submitProfiling(
  sessionId: string,
  body: ProfilingSubmissionRequest,
  options: ApiOptions = {},
) {
  return requestJson<ProfilingSubmissionResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/profiling-submissions`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: options.signal,
    },
    '提交建档失败',
  );
}
```

### Phase 9: Profiling UI

**Files**

- new `frontend/src/pages/ProfilingPage.tsx`
- `frontend/src/pages/StartPage.tsx`
- `frontend/src/app/App.tsx`
- `frontend/src/styles/*.css` or existing stylesheet

Preferred flow:

1. `StartPage` creates an IDLE session.
2. App sees `learningSession.nextAction === "submit_profiling"` and renders `ProfilingPage`.
3. `ProfilingPage` submits fixed questionnaire.
4. On success, call `onSessionUpdated(response.session)`.
5. App renders `LearnPage` because `nextAction === "submit_code_lab"`.

Do not keep `ProfilingPage` inside `StartPage` or `App`. It should be a module-level page component in its own file to avoid remount and focus-loss bugs from inline component definitions.

Questionnaire controls:

- Weak modules: checkbox group, but only `tree_binary_tree` enabled for now.
- Other main path modules visible but disabled with short label like `暂未开放`.
- Stuck point types: checkboxes for `code_implementation`, `recursion_understanding`, `step_derivation`.
- Preferred resources: checkboxes for `knowledge_card`, `code_lab`, `personalized_note`, `practice_quiz`.
- Pace: segmented/select control.
- Daily minutes: numeric input.
- Notes: optional textarea.

React rules:

- Keep form state local and controlled.
- Submit from event handler, not `useEffect`.
- Do not create artificial `Promise.all` around one request.
- Use ternary conditional rendering, matching existing `LearnPage` style.
- Do not introduce global state or React Query for this small flow.
- Use functional updates for checkbox groups:

  ```typescript
  setWeakModules((current) =>
    current.includes(value)
      ? current.filter((item) => item !== value)
      : [...current, value],
  );
  ```

- Keep static option lists at module scope, not inside render:

  ```typescript
  const MAIN_PATH_MODULE_OPTIONS = [
    { value: 'tree_binary_tree', label: '树与二叉树', available: true },
    { value: 'sorting', label: '排序', available: false },
  ] as const;
  ```

- Build the request body in `handleSubmit`; do not mirror a derived request object in React state.
- Keep unavailable modules disabled in the UI, but still handle backend `PROFILING_MODULE_NOT_AVAILABLE` because API clients may bypass the UI.

### Phase 10: LearnPage and PathPage Compatibility

**Files**

- `frontend/src/pages/LearnPage.tsx`
- `frontend/src/pages/PathPage.tsx`

Required behavior:

- `LearnPage` should not assume `currentLearningPack` exists unless `nextAction` is not `submit_profiling`.
- `PathPage` should display a useful empty state when `currentLearningPathId` is null.
- Existing code_lab and node feedback UI must behave the same after profiling.
- `App` routing should branch on `learningSession?.nextAction`:

  ```tsx
  if (learningSession?.nextAction === 'submit_profiling') {
    return <ProfilingPage learningSession={learningSession} onSessionUpdated={onSessionUpdated} />;
  }
  ```

  Keep this as explicit ternary/if branching at module render level; do not trigger route changes through an effect.

## Acceptance Criteria

### Backend

- `POST /learning-sessions` returns `201`, `state=IDLE`, null current pointers, `nextAction=submit_profiling`.
- Creating a session does not insert `StudentProfile`, `LearningPath`, `LearningPack`, or `ResourceItem`.
- `POST /profiling-submissions` with tree evidence returns `201`, creates one `ProfilingSubmission`, one `StudentProfile(v1)`, one path, one node, one pack, and starter resources.
- Latest session view after profiling returns `state=AWAITING_FEEDBACK`, non-null current pointers, current pack resources, `nextAction=submit_code_lab`.
- `StudentProfile(v1)` has zero `errorModeStats`, zero `styleHintStats`, and `codeAbility.status=not_measured`.
- Repeating profiling for the same session returns `409`.
- Sorting-only profiling returns `422 PROFILING_MODULE_NOT_AVAILABLE`.
- Existing code_lab tests still pass after profiling flow changes are applied.
- Full demo loop still passes when preceded by profiling.

### Frontend

- Start page creates an IDLE session and routes to profiling UI.
- Profiling UI submits tree/preorder-compatible evidence and then routes to learning page.
- Learning page shows existing code_lab flow after profiling.
- Disabled unavailable modules are visible but cannot be submitted as available choices.
- If backend returns `PROFILING_MODULE_NOT_AVAILABLE`, UI displays a clear error and remains on profiling page.
- Path page handles a newly-created pre-profiling session without crashing.
- Profiling form inputs do not lose focus while typing or toggling checkboxes.
- Checkbox state updates use functional setState.

## Verification

Backend:

```bash
cd backend
uv run pytest
uv run alembic upgrade head --sql
```

Frontend:

```bash
cd frontend
pnpm typecheck
pnpm lint
pnpm test
pnpm build
```

Manual API smoke:

1. `POST /api/v1/learning-sessions`
2. Assert `nextAction=submit_profiling`.
3. `POST /api/v1/learning-sessions/{id}/profiling-submissions` with `tree_binary_tree`.
4. Assert `nextAction=submit_code_lab`.
5. Run existing A1/A2/B/C demo-loop acceptance from `docs/plan/demo-loop-acceptance.md`.

Manual frontend smoke:

1. Open start page.
2. Create session.
3. Complete profiling form.
4. Submit failing recursive code.
5. Complete or skip mistake analysis.
6. Submit node feedback.
7. Confirm `demo_loop_completed`.

## Risks and Mitigations

| Risk | Mitigation |
| --- | --- |
| Existing tests assume session creation immediately creates a pack | Update tests to include profiling setup helper before code_lab actions |
| Frontend assumes `currentLearningPack` is always non-null | Route `submit_profiling` to profiling UI and guard pack access |
| Profiling schema grows too flexible | Keep fixed questionnaire; free text only in `notes` |
| Rule-based profile accidentally writes fake measured evidence | Unit test zero error/style stats and `codeAbility.status=not_measured` |
| Partial graph persists after profiling failure | Single transaction test with injected failing profile analysis service |
| Module availability error gets confused with invalid enum | Pydantic handles invalid enum; service handles available-vs-unavailable module |
| Existing demo-loop acceptance breaks | Add profiling pre-step to acceptance path, then rerun A1/A2/B/C |

## Non-Goals

- No multi-turn profiling conversation.
- No LLM or external Agent call.
- No quick diagnosis API or diagnosis UI.
- No dynamic path planning across all five main path modules.
- No public `GET /profiling-submissions/{id}`.
- No profile revision or re-profiling flow.
- No account system.

## Suggested Implementation Order

1. Add `ProfilingSubmission` model, migration, exports, and SQL snapshot.
2. Add route schemas and service dataclasses.
3. Add `profile_analysis.py` with Protocol, draft, and rule-based implementation.
4. Split `create_starter_learning_session()` into `create_learning_session()` and starter graph helper.
5. Update `compute_next_action()` for `IDLE -> submit_profiling`.
6. Implement `submit_profiling()` service and route.
7. Update backend tests and test helpers so code_lab scenarios run profiling first.
8. Update API/design docs.
9. Add frontend types and API client.
10. Add profiling UI and app routing.
11. Guard LearnPage/PathPage for pre-profiling session shape.
12. Run backend, frontend, and real integration acceptance.
