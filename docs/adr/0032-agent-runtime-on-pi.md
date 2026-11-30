# Adopt pi as the Agent Runtime

> **Note (2026-11-30):** `agent-learning-backend`, `agent-learning-frontend`, and `agent-learning-agent-runtime` have been merged into the single monorepo `HeZ2z/agent-learning`. Repository links and issue numbers below are historical records and no longer resolve; the runtime now lives in `agent-runtime/`.

**Status: accepted** — This ADR supersedes the "no microservices, no new dependencies" runtime decision in `docs/plan/agent-runtime-orchestration-and-tool-pool-refactor-plan.md`; the module-split history in that plan is retained.

## Context

The multi-agent backend for 1.0 currently runs on FastAPI, Celery, and Python workers. As specialist-agent actions multiply, the runtime layer has exposed several structural problems:

- State writes for `AgentRun` / `AgentTask` — the **Agent run** (`Agent 编排运行`) and **Agent work unit** (`Agent 工作单元`) — are scattered across orchestration, governance, and workers, so adding a second executor risks dual-write races.
- The event stream is derived from the run's current status, so fine-grained tool-call and step events cannot be replayed.
- The six domain tools in the tool pool are in-process synchronous functions; the capability allowlist only partially applies at dispatch time, and cross-process calls need a new authorization boundary.
- The agent loop, provider adapters, streaming output, and cancellation semantics have long been maintained by a bespoke Python runtime, at high cost and with difficulty keeping up with upstream capabilities.

pi is an MIT-licensed TypeScript agent harness. `@earendil-works/pi-agent-core` provides the agent loop, tool scheduling, cancellation, and events; `@earendil-works/pi-ai` provides provider adapters and streaming model calls. Both are currently at version 1.3.0 and require Node ≥ 22.19. The project adopts these two packages for the runtime layer, while the product boundary remains the 408 data-structures **exam-prep learning loop** (`备考学习闭环`), not a general-purpose agent platform.

## Decision

