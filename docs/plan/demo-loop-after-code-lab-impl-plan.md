# Implementation Plan: code_lab 门禁后的演示闭环

> **状态**: 已完成（2026-06-22 评估）。实现侧已有代码和测试证据：code_lab 判题、错题解析、节点反馈、画像更新、nextAction 推荐链全部落地，相关 code_lab 回归测试已覆盖/历史通过。详见 [演示闭环验收计划](./demo-loop-acceptance.md)。

## Overview

Implement the 5-step demo loop after code_lab gate: mistake_analysis auto-generation, nextAction derivation, resource completion, node feedback with bundled resource feedback, and profile update. This covers backend services/routes + frontend UI.

**Dependency order**: Phase 1 (Step 1 + 3 parallel) → Phase 2 (Step 2, depends on 1) → Phase 3 (Steps 4+5, depends on 2) → Phase 4 (Frontend).

---

## Phase 1: Backend — mistake_analysis Generation + Resource Completion API

### 1a. Add required fields to learning session view

**File**: `backend/app/services/learning_sessions.py`

Add `learningPathNodeId` to the current learning pack view. This is required for `POST /node-feedback`; the frontend must never send `learningPackId` where the API expects a learning path node ID.

```python
def _pack_view(pack: LearningPack, resources: list[ResourceItem]) -> dict[str, Any]:
    return {
        "learningPackId": str(pack.id),
        "learningPathNodeId": str(pack.learning_path_node_id),
        "status": pack.status.value,
        "resources": [_resource_view(resource) for resource in resources],
    }
```

Add `completionStatus` to every resource view:

```python
view["completionStatus"] = resource.completion_status
```

For `mistake_analysis`, expose explicit API-contract fields instead of leaking generic JSONB `content` to the frontend:

```python
if resource.type == ResourceType.MISTAKE_ANALYSIS:
    if "errorModes" in content:
        view["errorModes"] = content["errorModes"]
    if "suggestions" in content:
        view["suggestions"] = content["suggestions"]
```

This keeps `LearningSessionView` a deliberate projection instead of mirroring ORM internals.

### 1b. Auto-generate/update mistake_analysis in code_lab

**File**: `backend/app/services/code_lab.py`

Insert after line 307 (`db.commit()` after setting submission verdict) and before line 310 (`_create_profile_version_from_submission`):

```python
_upsert_mistake_analysis(db, learning_session, judge_result)
```

New private function `_upsert_mistake_analysis(db: Session, learning_session: LearningSession, judge_result: JudgeResult) -> None`:

1. **Guard**: Return immediately if `judge_result.passed` or `not judge_result.error_mode_tags`
2. **Query existing**: `select(ResourceItem).where(ResourceItem.learning_pack_id == pack_id, ResourceItem.type == ResourceType.MISTAKE_ANALYSIS)`
3. **Build content** (fixed template, no LLM for v0.1):

   ```python
   content = {
       "summary": "你的代码提交存在以下错误模式：",
       "errorModes": list(judge_result.error_mode_tags),
       "suggestions": "请重新阅读递归基例处理、空树处理和访问顺序相关的知识卡片，再尝试提交。",
   }
   ```

4. **Source refs**: Reuse existing `_source_refs_for(judge_result.error_mode_tags, [])` — already builds `[KB/tree/preorder_recursive, ...error tag KB nodes]`
5. **If exists**: Update `content`, `source_refs`, `title`, `completion_status = "not_started"`
6. **If not exists**: Create new `ResourceItem` with `position = max(position) + 1`, `type = MISTAKE_ANALYSIS`, `title = "错题卡点解析"`
7. `db.flush()` only — outer transaction commits

**Design rationale**: Pure function approach. `_build_mistake_analysis_content` takes tags and returns dict — testable without DB. DB operations stay in `_upsert_mistake_analysis`, which delegates to it. `code_lab.py` already imports `ResourceType`; keep using the existing enum rather than string literals.

### 1c. Resource completion API

**File**: `backend/app/services/learning_sessions.py`

New function with clear return type:

```python
def complete_resource(db: Session, session_id: UUID, resource_item_id: UUID) -> str:
    """Mark a non-code_lab resource as completed. Idempotent.
    Raises LookupError if session or resource not found.
    Raises LearningSessionConflictError for conflict (not in current pack, or is code_lab).
    """
```

