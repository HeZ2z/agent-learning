# v0.1 Learning Session API

## Purpose

The start page creates the top-level learning session resource through the backend API. This keeps the v0.1 resource hierarchy complete before nested resources such as code-lab submissions are created.

## API Shape

```text
POST /api/v1/learning-sessions
GET  /api/v1/learning-sessions/{sessionId}
```

## Create Request

```json
{
  "studentId": "demo_student"
}
```

## Create Response

Return `201 Created` with a `Location: /api/v1/learning-sessions/{sessionId}` header and the same `LearningSessionView` body used by `GET /api/v1/learning-sessions/{sessionId}`.

```json
{
  "sessionId": "session_demo_001",
  "studentId": "demo_student",
  "state": "AWAITING_FEEDBACK",
  "currentProfileId": "profile_demo_v1",
  "currentLearningPathId": "path_demo_001",
  "currentLearningPack": {
    "learningPackId": "pack_demo_001",
    "status": "ready",
    "resources": [
      {
        "resourceItemId": "res_note_001",
        "type": "personalized_note",
        "title": "前序遍历递归思路讲义",
        "summary": "用根、左、右的访问顺序理解递归遍历。",
        "sourceRefs": ["KB/tree/preorder_recursive"]
      },
      {
        "resourceItemId": "res_card_001",
        "type": "knowledge_card",
        "title": "前序遍历知识结构卡",
        "summary": "梳理递归基例、访问顺序和空树处理。",
        "sourceRefs": ["KB/tree/preorder_recursive"]
      },
      {
        "resourceItemId": "res_quiz_001",
        "type": "practice_quiz",
        "title": "前序遍历顺序判断",
        "summary": "判断给定二叉树的前序遍历序列。",
        "sourceRefs": ["KB/tree/preorder_recursive"]
      },
      {
        "resourceItemId": "res_code_001",
        "type": "code_lab",
        "title": "二叉树前序遍历函数补全",
        "prompt": "给定一棵二叉树的根节点 root，请补全 preorder_traversal 函数。",
        "functionSignature": "def preorder_traversal(root: Optional[TreeNode]) -> List[int]:",
        "sourceRefs": ["KB/tree/preorder_recursive"]
      }
    ]
  }
}
```

## Get Response

`GET /api/v1/learning-sessions/{sessionId}` returns the current learning-state projection needed by the frontend to resume the learning guide. It uses the same `LearningSessionView` body returned by successful creation. It may embed the current learning pack and stable resource summaries, but it must not expose ORM internals, historical profile versions, or orchestration context blobs.

```json
{
  "sessionId": "session_demo_001",
  "studentId": "demo_student",
  "state": "AWAITING_FEEDBACK",
  "currentProfileId": "profile_demo_v1",
  "currentLearningPathId": "path_demo_001",
  "currentLearningPack": {
    "learningPackId": "pack_demo_001",
    "status": "ready",
    "resources": [
      {
        "resourceItemId": "res_note_001",
        "type": "personalized_note",
        "title": "前序遍历递归思路讲义",
        "summary": "用根、左、右的访问顺序理解递归遍历。",
        "sourceRefs": ["KB/tree/preorder_recursive"]
      },
      {
        "resourceItemId": "res_card_001",
        "type": "knowledge_card",
        "title": "前序遍历知识结构卡",
        "summary": "梳理递归基例、访问顺序和空树处理。",
        "sourceRefs": ["KB/tree/preorder_recursive"]
      },
      {
        "resourceItemId": "res_quiz_001",
        "type": "practice_quiz",
        "title": "前序遍历顺序判断",
        "summary": "判断给定二叉树的前序遍历序列。",
        "sourceRefs": ["KB/tree/preorder_recursive"]
      },
      {
        "resourceItemId": "res_code_001",
        "type": "code_lab",
        "title": "二叉树前序遍历函数补全",
        "prompt": "给定一棵二叉树的根节点 root，请补全 preorder_traversal 函数。",
        "functionSignature": "def preorder_traversal(root: Optional[TreeNode]) -> List[int]:",
        "sourceRefs": ["KB/tree/preorder_recursive"]
      }
    ]
  }
}
```

This response is a contract view. It is acceptable for v0.1 because the current pack and its current resources are always needed together to render the next learning action. Future independent pack or resource endpoints can be added without exposing internal model shape.

The first learning pack includes `personalized_note`, `knowledge_card`, `practice_quiz`, and `code_lab`. In the code-lab gate slice, only `code_lab` must have a working submission interaction. The other resources may be fixed read-only template resources, but they still appear in the learning pack view because they are part of the domain state.

## v0.1 Template Behavior

The first demo slice does not implement full profiling, diagnosis, or dynamic path planning inside this endpoint. It creates a fixed server-side starter graph:

- `LearningSession`
- `StudentProfile(version=1)`
- first `LearningPath`
- first `LearningPathNode`
- first `LearningPack` with `personalized_note`, `knowledge_card`, `practice_quiz`, and `code_lab`
- preorder `code_lab` `ResourceItem`

The externally visible session state after creation is `AWAITING_FEEDBACK`. The fixed template has already prepared the first learning task, so the next valid student action is completing resources or submitting the current code lab.

Seed data may support tests, but the product demo path must create the session through this API.

## Error Rules

- Return `422 Unprocessable Entity` for invalid request shape.
- `POST /api/v1/learning-sessions` is not idempotent in v0.1. Repeating the request creates another session.
- Do not silently create-or-reuse by `studentId`; v0.1 has no one-active-session-per-student rule.
- Return `409 Conflict` only when a future explicit duplicate-session or idempotency policy is introduced and violated.

## Frontend Guard

The start page should disable the create-session control while the POST is in flight. Duplicate clicks are handled as a UI concern in v0.1, not by changing POST semantics.

## Submission Guard

`POST /api/v1/learning-sessions/{sessionId}/code-lab-submissions` is allowed only when:

- `LearningSession.state == "AWAITING_FEEDBACK"`
- `resourceItemId` belongs to `LearningSession.current_learning_pack_id`
- the resource item has `type="code_lab"`

Otherwise return `409 Conflict` for illegal workflow state or ownership mismatch.

## Non-goals

- No full account system in v0.1.
- No complete profiling or diagnosis flow in the first code-lab gate slice.
- No public profile-version history API.
