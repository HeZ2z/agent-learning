# v0.1 Code Lab Judge

## Decision

Use Piston as the code execution engine, isolated behind Docker, with FastAPI as the only API surface exposed to the frontend.
For the first fixed v0.1 code lab, FastAPI may synchronously complete the judge adapter call inside the submission request while preserving the async-shaped API contract. Synchronous bridging still means calling Piston over HTTP; FastAPI must not execute untrusted student code in-process.
v0.1 does not introduce a worker or queue for code-lab judging; the stable task-polling API is the seam that allows that execution strategy to change later if judge latency or concurrency requires it.

```text
React/Vite
  -> FastAPI code_lab submission API
    -> Judge adapter
      -> Piston internal API
        -> Docker/isolate execution
```

The frontend never calls Piston directly.

Default backend development only requires PostgreSQL. Code-lab judging development or acceptance verification additionally requires starting Piston and verifying the configured Python runtime is installed.
Runtime installation and verification are handled by operations tooling or documented deployment commands. FastAPI startup, health checks, and submission requests do not install Piston runtimes.
The backend provides a read-only deployment gate script that checks `/api/v2/runtimes` and exits non-zero when the configured runtime is missing or Piston is unavailable; it does not install runtimes.
The root health endpoint does not call Piston. Judge readiness is exposed separately so code-lab infrastructure failures do not make unrelated learning-session, profile, path, or resource APIs appear unavailable.
The submission path does not preflight judge health; it executes directly and records infrastructure failures as task failures with `judge_error`.
The submission path does not retry Piston calls. A transient failure becomes an immediate infrastructure failure; a student retry creates a new submission and a new task.

## API Shape

```text
POST /api/v1/learning-sessions/{sessionId}/code-lab-submissions
GET  /api/v1/tasks/{taskId}
GET  /api/v1/code-lab-submissions/{submissionId}
```

The submission endpoint creates a code-lab submission resource inside the active learning session. It is resource-oriented REST on the outside, while the backend Orchestrator still validates the legal workflow transition and owns any profile or path side effects.

Request:

```json
{
  "resourceItemId": "res_code_001",
  "rawCode": "def preorder_traversal(root):\n    ..."
}
```

The frontend does not send `language`, `runtimeVersion`, or Piston-specific options. The backend selects the judge runtime from the resource item and code-lab definition.
For function-completion code labs, `rawCode` may be either a complete `preorder_traversal(root)` function definition or a function body. The backend normalizes both input modes into one executable function before static validation and judging.
The frontend must not send normalized code. `normalizedCode`, `inputMode`, and `normalizerVersion` are server-generated submission snapshot fields.

## Submission Response

Return `202 Accepted` when the submission is accepted for judging.
For the first fixed code lab, the returned task may already be completed because v0.1 can synchronously call Piston behind the async-shaped API. The `status` field reflects the current task status.

```json
{
  "submissionId": "sub_demo_001",
  "taskId": "task_code_001",
  "status": "completed"
}
```

If static validation rejects the submitted code before it enters the judge workflow, return HTTP 422 and do not create an async task or formal code-lab submission resource:

```json
{
  "error": "CODE_LAB_SUBMISSION_VALIDATION_FAILED",
  "message": "提交未进入判题。",
  "details": {
    "attemptId": "attempt_demo_001",
    "inputMode": "function_definition",
    "rejectionCode": "wrong_function_name",
    "violations": [
      {
        "code": "WRONG_FUNCTION_NAME",
        "message": "函数名必须是 preorder_traversal。",
        "line": 1,
        "column": 1
      }
    ]
  }
}
```

Rejected submissions must be written to `CodeLabSubmissionAttempt`, but they are not judge results and must not update the student profile.
`rejection_code` is a stable enum value; `violations` carries structured details and must not replace the stable rejection code.
`rejection_code` is the primary rejection reason derived from the main violation. `violations` keeps the full list for frontend display, troubleshooting, and analysis.
The top-level `error` machine code is always `CODE_LAB_SUBMISSION_VALIDATION_FAILED` for submission validation rejections. It identifies the client-facing error family, while `details.rejectionCode` and `details.violations[].code` carry rule-level detail.
The response includes `attemptId` so the frontend can report a traceable identifier for troubleshooting. It does not include `submissionId` or `taskId`.

## Task Polling Result

`GET /api/v1/tasks/{taskId}` returns lifecycle status and a result pointer:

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

## Submission Result

`GET /api/v1/code-lab-submissions/{submissionId}` returns the canonical judge result:

```json
{
  "submissionId": "sub_demo_001",
  "status": "completed",
  "passed": false,
  "failedCases": ["empty_tree"],
  "errorModeTags": ["NULL_SAFETY"],
  "styleHints": [],
  "sourceRefs": [
    "KB/tree/preorder_recursive",
    "KB/error_patterns/null_safety"
  ]
}
```

The task result must not duplicate `passed`, `failedCases`, `errorModeTags`, `styleHints`, or `sourceRefs`. Those fields belong to the code-lab submission resource.
The formal code-lab submission resource is an accepted normalized submission snapshot. It stores:

- `rawCode`: the exact student submission for audit and display.
- `normalizedCode`: the server-generated executable function used as the only judge input.
- `inputMode`: the detected input shape, such as `function_definition` or `function_body`.
- `normalizerVersion`: the version of the normalization rules that produced `normalizedCode`.

These snapshot fields are immutable after creation. Judge execution, error classification, and student-profile updates must use `normalizedCode` rather than reparsing `rawCode`.

`CodeLabSubmissionAttempt` is a separate audit and analysis record for every attempted code-lab submission, including requests rejected before formal judging. It records what happened without implying the submission was accepted for judging. Minimal fields:

- `id`
- `learningSessionId`
- `resourceItemId`
- `rawCode`
- `inputMode`: `function_definition`, `function_body`, or `unknown`
- `normalizerVersion`
- `status`: `accepted` or `rejected`
- `rejectionCode`: stable enum, nullable for accepted attempts
- `violations`: structured JSON array, not null, default `[]`
- `createdAt`

`inputMode` describes only the parsed input shape. It must not encode processing status. Examples:

- `inputMode=function_definition,status=rejected`: the student submitted `def foo(root): ...`.
- `inputMode=function_body,status=rejected`: the student submitted a function body containing a disallowed call.
- `inputMode=unknown,status=rejected`: the source cannot be reliably parsed as a module or as a wrapped function body.
- `inputMode=function_definition,status=accepted`: valid complete function definition.
- `inputMode=function_body,status=accepted`: valid function body wrapped by the platform.

Stable rejection codes:

- `invalid_syntax`
- `unsupported_top_level_construct`
- `wrong_function_name`
- `wrong_parameter_list`
- `disallowed_import`
- `disallowed_call`
- `disallowed_name`
- `normalization_failed`
- `static_validation_failed`

Violation shape:

```json
{
  "code": "WRONG_FUNCTION_NAME",
  "message": "函数名必须是 preorder_traversal。",
  "line": 1,
  "column": 1
}
```

`CodeLabSubmission` records the accepted and judged content. `CodeLabSubmissionAttempt` records audit, troubleshooting, and product-analysis facts.
Every `CodeLabSubmission` must reference its source attempt with a non-null unique `attemptId`.
The accepted submission snapshot duplicates `rawCode`, `inputMode`, and `normalizerVersion` from the attempt so the judge input is self-contained, but those values must remain consistent with the source attempt.

Relational constraints for v0.1:

- `code_lab_submissions.attempt_id` is `NOT NULL`, `UNIQUE`, and references `code_lab_submission_attempts.id`.
- An accepted attempt may have at most one formal submission.
- A rejected attempt must not have a formal submission.
- The rejected-attempt invariant is enforced in the service layer and covered by tests in v0.1; add a PostgreSQL trigger later only if audit requirements require database-level enforcement.

## Status Values

- `queued`
- `running`
- `completed`
- `failed`

`failed` means the judge infrastructure failed or the submission could not be evaluated. It is not the same as `passed=false`.

## Judge Health

```text
GET /api/v1/health/judge
```

The judge health endpoint is a read-only diagnostic for deployment acceptance, code-lab feature gates, and operations alerts. It is independent from the root `/health` endpoint.

Example response:

```json
{
  "status": "healthy",
  "piston_reachable": true,
  "configured_runtime": "3.11.0",
  "runtime_installed": true,
  "piston_version": "5.0.3",
  "latency_ms": 12
}
```

`status` may be `healthy`, `degraded`, or `unavailable`. `degraded` means Piston is reachable but the configured runtime is missing, so code-lab submissions would fail as judge infrastructure failures.

HTTP status mapping:

- `healthy`: HTTP 200
- `degraded`: HTTP 503
- `unavailable`: HTTP 503

This lets deployment scripts and code-lab feature gates use ordinary non-2xx failure handling while preserving detailed diagnostics in the response body.

The endpoint is intended to be protected by network or orchestration boundaries, not app-layer auth. That keeps shell gates and CI probes simple and avoids credential management for read-only diagnostics.

`piston_version` is optional diagnostic data. If the underlying Piston API does not expose a version, the response may set it to `null` without changing readiness.