Guard chain (fail fast, each check raises specific exception):

1. `db.get(LearningSession, session_id)` → None raises `LookupError("session not found")`
2. `db.get(ResourceItem, resource_item_id)` → None raises `LookupError("resource not found")`
3. `resource.learning_pack_id != session.current_learning_pack_id` → raises `LearningSessionConflictError("resource is not in current learning pack")`
4. `resource.type == ResourceType.CODE_LAB` → raises `LearningSessionConflictError("code_lab cannot be completed via this endpoint")`
5. `resource.completion_status == "completed"` → return `"already_completed"`
6. Set `completion_status = "completed"`, `db.commit()`, return `"completed"`

**File**: `backend/app/api/routes/learning_sessions.py`

New route with typed handler:

```python
@router.post("/learning-sessions/{session_id}/resources/{resource_item_id}/complete")
def complete_resource_item(
    session_id: UUID, resource_item_id: UUID, db: Session = Depends(get_db_session)
) -> dict[str, str]:
    try:
        result = complete_resource(db, session_id, resource_item_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LearningSessionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": result}
```

### 1d. Tests

**New test file**: `backend/tests/test_mistake_analysis.py` (following existing `test_learning_session_api.py` patterns with SQLite + FakePreorderJudge)

| Test                                   | Scenario                                   | Assertion                                                     |
| -------------------------------------- | ------------------------------------------ | ------------------------------------------------------------- |
| `test_generated_on_failure`            | Submit failing code with error tags        | mistake_analysis in pack, completionStatus="not_started"      |
| `test_upsert_not_append`               | Submit failing twice with different tags   | Exactly 1 analysis, content reflects latest tags              |
| `test_not_generated_on_pass`           | Submit passing code                        | No mistake_analysis in pack                                   |
| `test_not_generated_on_static_reject`  | Submit code that gets 422                  | No mistake_analysis (attempt rejected, no submission created) |
| `test_not_generated_on_piston_failure` | Fake judge raises JudgeInfrastructureError | No mistake_analysis                                           |

**New tests in** `backend/tests/test_learning_session_api.py`:

| Test                                                  | Assertion                                                               |
| ----------------------------------------------------- | ----------------------------------------------------------------------- |
| `test_complete_resource_success`                      | 200, status="completed", resource.completion_status="completed" in view |
| `test_complete_resource_idempotent`                   | Second POST returns status="already_completed"                          |
| `test_complete_resource_rejects_code_lab`             | POST with code_lab ID → 409                                             |

Move `test_complete_mistake_analysis_advances_next_action` to Phase 2, after `nextAction` exists.

---

## Phase 2: Backend — nextAction Derivation

### 2a. Pure computation function

**File**: `backend/app/services/learning_sessions.py`

Extract a service-layer decision function. It has no side effects, but it is not purely in-memory because it reads the database projection needed to make the decision:

```python
def compute_next_action(db: Session, learning_session: LearningSession) -> str:
    """Derive read-only nextAction. Ordered priority checks; first match wins."""
```

Priority checks:

1. **Node completed**: Load current pack → load its node → `node.status == "completed"` → `"demo_loop_completed"`
2. **Uncompleted mistake_analysis**: Query `ResourceItem` in current pack where `type == ResourceType.MISTAKE_ANALYSIS` and `completion_status != "completed"` → `"review_mistake_analysis"`
3. **No valid code_lab verdict**: Query `CodeLabSubmission` where `resource_item_id` is one of the current pack's code_lab resources, `status == CodeSubmissionStatus.COMPLETED`, and `passed IS NOT NULL`. Count == 0 → `"submit_code_lab"`
   - Infra failures: `status == CodeSubmissionStatus.FAILED` with `judge_error` → excluded
   - Static rejects: never reached submission → excluded
4. **Fallthrough**: `"submit_node_feedback"`

### 2b. Integrate into session view

**File**: `backend/app/services/learning_sessions.py` — `get_learning_session_view()`

Add one line to the returned dict:

```python
"nextAction": compute_next_action(db, learning_session),
```

No route changes needed — the existing `dict[str, Any]` return propagates automatically.

### 2c. Tests

