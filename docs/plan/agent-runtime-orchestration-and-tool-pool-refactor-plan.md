# Implementation Plan: Agent Runtime orchestration module + tool pool module

> **Status: superseded（仅运行时决策部分）**
>
> 本计划的模块拆分、工具池职责划分和当前摩擦分析保留为历史设计参考；其中“不引入微服务、不新增依赖”的 Agent 运行时决策已由 [ADR-0032](../adr/0032-agent-runtime-on-pi.md) 取代。当前迁移程序见 [Epic #12](https://github.com/HeZ2z/agent-learning/issues/12)。
>
> 以下原文未删除；下方“待实施”仅描述当时的模块拆分计划，不再代表运行时部署决策。

> **Status**: 待实施
>
> This plan does not introduce a microservice or public API boundary split — keep the existing FastAPI + Agent 运行时 worker + Agent 任务队列 deployment model. The goal is to deepen the `Agent 编排运行` module and the `Agent 工具池` module, not to introduce microservices.

## Goal

Split the current backend Agent runtime into two stable modules:

1. `Agent 编排运行` module
2. `Agent 工具池` module

The first module owns run/task lifecycle, cancellation, event projection, and dispatch coordination.  
The second module owns tool registration, capability checks, and unified tool dispatch.

## Current Friction

- `backend/app/agent_runtime/runs.py` currently mixes run creation, conflict cancellation, and event replay.
- `backend/app/agent_runtime/workers/resource_generation.py` currently imports concrete retrieval logic directly and calls it inline.
- `backend/app/agent_runtime/capabilities.py` currently declares tool names but does not expose a real registry/execution seam.
- `backend/app/api/routes/resource_studio.py` currently imports the worker task directly, so dispatch is coupled to import paths.

This makes the interface shallow:

- orchestration logic is spread across route, runtime, and worker files
- tool availability is declared separately from tool execution
- adding a second tool would repeat the same direct-import pattern

## Decisions

1. Keep the split inside the existing backend service.
2. Register all tool names already listed in the current capability set from day one.
3. Make the tool pool expose:
   - registry
   - capability precheck
   - unified dispatch entry
4. Keep `create_resource_studio_version` in the `resource_studio` domain service.
5. Use `tool spec + handler name`, not raw callable objects, in the registry.
6. Perform fail-fast precheck during run creation.
7. Perform final capability validation during dispatch.

## Scope

### Orchestration module

Move the run-oriented logic into a dedicated package, likely under `backend/app/agent_runtime/orchestration/`.

Responsibilities:

- `AgentRun` creation
- `AgentTask` creation
- conflict cancellation
- run cancellation
- student-visible event projection
- orchestration metadata such as trigger/action mapping

Likely files:

- `backend/app/agent_runtime/runs.py`
- `backend/app/agent_runtime/action_registry.py`

### Tool pool module

Introduce a dedicated tool pool package or module, likely under `backend/app/agent_runtime/tool_pool/`.

Responsibilities:

- declare registered tool specs
- map tool names to handlers
- bind tool names to capability sets
- validate allowed tool usage
- dispatch handlers through one entrypoint

Likely files:

- `backend/app/agent_runtime/capabilities.py`
- new `backend/app/agent_runtime/tool_pool/*`
- `backend/app/agent_runtime/tools/vector_retrieval.py`

### Worker integration

Update `backend/app/agent_runtime/workers/resource_generation.py` to:

- ask the tool pool for the handler
- call dispatch through the new entrypoint
- stop importing tool implementation details directly

## Non-goals

- No microservice split
- No database ownership split
- No API contract rewrite
- No new dependency
- No broader learning-loop refactor beyond the orchestration/tool seam

## Phases

### Phase 1: Stabilize the seam

- extract orchestration-facing functions into the new module
- keep behavior unchanged
- move only the minimal imports needed to make the module boundary real

### Phase 2: Build the tool pool

- define tool specs for all six names currently in the capability set
- create the registry and dispatch entry
- add capability precheck and final dispatch validation
- keep the current vector retrieval implementation as the first concrete handler

### Phase 3: Rewire the worker

- replace direct tool imports in the worker with tool pool dispatch
- preserve current run/task/status transitions
- preserve current cancellation semantics

### Phase 4: Clean up and delete old coupling

- remove dead import chains
- delete now-redundant direct registry lookups
- verify there is one authoritative place for tool registration

## Verification

Use the smallest checks that prove the split holds:

- unit tests for tool registry coverage
- unit tests for precheck vs dispatch validation
- unit tests for orchestration cancellation and event projection
- `uv run pytest`

If schema or model fields change unexpectedly, also run:

- `uv run alembic upgrade head --sql`

## Acceptance Criteria

- `Agent 编排运行` logic is no longer mixed with tool execution details
- all six capability-set tool names are registered
- worker dispatch goes through one tool pool entrypoint
- `create_resource_studio_version` remains in the domain service
- no API contract or deployment boundary changes
- tests cover registry completeness and dispatch validation
