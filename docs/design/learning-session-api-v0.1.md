# v0.1 Learning Session API

## Purpose

The learning session is the top-level runtime container for one student's study flow. It is created **within the path page flow** after identity is established — not from the start page. The session lifecycle covers profiling, diagnosis, path planning, resource generation, learning, practice, and node feedback.

The notebook-like learning page uses an additional workspace subresource documented in [v0.1 Learning Workspace API](./learning-workspace-api-v0.1.md). This document remains the canonical contract for session lifecycle, profiling, code-lab, and node-feedback actions.

### Identity Prerequisite

Before any learning session can be created, the student must have an identity via the lightweight identity seam:

- `POST /identity` — create or restore identity (name + optional PIN)
- `GET /users/{id}/resume-context` — read-only resumption entry, returns `{ hasSession, sessionId?, nextAction?, nextActionTargetNodeId? }`

The identity seam is defined in [ADR-0020](../adr/0020-lightweight-identity-entry.md). All session operations require an existing `studentId` obtained from identity creation or restoration.

## API Shape

```text
POST /api/v1/learning-sessions
GET  /api/v1/learning-sessions/{sessionId}
POST /api/v1/learning-sessions/{sessionId}/profiling-submissions
POST /api/v1/learning-sessions/{sessionId}/code-lab-submissions
POST /api/v1/learning-sessions/{sessionId}/resources/{resourceItemId}/complete
POST /api/v1/learning-sessions/{sessionId}/node-feedback
GET  /api/v1/tasks/{taskId}
GET  /api/v1/code-lab-submissions/{submissionId}
```

## Create Learning Session

### Request

```json
{
  "studentId": "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
}
```

`studentId` is the shared public ID from the identity seam (`POST /identity`), where User and Student share the same ID 1:1. The frontend calls this endpoint from the **path page** pre-provisioning flow, not from the start page.

### Response

`201 Created` with a `Location: /api/v1/learning-sessions/{sessionId}` header and the same `LearningSessionView` body used by `GET`.

```json
{
  "sessionId": "b1a2c3d4-e5f6-7890-abcd-ef1234567890",
  "studentId": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "state": "IDLE",
  "currentProfileId": null,
  "currentLearningPathId": null,
  "currentLearningPack": null,
  "nextAction": "submit_profiling",
  "profilingProvider": null
}
```

The session starts in `IDLE` state with no profile, path, or pack. The Orchestrator derives `nextAction: submit_profiling` to guide the frontend to the path page's built-in profiling wizard.

### Conflict

If the student already has an active learning session, the API returns `409 Conflict` with error code `ACTIVE_LEARNING_SESSION_ALREADY_EXISTS`. Each student has at most one active learning session at a time. The frontend should use the existing session via `resume-context` rather than attempting to create a new one.

## Submit Profiling

### Request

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

### Response

`201 Created`. Profiling submission, initial profile, learning path, and preorder learning pack are created in a single transaction.

```json
{
  "profilingSubmissionId": "p1a2b3c4-d5e6-7890-abcd-ef1234567890",
  "newProfileId": "f4a78f18-07e2-41d9-a3f3-7fa8771288e0",
  "learningPathId": "a1b2c3d4-e5f6-7890-abcd-ef1234567891",
  "learningPackId": "b2c3d4e5-f6a7-8901-bcde-f12345678902",
  "session": {
    "sessionId": "b1a2c3d4-e5f6-7890-abcd-ef1234567890",
    "studentId": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
    "state": "AWAITING_FEEDBACK",
    "currentProfileId": "f4a78f18-07e2-41d9-a3f3-7fa8771288e0",
    "currentLearningPathId": "a1b2c3d4-e5f6-7890-abcd-ef1234567891",
    "currentLearningPack": {
      "learningPackId": "b2c3d4e5-f6a7-8901-bcde-f12345678902",
      "learningPathNodeId": "c3d4e5f6-a7b8-9012-cdef-123456789013",
      "status": "ready",
      "resources": [
        {
          "resourceItemId": "d4e5f6a7-b8c9-0123-defa-234567890124",
          "type": "personalized_note",
          "title": "前序遍历递归思路讲义",
          "summary": "用根、左、右的访问顺序理解递归遍历。",
          "sourceRefs": ["KB/tree/preorder_recursive"],
          "completionStatus": "pending"
        },
        {
          "resourceItemId": "e5f6a7b8-c9d0-1234-efab-345678901235",
          "type": "knowledge_card",
          "title": "前序遍历知识结构卡",
          "summary": "梳理递归基例、访问顺序和空树处理。",
          "sourceRefs": ["KB/tree/preorder_recursive"],
          "completionStatus": "pending"
        },
        {
          "resourceItemId": "f6a7b8c9-d0e1-2345-fabc-456789012346",
          "type": "practice_quiz",
          "title": "前序遍历顺序判断",
          "summary": "判断给定二叉树的前序遍历序列。",
          "sourceRefs": ["KB/tree/preorder_recursive"],
          "completionStatus": "pending"
        },
        {
          "resourceItemId": "a7b8c9d0-e1f2-3456-abcd-567890123457",
          "type": "code_lab",
          "title": "二叉树前序遍历函数补全",
          "prompt": "给定一棵二叉树的根节点 root，请补全 preorder_traversal 函数。",
          "functionSignature": "def preorder_traversal(root: Optional[TreeNode]) -> List[int]:",
          "sourceRefs": ["KB/tree/preorder_recursive"],
          "completionStatus": "pending"
        }
      ]
    },
    "nextAction": "submit_code_lab",
    "profilingProvider": "llm"
  }
}
```