In `backend/tests/test_learning_session_api.py`, assertions on `view["nextAction"]`:

| State                                                        | Expected nextAction         |
| ------------------------------------------------------------ | --------------------------- |
| Fresh session created                                        | `"submit_code_lab"`         |
| Code lab failed with error tags (mistake_analysis generated) | `"review_mistake_analysis"` |
| Mistake_analysis completed                                   | `"submit_node_feedback"`    |
| Code lab passed                                              | `"submit_node_feedback"`    |
| Static reject only (no valid verdict)                        | `"submit_code_lab"`         |
| Piston infra failure only (no valid verdict)                 | `"submit_code_lab"`         |
| Node feedback submitted                                      | `"demo_loop_completed"`     |

---

## Phase 3: Backend — Node Feedback API + Profile Update

### 3a. Pydantic schemas

**File**: `backend/app/api/routes/learning_sessions.py`

Following existing pattern (inline BaseModel with camelCase alias), placed above the routes:

```python
class ResourceFeedbackItem(BaseModel):
    resource_item_id: UUID = Field(alias="resourceItemId")
    usefulness: str | None = Field(None, max_length=64)
    perceived_difficulty: str | None = Field(None, max_length=64, alias="perceivedDifficulty")
    quality_issues: list[str] = Field(default_factory=list, alias="qualityIssues")
    comment: str = ""


class NodeFeedbackRequest(BaseModel):
    learning_path_node_id: UUID = Field(alias="learningPathNodeId")
    self_assessed_mastery: str | None = Field(None, max_length=64, alias="selfAssessedMastery")
    help_request: str | None = Field(None, max_length=255, alias="helpRequest")
    time_spent_seconds: int | None = Field(None, alias="timeSpentSeconds")
    resource_completion: dict[str, object] = Field(default_factory=dict, alias="resourceCompletion")
    resource_feedback: list[ResourceFeedbackItem] = Field(default_factory=list, alias="resourceFeedback")
```

### 3b. Service: submit_node_feedback

**File**: `backend/app/services/learning_sessions.py`

Do not type the service function against the route-layer Pydantic model. Keep the API schema in the route layer and pass a service input object or explicit typed arguments into the service. A small dataclass keeps the service testable without importing FastAPI route schemas:

```python
@dataclass(frozen=True)
class ResourceFeedbackInput:
    resource_item_id: UUID
    usefulness: str | None
    perceived_difficulty: str | None
    quality_issues: list[str]
    comment: str


@dataclass(frozen=True)
class NodeFeedbackInput:
    learning_path_node_id: UUID
    self_assessed_mastery: str | None
    help_request: str | None
    time_spent_seconds: int | None
    resource_completion: dict[str, object]
    resource_feedback: list[ResourceFeedbackInput]


def submit_node_feedback(
    db: Session,
    session_id: UUID,
    payload: NodeFeedbackInput,
) -> dict[str, object]:
    """Submit node feedback + resource feedback in a single transaction."""
```

The route maps `NodeFeedbackRequest` into `NodeFeedbackInput` before calling the service.

Transaction steps (all-or-nothing):

1. Load `LearningSession` → LookupError if None
2. Load current `LearningPack` → LookupError if None
3. Load current `LearningPathNode` from `pack.learning_path_node_id`
4. Guard: `payload.learning_path_node_id != node.id` → `LearningSessionConflictError("node id does not match current learning pack")`
5. Guard: query valid code_lab verdicts (same logic as `compute_next_action`) → if count is 0, raise `LearningSessionConflictError("code-lab gate not satisfied; submit code first")`
6. Create `NodeFeedback` record
7. For each `payload.resource_feedback`: create `ResourceFeedback`
8. Set `node.status = "completed"` and `pack.status = LearningPackStatus.COMPLETED`
9. Call `_create_profile_from_node_feedback(db, session, feedback)` (Step 5)
10. `db.commit()`
11. Return `{"status": "created", "nodeFeedbackId": str(feedback.id), "newProfileId": str(new_profile.id), "nextAction": compute_next_action(db, session)}`

### 3c. Service: _create_profile_from_node_feedback

**File**: `backend/app/services/learning_sessions.py`