Adopt pi as the implementation of the **Agent runtime** (`Agent 运行时`): a separately deployed Node/TS sidecar service, with code in the new repository [`HeZ2z/agent-learning-agent-runtime`](https://github.com/HeZ2z/agent-learning-agent-runtime).

- Pin `@earendil-works/pi-agent-core@1.3.0` and `@earendil-works/pi-ai@1.3.0` exactly; do not use `^` or `~` ranges.
- Run the runtime as an internal HTTP service that is not publicly exposed; add it as the `agent-runtime` service via Docker Compose for local and demo environments.
- The FastAPI **backend service** (`后端服务`) retains **AgentRun / AgentTask state authority**, domain facts, governance policy, tool implementations, authorization, audit, the frontend SSE contract, and embeddings.
- The runtime calls backend tools and reports events through internal endpoints; it never connects directly to Postgres or Redis and never writes any learning domain facts.

### Responsibility split

| Capability | Owner |
| --- | --- |
| Agent loop, tool scheduling, per-run concurrency control, and tool registration from `allowedTools` hints | pi runtime |
| Provider selection, model calls, streaming deltas, abort propagation | pi runtime (`pi-ai`) |
| Mapping raw pi events to canonical events | pi runtime |
| In-memory run registry, health checks | pi runtime |
| `AgentRun` / `AgentTask` state machine and state writes | Backend service |
| Domain facts, governance policy, capability sets and allowlists, audit | Backend service |
| Implementation and execution of the six domain tools | Backend service (exposed over internal HTTP) |
| Public API, frontend SSE projection, embeddings | Backend service |
| Timeout watchdog, failure convergence, canary rollout, and rollback | Backend service |

The six domain tools are `vector_retrieval_tool`, `read_learning_session`, `read_student_profile`, `read_learning_path_node`, `read_resource_studio_context`, and `create_resource_studio_version`. The TypeScript side only declares TypeBox tool schemas aligned with the backend schemas and an HTTP bridge; it does not duplicate domain write logic.

### Deployment and credentials

- The runtime image is based on Node ≥ 22.19 and verifies the exact versions of both pi packages at startup; `GET /healthz` returns `{ status: "ok", version }`.
- The backend authenticates to the runtime with a service-level Bearer token (`AGENT_RUNTIME_TOKEN`); the runtime listens only on the Compose internal network and exposes no public port.
- For each run, the backend issues a short-lived **run-scoped credential** (`运行作用域凭据`). The runtime receives it in the run spec of `POST /v1/runs` and uses it only to call that run's tool endpoints and event-reporting endpoint.
- The run token is bound to at least `runId`; prefer `HMAC(secret, runId)` or hashed storage of a one-time random token. The backend compares in constant time, returns 401 on failure and 403 for tools beyond the allowed scope.
- Service tokens, run tokens, provider keys, and full tool inputs must not appear in events, logs, or frontend responses.

### Runtime contract

The runtime exposes the following internal APIs:

| Method | Path | Behavior |
| --- | --- | --- |
| `POST` | `/v1/runs` | Accepts a run spec; idempotent by `runId`; returns `202 { "accepted": true }` on success |
| `GET` | `/v1/runs/{runId}/events` | Streams canonical events over SSE; supports reconnect by `seq` and heartbeats |
| `POST` | `/v1/runs/{runId}/cancel` | Triggers `agent.abort()`; idempotent by `runId`; returns 202 on success |
| `GET` | `/healthz` | Liveness and version check |

The run spec of `POST /v1/runs` contains at least:

```json
{
  "runId": "uuid",
  "taskId": "uuid",
  "actionType": "generate_concept_explanation",
  "capabilitySet": "learning_page_resource_artifact",
  "allowedTools": ["vector_retrieval_tool", "create_resource_studio_version"],
  "input": {},
  "context": {},
  "toolBridge": {
    "baseUrl": "http://backend:8000",
    "runToken": "<run-scoped-token>"
  }
}
```

`capabilitySet` is the backend capability-set name (`后端能力集名称`); `allowedTools` serves only as a hint for the tools the runtime registers. The backend always re-validates against `AgentRun.capability_set` when executing a tool and never trusts the request body.

The backend provides the following internal endpoints to the runtime:

- `POST /internal/agent-tools/{toolName}`: headers `X-Agent-Run-Id`, `X-Agent-Run-Token`, body `{ "runId": "...", "args": { ... } }`; success returns `{ "ok": true, "result": ... }`, tool failure returns `{ "ok": false, "error": { "code": "...", "message": "..." } }`. Authorization failures and out-of-scope calls use 401/403; tool business failures are not disguised as transport errors.
- `POST /internal/agent-runs/{runId}/events`: reports canonical events in batches, idempotent by `(runId, seq)`; duplicate reports are not inserted twice.
- Neither internal endpoint appears in the public OpenAPI document.

Canonical event fields are fixed as `eventType`, `runId`, `seq`, `visibility`, `status`, `message`, `payload`, `createdAt`. `seq` increases monotonically within each run, the terminal event is unique, and no new events are produced after the connection closes. The runtime's SSE is for internal diagnostics and reconnects; the backend event log is the source of truth for persistence and frontend projection.

Event name mapping:

| pi event | Runtime canonical | Backend frontend projection |
| --- | --- | --- |
| `agent_start` | `run_started` | `turn_started` |
| `tool_execution_start` | `agent_step_started` | `agent_step_started` |
| `tool_execution_end` | `agent_step_completed` | Internal event, not consumed directly by the frontend |
| `agent_end` (normal, with artifact) | `artifact_created` | `artifact_created` |
| `agent_end` (normal) | `run_completed` | `turn_completed` |
| `agent_end` (abort) | `run_cancelled` | `turn_stopped` |
| `agent_end` (error) | `run_failed` | `turn_failed` |
| heartbeat | Not written to the event table | Keepalive only |

The frontend SSE is still served by the backend from the event log, and event names, fields, and `visibility=student` semantics remain unchanged; the backend's `/api/v1/agent-runs/{runId}/events` is the sole frontend contract, and the frontend never connects to the runtime directly.

### Rollout and rollback

- The backend configures `agent_runtime_backend: "python" | "pi"`, defaulting to `python`; per-`action_type` overrides support action-by-action canary rollout.
- Rollout order is controlled at the action level: `generate_concept_explanation` first, then the node conversation flow (`节点对话流`), material study (`资料研读`) and profile analysis (`画像分析`), and governance agents (`治理 Agent`).
- Dispatch may fall back to the Python worker or mark a configured failure only when it is confirmed that the runtime did not accept the run (for example, a connection failure or an explicit non-202 response). Once 202 is returned, later failures are handled as failures of that run and are not automatically re-run in Python, avoiding duplicate tool calls and dual writes. Scenarios where acceptance cannot be confirmed, such as timeouts, converge to failure without automatic fallback.
- Rollback means switching `agent_runtime_backend` back to `python` (or removing the corresponding action override) and redeploying the backend; the runtime may keep running and no data migration is needed.
- Cancellation is forwarded by the backend to the runtime, which calls `agent.abort()`; the backend watchdog converges non-terminal runs that time out or lose their heartbeat to `failed` and records `failure_type=timeout`. Cancellation does not promise to kill the process or roll back already committed domain transactions.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| **Standalone sidecar HTTP service (adopted)** | Clear process isolation and deployment boundary; health checks, cancellation, canary rollout, rollback, and independent upgrades can all be carried by Compose; the cost is one more operational component. |
| **Invoke pi via CLI / RPC** | The backend starts `pi --mode rpc` per run or maintains a long-lived stdio process. This removes the HTTP service, but multi-run concurrency, backpressure, cancellation propagation, process reaping, container health checks, and observability are all worse; tool callbacks still need an HTTP bridge, so actual complexity is not reduced. |
| **Port pi to Python** | Rewriting the agent loop, provider adapters, and event stream in Python has high maintenance cost, makes provider behavior hard to keep consistent with upstream, and forgoes fixes from pi version upgrades. |
| **Keep the existing Python runtime** | It cannot solve scattered state writes, non-replayable events, or cross-process tool calls, and the agent loop and provider adapters would still require long-term in-house maintenance. |

## Consequences

- The runtime layer is separated from Python workers, allowing the backend to focus on domain facts, state machines, governance, audit, and frontend contracts; pi handles the loop, providers, streaming, and cancellation it is better at.
- Adds Node ≥ 22.19, pnpm, and a separate image/Compose service; local development and CI must maintain both Python and TypeScript toolchains.
- pi 1.x may still introduce breaking changes, so pin to 1.3.0 exactly; every upgrade is handled as a separate issue and must pass golden tests.
- Cross-language debugging, event contract drift, and run-token leakage become new boundary risks; the ADR constrains these with canonical events, an idempotent event log, internal authorization, run-scoped tokens, and contract tests.
- The in-memory run registry in the runtime process is not a source of truth; after a process restart, the backend watchdog converges runs, and unfinished runs are never disguised as successful.
- pi-ai does not provide embeddings; vector retrieval and embeddings remain in the backend, which does not change the existing behavior of `vector_retrieval_tool`.
- This ADR does not change the visible collaboration-agent domain boundary of ADR-0030, nor does it turn the runtime into a second product state machine.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Breaking changes in pi 1.x | Pin 1.3.0 exactly and commit the lockfile; upgrades use a separate issue, run golden tests first, then roll out action by action. |
| Dual-write races between Python governance and pi orchestration | Phase 0 first consolidates `AgentRun` / `AgentTask` state writes; the runtime has no database write permission; only one backend dispatch per run; no fallback to Python after 202. |
| Difficult cross-language debugging | All logs, events, and errors carry `runId` / `taskId`; the canonical event log is replayable; use a mock runtime for backend integration tests and a faux provider for runtime tests. |
| Event contract drift | The canonical schema is defined in one place by the runtime, and the backend maps it to existing frontend event names; the mapping table and golden tests go into CI, and changes must update this ADR in sync. |
| New operational component | Internal-network-only reachability, healthcheck, resource limits, restart policy, and watchdog; `python` remains the default, so runtime failures do not affect the main flow. |
| Runtime restart loses in-memory state | Do not use the in-memory registry as a source of truth; the backend watchdog converges timed-out runs; a student retry creates a new run and never reuses the old execution state. |
| Token or sensitive input leakage | Separate service tokens from run tokens; constant-time comparison; log redaction; event payloads never record provider keys, full prompts, or tool inputs. |

## Phases

This ADR is delivered by [issue #10](https://github.com/HeZ2z/agent-learning/issues/10), and the overall migration is tracked by [Epic #12](https://github.com/HeZ2z/agent-learning/issues/12). Phase 0 introduces no pi dependency; it first makes the backend boundary real, then Phase 1 begins.

### Phase 0 — Backend hardening (prerequisite for the pi migration)

- [backend #7](https://github.com/HeZ2z/agent-learning-backend/issues/7): All run/task state writes go through orchestration; complete the `AgentTaskStatus` state machine.
- [backend #8](https://github.com/HeZ2z/agent-learning-backend/issues/8): Add the `agent_run_events` event table; change SSE to replay + tail.
- [backend #9](https://github.com/HeZ2z/agent-learning-backend/issues/9): Internal tool API, run token, and run-scoped capability enforcement.
- [backend #10](https://github.com/HeZ2z/agent-learning-backend/issues/10): Remove dead worker paths and clean up dispatch/dependency accounting.
- [backend #11](https://github.com/HeZ2z/agent-learning-backend/issues/11): Complete backend CI with PostgreSQL + Redis.

**Exit criteria**: state writes have a single entry point; events can be replayed by `seq`; the internal tool API's 401/403 behavior and idempotent event reporting are tested; the full `uv run pytest` passes; the backend still does not depend on pi.

### Phase 1 — pi sidecar and the first vertical slice

- [runtime #1](https://github.com/HeZ2z/agent-learning-agent-runtime/issues/1): Bootstrap the Node/TS service, exact dependencies, `/v1/runs`, SSE, cancel, healthcheck, and CI.
- [runtime #2](https://github.com/HeZ2z/agent-learning-agent-runtime/issues/2): Canonical event contract, pi event mapping, reconnect after disconnection, and golden tests.
- [runtime #3](https://github.com/HeZ2z/agent-learning-agent-runtime/issues/3): Backend tool bridge, abort propagation, timeouts, and error mapping.
- [runtime #4](https://github.com/HeZ2z/agent-learning-agent-runtime/issues/4): First action handler for `generate_concept_explanation`.
- [root #11](https://github.com/HeZ2z/agent-learning/issues/11): Register the runtime as the third submodule of the root repository.
- [backend #12](https://github.com/HeZ2z/agent-learning-backend/issues/12): pi dispatch client, feature flag, and timeout/cancellation/5xx tests.

**Exit criteria**: with `agent_runtime_backend=pi`, `generate_concept_explanation` completes end to end under a mock or faux provider; frontend SSE event names are unchanged; cancellation, timeouts, and 5xx are all tested; the default configuration still uses Python.

### Phase 2 — Business migration (action-by-action adoption)

- [backend #13](https://github.com/HeZ2z/agent-learning-backend/issues/13): Migrate the concept explanation workflow to pi.
- [backend #14](https://github.com/HeZ2z/agent-learning-backend/issues/14): Migrate node conversation turn streaming to pi.
- [backend #15](https://github.com/HeZ2z/agent-learning-backend/issues/15): Migrate the LLM calls for material study and profile analysis to pi.
- [backend #16](https://github.com/HeZ2z/agent-learning-backend/issues/16): Migrate Critic / Council / revision agents to pi.

**Exit criteria**: every action has parity tests and an independent rollback switch; frontend contracts, governance conclusions, and learning-fact write semantics do not regress; any action can be switched back to Python independently.

### Phase 3 — Wrap-up

- [backend #17](https://github.com/HeZ2z/agent-learning-backend/issues/17): Switch the default to pi and retire the old Python workers.

**Exit criteria**: `agent_runtime_backend=pi` is the default; old Python workers and duplicate dispatch paths are removed; the runbook records rollback by redeploying the previous backend image; the agreed bake period completes before configuration switches are removed.

## Superseded decision

The "no microservices, no new dependencies" runtime decision in `docs/plan/agent-runtime-orchestration-and-tool-pool-refactor-plan.md` is superseded by this ADR. The module split of **Agent run** (`Agent 编排运行`) / **Agent tool pool** (`Agent 工具池`), tool registration, and dispatch consolidation in that plan remain valid as historical design reference; its "pending implementation" status describes only the module-split work at that time and no longer represents the runtime deployment decision.

## References

- [pi.dev](https://pi.dev)
- [`earendil-works/pi`](https://github.com/earendil-works/pi)
- [`@earendil-works/pi-agent-core`](https://www.npmjs.com/package/@earendil-works/pi-agent-core)
- [`@earendil-works/pi-ai`](https://www.npmjs.com/package/@earendil-works/pi-ai)
- [Epic #12](https://github.com/HeZ2z/agent-learning/issues/12)
