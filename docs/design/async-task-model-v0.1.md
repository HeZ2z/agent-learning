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
Task `result` stores the minimal pointer needed to find the completed business resource. It is not the canonical business result.
For the first fixed v0.1 code lab, the backend may execute judging synchronously inside the submission request while preserving the async-shaped API contract. In that case, the response still returns `202 Accepted` with a `taskId`, and the task may already be `completed` by the time the frontend polls it.
Synchronous execution must still call the isolated judge service and must use a bounded timeout. A timeout or judge-service outage is `status=failed`, not `passed=false`.
v0.1 does not require a background worker or queue for code-lab judging; introduce one only when judge latency, concurrency, or multi-lab execution makes in-request bridging inadequate.
For a v0.1 `code_lab_submission`, `status=completed` means both judging and the minimal profile update caused by this submission have completed.

Examples:

- `status=completed` on a code-lab submission means judging completed, not that the student passed.
- `status=failed` means the infrastructure task failed, not that the student answered incorrectly.
- `passed=false` belongs to the code-lab judge result payload, not the task status.
- A completed `code_lab_submission` task points to `submissionId`; the full judge result is read from `GET /api/v1/code-lab-submissions/{submissionId}`.
- A timed-out Piston call leaves the task `failed` and the submission with judge infrastructure error details.
- A profile-update failure after successful judging leaves the task `failed`; the submission result remains persisted for audit, but the task must not claim the full submission side effects are complete.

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
  "stage": "judged",
  "message": "判题完成",
  "result": {
    "submissionId": "sub_demo_001"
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

Code-lab submission returns `202 Accepted` with both a `submissionId` and a `taskId`:

```json
{
  "submissionId": "sub_demo_001",
  "taskId": "task_code_001",
  "status": "queued"
}
```

The frontend may use a shared polling component or hook for all async tasks:

```text
GET /api/v1/tasks/{taskId}
```

The UI must branch on `kind` only after `status=completed`. For code-lab submissions, the UI may then read the final business result from:

```text
GET /api/v1/code-lab-submissions/{submissionId}
```

The frontend must not rely on whether judging actually ran in-request or in a background worker. It only observes the task lifecycle.

## Non-goals

- No WebSocket requirement in v0.1.
- No conflation of task failure with student failure.
- No separate Flask polling service.
- No worker or queue requirement for the first fixed code lab.
