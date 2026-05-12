# v0.1 Async Task Model

## Decision

LearningPack generation and code_lab judging share one lightweight task lifecycle model, while keeping business result payloads separate.

This reduces frontend polling complexity without collapsing different domain concepts into one result object.

## Shared Status Enum

```text
queued
running
completed
failed
```

## Rule

Task status describes infrastructure lifecycle only. It does not describe learning outcome.

Examples:

- `status=completed` on a code-lab submission means judging completed, not that the student passed.
- `status=failed` means the infrastructure task failed, not that the student answered incorrectly.
- `passed=false` belongs to the code-lab judge result payload, not the task status.

## Task Kinds

v0.1 supports at least:

- `learning_pack_generation`
- `code_lab_submission`

## Shared Envelope

```json
{
  "taskId": "task_demo_001",
  "kind": "code_lab_submission",
  "status": "running",
  "stage": "executing_tests",
  "message": "正在运行测试用例",
  "createdAt": "2026-05-11T00:00:00Z",
  "updatedAt": "2026-05-11T00:00:03Z"
}
```

## Code Lab Completed Payload

```json
{
  "taskId": "task_code_001",
  "kind": "code_lab_submission",
  "status": "completed",
  "result": {
    "submissionId": "sub_demo_001",
    "passed": false,
    "failedCases": ["empty_tree"],
    "errorModeTags": ["NULL_SAFETY"],
    "sourceRefs": [
      "KB/tree/preorder_recursive",
      "KB/error_patterns/null_safety"
    ]
  }
}
```

## LearningPack Completed Payload

```json
{
  "taskId": "task_pack_001",
  "kind": "learning_pack_generation",
  "status": "completed",
  "result": {
    "learningPackId": "pack_demo_001",
    "version": 1,
    "resourceItemIds": [
      "res_note_001",
      "res_card_001",
      "res_quiz_001",
      "res_code_001"
    ]
  }
}
```

## Frontend Polling

The frontend may use a shared polling component or hook for all async tasks:

```text
GET /api/v1/tasks/{taskId}
```

The UI must branch on `kind` only after `status=completed`.

## Non-goals

- No WebSocket requirement in v0.1.
- No conflation of task failure with student failure.
- No separate Flask polling service.