The endpoint must not install runtimes or mutate Piston state.

## Security Rules

- Piston is not exposed publicly.
- FastAPI is the only service reachable from the frontend.
- Only the Python runtime required for v0.1 code labs is enabled.
- The required Piston runtime version is installed before serving submissions.
- FastAPI selects an already-installed runtime and never installs runtimes during a submission request.
- Health checks may report a missing Piston runtime, but they do not mutate Piston state.
- Student code is persisted as raw text before execution.
- FastAPI performs static pre-screening before sending code to Piston.
- Static pre-screening is not a security boundary; it only rejects obviously invalid or risky submissions before execution.
- Static validation failure is a request rejection, not a judge infrastructure failure. It returns HTTP 422 with `CODE_LAB_SUBMISSION_VALIDATION_FAILED` error envelope（attempt 的 rejection status 记录在 details 中，非顶层字段）, does not create an async task, and does not create a formal code-lab submission resource.
- The backend, not the client, generates normalized submissions. Clients cannot provide or override `normalizedCode`, `inputMode`, or `normalizerVersion`.
- Static validation rejection creates a `CodeLabSubmissionAttempt` audit record with a stable `rejectionCode` and structured `violations`.
- The security boundary is Piston isolation plus disabled networking, resource limits, execution timeout, and output cap.
- Block obvious unsafe constructs before execution:
  - `import`
  - `open`
  - `eval`
  - `exec`
  - `__import__`
  - `subprocess`
  - `socket`
  - filesystem and environment access
- Each execution has a timeout.
- The FastAPI-to-Piston HTTP call has a bounded timeout, for example 10 seconds.
- Execution output length is capped.
- FastAPI caps response output reading and validates the result payload.
- Process timeout, memory, CPU, network disabling, and filesystem isolation are enforced by the Piston/container deployment.

## Judge Flow

1. Receive a code-lab submission from the frontend.
2. Verify that the learning session is in `AWAITING_FEEDBACK`.
3. Verify that `resourceItemId` belongs to the current learning pack and has `type=code_lab`.
4. Create a `CodeLabSubmissionAttempt` with the raw code.
5. Detect whether the raw code is a complete function definition or a function body, then normalize it into one executable function with a recorded normalizer version.
6. Run static checks against the normalized submission.
7. If static validation fails, mark the attempt as `rejected`, persist `rejectionCode` and `violations`, and return HTTP 422 with `CODE_LAB_SUBMISSION_VALIDATION_FAILED` error envelope（attempt 的 rejection status 记录在 details 中，非顶层字段）; do not create a formal code-lab submission or async task.
8. If static validation passes, mark the attempt as `accepted`.
9. Persist the formal code-lab submission with `attemptId`, raw submitted code, normalized code, input mode, normalizer version, and `status=queued`.
10. Create an async task with `kind=code_lab_submission`.
11. Mark the submission and task as `running`.
12. Execute the wrapped submission against each test case through Piston.
13. Compare outputs strictly.
14. Map failed cases and output patterns to predefined `errorModeTags`.
15. Map passing-but-non-expected implementation styles to predefined `styleHints`.
16. Persist `passed`, `failedCases`, `errorModeTags`, `styleHints`, and `sourceRefs`.
17. Create a new `StudentProfile` version through the profile analysis boundary.
18. Update `LearningSession.current_profile_id` to point to the new profile version.
19. Mark the async task as `completed` with a code-lab result pointer.
20. Return the task and final result through polling.

If Piston times out or is unavailable, mark the task and submission as `failed`, persist `judge_error`, and do not emit `passed=false` as if the student answer failed. Infrastructure failure and student failure stay separate.
If the judge result is persisted but profile version creation or session pointer update fails, keep the submission result for audit, mark the async task as `failed`, and persist enough error detail to diagnose the profile-update failure. `completed` must mean the submission's required v0.1 side effects are done.
The judge must validate tags at two levels: every error tag must be in the global error-mode enum and allowed by the current code lab, and every style hint must be in the current code lab's style-hint set. The first preorder code lab may return only `BASE_CASE_MISSING`, `RECURSION_ORDER_WRONG`, and `NULL_SAFETY` in `errorModeTags`, and may return only `ITERATIVE_NOT_EXPECTED` in `styleHints`.

Implementation note: if v0.1 performs judging synchronously inside the request handler, leave a short code comment explaining that this is an intentional bridge implementation behind the stable async API shape, not a permanent worker substitute.

## Non-goals

- No Flask polling service in v0.1.
- No frontend direct access to Piston.
- No full online IDE.
- No package installation from student submissions.
- No WebSocket requirement for v0.1.
- No worker or queue requirement for the first fixed code lab.
