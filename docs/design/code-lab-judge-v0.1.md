# v0.1 Code Lab Judge

## Decision

Use Piston as the code execution engine, isolated behind Docker, with FastAPI as the only API surface exposed to the frontend.

```text
React/Vite
  -> FastAPI code_lab submission API
    -> Judge adapter
      -> Piston internal API
        -> Docker/isolate execution
```

The frontend never calls Piston directly.

## API Shape

```text
POST /api/v1/code-labs/{codeLabId}/submissions
GET  /api/v1/code-lab-submissions/{submissionId}
```

## Submission Response

```json
{
  "submissionId": "sub_demo_001",
  "status": "queued"
}
```

## Polling Result

```json
{
  "submissionId": "sub_demo_001",
  "status": "completed",
  "passed": false,
  "failedCases": ["empty_tree"],
  "errorModeTags": ["NULL_SAFETY"],
  "sourceRefs": [
    "KB/tree/preorder_recursive",
    "KB/error_patterns/null_safety"
  ]
}
```

## Status Values

- `queued`
- `running`
- `completed`
- `failed`

`failed` means the judge infrastructure failed or the submission could not be evaluated. It is not the same as `passed=false`.

## Security Rules

- Piston is not exposed publicly.
- FastAPI is the only service reachable from the frontend.
- Only the Python runtime required for v0.1 code labs is enabled.
- Student code is persisted as raw text before execution.
- FastAPI performs static checks before sending code to Piston.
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
- Execution output length is capped.
- Memory and CPU are limited at the container or Piston layer.

## Judge Flow

1. Receive a code-lab submission from the frontend.
2. Persist the raw submitted code with `status=queued`.
3. Run static checks.
4. Mark `status=running`.
5. Execute the wrapped submission against each test case through Piston.
6. Compare outputs strictly.
7. Map failed cases and output patterns to predefined `errorModeTags`.
8. Persist `passed`, `failedCases`, `errorModeTags`, and `sourceRefs`.
9. Return the result through polling.

## Non-goals

- No Flask polling service in v0.1.
- No frontend direct access to Piston.
- No full online IDE.
- No package installation from student submissions.
- No WebSocket requirement for v0.1.