```python
def _create_profile_from_node_feedback(
    db: Session,
    learning_session: LearningSession,
    node_feedback: NodeFeedback,
) -> StudentProfile:
```

Key rule: **Preserve verbatim, do not re-accumulate**. The code_lab profile update (`_create_profile_version_from_submission`) already incremented error_mode_stats and style_hint_stats. This function creates a new version that carries those counts forward unchanged.

1. Load current profile via `learning_session.current_profile_id`
2. Copy all fields: `summary`, `goals`, `resource_preferences`, `weak_modules`, `stuck_point_types`, `knowledge_point_mastery`
3. **Preserve verbatim**: `error_mode_stats = dict(current.error_mode_stats)`, `style_hint_stats = dict(current.style_hint_stats)`, `code_ability = dict(current.code_ability)`
4. **Compute fresh** `path_planning_hints`:

   ```python
   hints = dict(current_profile.path_planning_hints)
   needs_replan = (
       node_feedback.self_assessed_mastery in ("needs_more_practice", "not_understood")
       or bool(node_feedback.help_request and node_feedback.help_request != "none")
   )
   hints["needsReplan"] = needs_replan
   hints["selfAssessedMastery"] = node_feedback.self_assessed_mastery
   hints["helpRequest"] = node_feedback.help_request
   ```

5. Create `StudentProfile` with `version = current.version + 1`, add to DB, flush
6. Set `learning_session.current_profile_id = new_profile.id`

### 3d. New route

**File**: `backend/app/api/routes/learning_sessions.py`

```python
@router.post("/learning-sessions/{session_id}/node-feedback", status_code=201)
def create_node_feedback(
    session_id: UUID,
    payload: NodeFeedbackRequest,
    db: Session = Depends(get_db_session),
) -> dict[str, object]:
    try:
        return submit_node_feedback(db, session_id, _node_feedback_input(payload))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LearningSessionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
```

`_node_feedback_input()` is a small route-local mapper from Pydantic request models to service dataclasses.

### 3e. Tests

In `backend/tests/test_learning_session_api.py`:

| Test                                            | Setup                                             | Assertion                                        |
| ----------------------------------------------- | ------------------------------------------------- | ------------------------------------------------ |
| `test_node_feedback_requires_code_lab_verdict`  | Fresh session → submit feedback                   | 409                                              |
| `test_node_feedback_rejects_static_reject_only` | Session with only 422 reject attempt              | 409                                              |
| `test_node_feedback_rejects_infra_failure_only` | Session with only judge_error submission          | 409                                              |
| `test_node_feedback_accepts_failed_code_lab`    | Submit failing code → submit feedback             | 201, node/pack completed                         |
| `test_node_feedback_accepts_passed_code_lab`    | Submit passing code → submit feedback             | 201, node/pack completed                         |
| `test_node_feedback_wrong_node`                 | Wrong node ID in payload                          | 409                                              |
| `test_node_feedback_creates_resource_feedback`  | Submit with resourceFeedback items                | ResourceFeedback records created                 |
| `test_node_feedback_preserves_error_stats`      | Submit with known error stats → check new profile | error_mode_stats unchanged from previous version |
| `test_node_feedback_updates_path_hints`         | Submit with self_assessed_mastery                 | path_planning_hints contains feedback data       |
| `test_next_action_after_node_feedback`          | Submit feedback → fetch session                   | nextAction == "demo_loop_completed"              |
| `test_node_feedback_transaction_rollback`       | Force error mid-transaction                       | No partial state persists                        |

---

## Phase 4: Frontend — React Best Practice Optimized

### 4a. Type updates

**File**: `frontend/src/lib/types.ts`

Additions to existing interfaces:

```typescript
export type LearningResourceType =
  | 'personalized_note' | 'knowledge_card' | 'practice_quiz'
  | 'code_lab' | 'mistake_analysis';  // NEW

export interface LearningResourceItem {
  resourceItemId: string; type: LearningResourceType; title: string;
  summary?: string; prompt?: string; functionSignature?: string;
  errorModes?: string[]; suggestions?: string;
  sourceRefs: SourceRef[];
  completionStatus?: string;  // NEW — "not_started" | "completed"
}

export interface LearningPackView {
  learningPackId: string;
  learningPathNodeId: string;  // NEW — used by NodeFeedbackRequest
  status: string;
  resources: LearningResourceItem[];
}

export interface LearningSessionView {
  sessionId: string; studentId: string; state: string;
  currentProfileId: string | null;
  currentLearningPathId: string | null;
  currentLearningPack: LearningPackView | null;
  nextAction?: string;  // NEW — "submit_code_lab" | "review_mistake_analysis" | "submit_node_feedback" | "demo_loop_completed"
}
```