`profilingProvider` records how the initial profile was created:
- `rule_based` — deterministic rule-based analysis
- `llm` — LLM profile creation succeeded
- `llm_fallback_rule_based` — LLM failed, fell back to rule-based

## Get Learning Session

`GET /api/v1/learning-sessions/{sessionId}` returns the same `LearningSessionView` shape as the Create and Profiling responses. It is the canonical frontend state projection.

The response includes `nextAction` (derived by the Orchestrator) and `profilingProvider` (read from the current `StudentProfile.analysis_provider`, or `null` when no profile exists).

## v0.1 Profiling Flow

v0.1 uses a two-step entry flow:

1. `POST /learning-sessions` creates an `IDLE` session with no profile, path, or pack.
2. `POST /learning-sessions/{sessionId}/profiling-submissions` accepts structured profiling evidence, runs `ProfileAnalysisService`, and creates `StudentProfile(v1)`, the first `LearningPath`, the first `LearningPathNode`, and a preorder `LearningPack` with four starter resources.

After profiling, the session state transitions to `AWAITING_FEEDBACK` and `nextAction` becomes `submit_code_lab`, entering the code-lab gate closed loop.

The first learning pack includes `personalized_note`, `knowledge_card`, `practice_quiz`, and `code_lab`. In the code-lab gate slice, only `code_lab` must have a working submission interaction. The other resources may be fixed read-only template resources, but they still appear in the learning pack view because they are part of the domain state.

Seed data may support tests, but the product demo path must create the session through this API.

## Profiling Error Rules

| Case | Status | Error |
|------|--------|-------|
| Session not found | 404 | `learning session not found` |
| Request shape invalid | 422 | FastAPI/Pydantic validation body |
| Profiling already completed | 409 | `profiling already completed` |
| Module not available in v0.1 | 422 | `PROFILING_MODULE_NOT_AVAILABLE` |

The 422 module-not-available body includes `selectedModules`, `currentlyAvailableModules`, and `supportedMainPathModules` for frontend error display.

## Submission Guard

`POST /api/v1/learning-sessions/{sessionId}/code-lab-submissions` is allowed only when:

- `LearningSession.state == "AWAITING_FEEDBACK"`
- `resourceItemId` belongs to `LearningSession.current_learning_pack_id`
- the resource item has `type="code_lab"`

Otherwise return `409 Conflict` for illegal workflow state or ownership mismatch.

## General Error Rules

- Return `422 Unprocessable Entity` for invalid request shape.
- `POST /api/v1/learning-sessions` returns `409 Conflict` with `ACTIVE_LEARNING_SESSION_ALREADY_EXISTS` if the student already has a session. The frontend should resume the existing session via `resume-context`.
- One active learning session per student. Create-vs-resume is handled by `POST /identity`, not by the session creation endpoint.

## Error Response Envelope

All error responses follow a three-field envelope:

```json
{
  "error": "MACHINE_CODE",
  "message": "Human-readable description",
  "details": {}
}
```

- `error`: stable machine code, naming follows HTTP status hierarchy:
  - `404` -- resource type (e.g. `LEARNING_SESSION_NOT_FOUND`)
  - `409` -- action semantics (e.g. `PROFILING_ALREADY_COMPLETED`)
  - `422` -- remediation responsibility (e.g. `REQUEST_VALIDATION_FAILED`, `PROFILING_MODULE_NOT_AVAILABLE`, `CODE_LAB_SUBMISSION_VALIDATION_FAILED`)
  - `503` -- product capability (e.g. `PROFILE_ANALYSIS_UNAVAILABLE`, `CONVERSATION_UNAVAILABLE`)
- `message`: human-readable description in Chinese
- `details`: structured context as an object; structure defined by the corresponding `error` machine code; empty object when no additional context

16 ErrorCode machine codes are centrally defined in `backend/app/api/error_codes.py`.

Current API behavior is consistent with this contract.

## Frontend Guard

The path page should disable the create-session control while the POST is in flight. Duplicate clicks are handled as a UI concern in v0.1, not by changing POST semantics. After identity is restored via `resume-context`, if `hasSession=true` the path page should skip session creation entirely and proceed to the existing session's `nextAction`.

## Non-goals (v0.1 边界)

- No full account system (JWT/OAuth/email/password).
- No multi-turn profiling conversation.
- No LLM diagnosis or path planning（diagnosis 与 path planning 仍为规则实现）。
- No public profile-version history API.

> **已超出 v0.1 原始边界的能力**（后续迭代已接入）：
> - **LLM 资源生成 Agent** — 包级结构化输出 + 整包 static 回退
> - **资料研读 LLM text seam** — 摘要、QA、局部资源的内容层 LLM 调用
