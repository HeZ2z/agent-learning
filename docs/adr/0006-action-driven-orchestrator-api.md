# Use action-driven APIs for the main learning flow

v0.1 exposes the main learning flow through action-driven APIs rather than free CRUD over profiles, paths, packs, or session state. This keeps the Orchestrator as the single owner of legal state transitions, prevents the frontend from re-implementing workflow logic, and makes the guided learning flow easier to test and explain.

Action-driven does not mean every endpoint is named as a verb command. External APIs should still use resource-oriented REST shapes when possible. For example, a student code submission is created as a resource under the active learning session:

```text
POST /api/v1/learning-sessions
POST /api/v1/learning-sessions/{sessionId}/code-lab-submissions
GET  /api/v1/tasks/{taskId}
GET  /api/v1/code-lab-submissions/{submissionId}
```

`POST /api/v1/learning-sessions` is the v0.1 entry point for the start page. In the first demo slice it may use a fixed template: create the learning session, initial profile version, first learning path, first learning pack, and preorder `code_lab` resource from server-side defaults. This keeps the resource hierarchy complete without requiring full profiling, diagnosis, or dynamic path planning before the first code_lab gate is proven.

> **Note (2026-05-28):** The fixed-template approach was used for the first demo slice and has been superseded by the two-step IDLE + profiling flow. `POST /learning-sessions` now creates an `IDLE` session with null pointers and `nextAction: submit_profiling`; `POST /profiling-submissions` creates the initial profile, path, and pack. See `docs/design/learning-session-api-v0.1.md` for the current API contract.

The Orchestrator remains responsible for validating session state, checking that the resource belongs to the current learning pack, creating the async task, and applying the resulting learning evidence. The frontend must not mutate session state, profile state, learning paths, or learning packs through free CRUD endpoints.