New interfaces:

```typescript
export interface ResourceFeedbackItem {
  resourceItemId: string; usefulness: string | null;
  perceivedDifficulty: string | null; qualityIssues: string[];
  comment: string;
}

export interface NodeFeedbackRequest {
  learningPathNodeId: string; selfAssessedMastery: string | null;
  helpRequest: string | null; timeSpentSeconds: number | null;
  resourceCompletion: Record<string, unknown>;
  resourceFeedback: ResourceFeedbackItem[];
}

export interface NodeFeedbackResponse {
  status: string; nodeFeedbackId: string;
  newProfileId: string | null; nextAction: string;
}

export interface ResourceCompleteResponse {
  status: string;  // "completed" | "already_completed"
}
```

### 4b. API client additions

**File**: `frontend/src/lib/api/learning.ts`

Two new functions following existing `requestJson<T>` pattern:

```typescript
export function completeResourceItem(
  sessionId: string, resourceItemId: string, options: ApiOptions = {},
) {
  return requestJson<ResourceCompleteResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/resources/${encodeURIComponent(resourceItemId)}/complete`,
    { method: 'POST', signal: options.signal },
    '标记资源完成失败',
  );
}

export function submitNodeFeedback(
  sessionId: string, body: NodeFeedbackRequest, options: ApiOptions = {},
) {
  return requestJson<NodeFeedbackResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/node-feedback`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), signal: options.signal },
    '提交节点反馈失败',
  );
}
```

### 4c. Code quality fixes in existing LearnPage (prerequisite)

These are existing violations found in code review. Fix them BEFORE adding new features:

**Fix 1** — keep code editor controlled unless profiling proves it is a problem:

- The current textarea is a controlled input. Do not convert it to a half-controlled `useRef` implementation.
- If optimizing later, switch fully to an uncontrolled textarea with `defaultValue` and read from a DOM ref on submit.
- For this implementation, keep `rawCode` in React state and continue using functional `setCodeLabState` updates.

This avoids introducing subtle controlled/uncontrolled input bugs for a textarea that is small in v0.1.

**Fix 2** — `rendering-hoist-jsx` (LearnPage.tsx): Move `ResultList` component to its own file `frontend/src/components/ResultList.tsx`. The existing `SourceRefs` and `ReadOnlyResource` can stay inline for now (they are small), but extract into separate files if the file grows beyond 300 lines.

**Fix 3** — `rendering-conditional-render` (LearnPage.tsx:275-281, 289, 302, 308, 314, 317): All existing conditionals already use ternary (`? ... : null`). Maintain this pattern for all new conditionals — never use `&&` alone.

**Fix 4** — avoid artificial `Promise.all`:

- Use `Promise.all` only when there are actually two or more independent requests.
- Current post-action flow usually needs one fresh `fetchLearningSession`; keep that as a single await.

### 4d. LearnPage feature implementation

**File**: `frontend/src/pages/LearnPage.tsx` (primary changes)

#### 4d1. State management design

Keep simple useState pattern (no React Query for v0.1 — per ADR-0011). Each mutable action follows this flow:

```
User action → API call → fetch fresh session → onSessionUpdated(session)
```

All UI is derived from the single `learningSession` prop — no duplicated state. The `nextAction` field drives conditional rendering.

#### 4d2. Resource type labels

Add `mistake_analysis: '错题卡点解析'` to `resourceTypeLabels` record.

#### 4d3. NextAction banner component

A `<NextActionGuide>` component driven by `learningSession.nextAction`:

```tsx
function NextActionGuide({ nextAction }: { nextAction: string }) {
  const guides: Record<string, { text: string }> = {
    submit_code_lab: { text: '请完成代码实操练习' },
    review_mistake_analysis: { text: '请查看错题卡点解析，理解本次提交中的错误模式' },
    submit_node_feedback: { text: '请提交本节点的学习反馈' },
    demo_loop_completed: { text: '本轮学习演示已完成' },
  };
  const guide = guides[nextAction];
  if (!guide) return null;
  return <div className="next-action-guide" role="status">{guide.text}</div>;
}
```

File placement: inline in LearnPage.tsx for v0.1 (avoids premature extraction).

#### 4d4. Resource completion button

Add to `ReadOnlyResource` and the new mistake_analysis renderer:

```tsx
function ResourceAction({ resource, sessionId, onCompleted }: {
  resource: LearningResourceItem; sessionId: string; onCompleted: () => void;
}) {
  if (resource.type === 'code_lab' || resource.completionStatus === 'completed') return null;
  return (
    <button type="button" className="secondary-button" onClick={async () => {
      await completeResourceItem(sessionId, resource.resourceItemId);
      onCompleted();
    }}>标记完成</button>
  );
}
```

#### 4d5. Mistake_analysis rendering

When `resource.type === 'mistake_analysis'`, render a dedicated card showing:

- Error mode tags from the explicit `resource.errorModes` API field
- Suggestions text
- Source refs
- "标记完成" button (completion updates nextAction)

```tsx
function MistakeAnalysisResource({ resource, sessionId, onCompleted }: {
  resource: LearningResourceItem; sessionId: string; onCompleted: () => void;
}) {
  const errorModes = resource.errorModes ?? [];
  return (
    <article className="resource-card resource-card--mistake">
      <div className="resource-card__header">
        <p className="eyebrow">错题卡点解析</p>
        <h3>{resource.title}</h3>
      </div>
      {resource.summary ? <p className="page__copy">{resource.summary}</p> : null}
      {errorModes.length > 0 ? <ResultList label="错误模式" items={errorModes} /> : null}
      {resource.suggestions ? <p className="page__copy">{resource.suggestions}</p> : null}
      <SourceRefs sourceRefs={resource.sourceRefs} />
      <ResourceAction resource={resource} sessionId={sessionId} onCompleted={onCompleted} />
    </article>
  );
}
```

#### 4d6. Node feedback form

Shown when `nextAction === "submit_node_feedback"`. Uses local state for form fields, submitted in one call:

```tsx
function NodeFeedbackForm({ learningSession, onCompleted }: {
  learningSession: LearningSessionView; onCompleted: () => void;
}) {
  const [selfAssessedMastery, setSelfAssessedMastery] = useState('');
  const [helpRequest, setHelpRequest] = useState('none');
  const [timeSpentSeconds, setTimeSpentSeconds] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);

  const [resourceFeedbackDrafts, setResourceFeedbackDrafts] =
    useState<Record<string, { usefulness: string; difficulty: string; comment: string }>>({});

  async function handleSubmit() {
    setIsSubmitting(true);
    setErrorText(null);
    const resourceFeedback: ResourceFeedbackItem[] = [];
    Object.entries(resourceFeedbackDrafts).forEach(([resourceItemId, value]) => {
      resourceFeedback.push({
        resourceItemId,
        usefulness: value.usefulness || null,
        perceivedDifficulty: value.difficulty || null,
        qualityIssues: [],
        comment: value.comment,
      });
    });
    const pack = learningSession.currentLearningPack!;
    const result = await submitNodeFeedback(learningSession.sessionId, {
      learningPathNodeId: pack.learningPathNodeId,
      selfAssessedMastery: selfAssessedMastery || null,
      helpRequest: helpRequest || null,
      timeSpentSeconds: timeSpentSeconds ? parseInt(timeSpentSeconds, 10) : null,
      resourceCompletion: {},
      resourceFeedback,
    });
    if (result.error) {
      setErrorText(result.error.message);
      setIsSubmitting(false);
    } else {
      onCompleted();
    }
  }

  return (
    <form className="node-feedback-form" onSubmit={e => { e.preventDefault(); void handleSubmit(); }}>
      <h3>节点反馈</h3>
      {/* Self-assessed mastery select */}
      <label>
        自评掌握程度
        <select value={selfAssessedMastery} onChange={e => setSelfAssessedMastery(e.target.value)}>
          <option value="">请选择</option>
          <option value="well_understood">已完全掌握</option>
          <option value="mostly_understood">基本掌握</option>
          <option value="needs_more_practice">需要更多练习</option>
          <option value="not_understood">仍未理解</option>
        </select>
      </label>
      {/* Help request select */}
      <label>
        是否需要更多帮助
        <select value={helpRequest} onChange={e => setHelpRequest(e.target.value)}>
          <option value="none">不需要</option>
          <option value="want_more_step_by_step">希望有更详细的步骤讲解</option>
          <option value="want_alternative_explanation">希望能用其他方式解释</option>
          <option value="other">其他</option>
        </select>
      </label>
      {/* Time spent */}
      <label>
        花费时间（分钟）
        <input type="number" min="0" value={timeSpentSeconds} onChange={e => setTimeSpentSeconds(e.target.value)} />
      </label>
      {/* Per-resource feedback (optional, collapsible) */}
      {pack.resources.filter(r => r.type !== 'code_lab').map(resource => (
        <fieldset key={resource.resourceItemId}>
          <legend>{resource.title}</legend>
          {/* usefulness, difficulty, comment inputs — read/write via resourceFeedbackDrafts */}
        </fieldset>
      ))}
      {errorText ? <p className="status-panel status-panel--error">{errorText}</p> : null}
      <button type="submit" className="primary-button" disabled={isSubmitting || !selfAssessedMastery}>
        {isSubmitting ? '提交中...' : '提交反馈'}
      </button>
    </form>
  );
}
```

#### 4d7. Demo loop completed state

Shown when `nextAction === "demo_loop_completed"`:

```tsx
function DemoLoopCompleted({ learningSession }: { learningSession: LearningSessionView }) {
  return (
    <div className="completion-summary" role="status">
      <h3>本轮学习演示已完成</h3>
      <dl className="definition-list">
        <div><dt>会话 ID</dt><dd>{learningSession.sessionId}</dd></div>
        <div><dt>当前画像</dt><dd>{learningSession.currentProfileId ?? '暂无'}</dd></div>
        <div><dt>学习节点已完成</dt><dd>二叉树前序遍历</dd></div>
      </dl>
      <p className="page__copy">你可以返回起始页创建新的学习会话继续学习。</p>
    </div>
  );
}
```

#### 4d8. Updated resource render dispatch

Modify the resource list in `LearnPage`'s return to dispatch by type:

```tsx
{learningPack.resources.map((resource) => {
  if (resource.type === 'code_lab') {
    return <CodeLabResource key={resource.resourceItemId} ... />;
  }
  if (resource.type === 'mistake_analysis') {
    return <MistakeAnalysisResource key={resource.resourceItemId} ... />;
  }
  return <ReadOnlyResource key={resource.resourceItemId} ... />;
})}
```

And add the top-area content driven by nextAction:

```tsx
<NextActionGuide nextAction={learningSession.nextAction ?? ''} />
{learningSession.nextAction === 'submit_node_feedback' ? (
  <NodeFeedbackForm learningSession={learningSession} onCompleted={refreshSession} />
) : null}
{learningSession.nextAction === 'demo_loop_completed' ? (
  <DemoLoopCompleted learningSession={learningSession} />
) : null}
```

### 4e. Verification

```bash
cd frontend && pnpm typecheck && pnpm lint && pnpm test && pnpm build
```

---

## Backend Best Practice Rules Applied

### B1. Single-responsibility functions

Each service function does one thing. `_upsert_mistake_analysis` handles DB orchestration. `_build_mistake_analysis_content` handles template building (pure, testable without DB). `compute_next_action` is a decision function with no side effects.

### B2. Consistent error protocol

Service functions use `LookupError` for 404 and a domain-specific `LearningSessionConflictError` for 409 workflow conflicts. Route handlers translate these to HTTP exceptions. No business logic in route layer — only dependency injection and exception mapping.

### B3. Transaction boundaries

Each service function owns its transaction. `submit_node_feedback` holds all writes (NodeFeedback + ResourceFeedback + node/pack status + profile) in one `db.commit()`. If any step fails, everything rolls back. No partial state.

### B4. Type annotations everywhere

All new functions have full type annotations: parameter types, return types. Dataclass attributes typed. Dict shapes documented with TypedDict or explicit `dict[str, object]`.

### B5. Already-correct patterns maintained

- Existing `_create_profile_version_from_submission` properly deep-copies JSONB fields with `dict(current.xxx)` — new `_create_profile_from_node_feedback` follows same pattern
- Existing `FakePreorderJudge` test adapter reused for all new tests
- Existing `session_factory` with SQLite + JSONB compiler reused

---

## Vercel React Best Practice Rules Applied

### V1. `rerender-functional-setstate` — Already compliant

Current code uses `setState(prev => ({...prev, ...}))` everywhere. New code maintains this pattern. No `setState({...state, ...})` without functional updater.

### V2. `rerender-lazy-state-init` — Already compliant

Current code uses `useState(() => createInitialCodeLabState())`. New form state should use `useState` with simple primitive or record values; avoid misusing `useRef` as a lazy state initializer.

### V3. `rerender-defer-reads` — Considered, not forced

Do not convert the code editor into a ref-based half-controlled input. Keep the current controlled textarea for v0.1. If profiling later shows input jank, switch fully to an uncontrolled textarea with `defaultValue` and a DOM ref read only at submit time.

### V4. `rendering-conditional-render` — Applied everywhere

All new conditionals use ternary (`? ... : null`) instead of `&&`. Existing code already follows this pattern.

### V5. `rendering-hoist-jsx` — Applied

Extracted `ResultList` to its own component file. `readOnlyResource` and `CodeLabResource` stay inline but are module-scope functions (not defined inside component render).

### V6. `rerender-move-effect-to-event` — Applied to all mutations

Resource completion, node feedback submission, and session refresh are all triggered from event handlers (`onClick`, `onSubmit`). No `useEffect` watching boolean flags to trigger side effects.

### V7. `async-parallel` — Apply only when useful

Use `Promise.all` only when an action actually needs two or more independent requests. Do not wrap a single `fetchLearningSession` in artificial parallelism.

### V8. `bundle-dynamic-imports` — Considered but deferred

No heavy components (no Monaco editor, no chart library). `React.lazy` not needed for v0.1.

### V9. `rerender-transitions` — Deferred

No expensive UI updates flagged by transition break. App is small enough that blocking renders aren't a concern for v0.1. Consider adding `startTransition` to `onSessionUpdated` if future profiling shows jank.

---

## End-to-End Acceptance

### Backend

```bash
cd backend && uv run pytest
uv run alembic upgrade head --sql  # verify no unexpected schema changes
```

### Frontend

```bash
cd frontend && pnpm typecheck && pnpm lint && pnpm test && pnpm build
```

### Real integration flow (PostgreSQL + Piston)

1. Create session → `nextAction: "submit_code_lab"` ✓
2. Submit failing code (e.g., no base case) → `mistake_analysis` appears → `nextAction: "review_mistake_analysis"` ✓
3. Click "标记完成" on mistake_analysis → `nextAction: "submit_node_feedback"` ✓
4. Fill node feedback form, submit → node/pack completed → `nextAction: "demo_loop_completed"` ✓
5. Verify `error_mode_stats` not double-counted in latest profile ✓
6. Re-run with passing code → no mistake_analysis → `nextAction: "submit_node_feedback"` ✓

### Edge cases

- Submit code_lab submission failure (422) → no mistake_analysis, `nextAction` stays `"submit_code_lab"`
- Piston infra failure → no mistake_analysis, `nextAction` stays `"submit_code_lab"`
- Submit node feedback without code_lab → 409
- Complete same resource twice → idempotent 200
- Complete code_lab resource → 409

---

## Key Design Decisions

- No new session states — session stays in `AWAITING_FEEDBACK`
- No new database migrations — all models/columns already exist
- `nextAction` is read-only derived by backend, never writable by frontend
- `mistake_analysis` content uses fixed template (v0.1 scope, no LLM)
- Resource feedback bundled in node feedback submission (single transaction)
- Code_lab gate for node feedback: at least one valid verdict required (doesn't need to pass)
- Profile after node feedback: preserve error_mode_stats/style_hint_stats verbatim (no double-counting)
- Frontend keeps form inputs straightforward and controlled for v0.1; use refs only when a value is truly transient and not rendered
- All new conditionals use ternary, not `&&`
