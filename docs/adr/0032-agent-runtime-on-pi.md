# Adopt pi as the Agent Runtime

**Status: accepted** — 本 ADR 取代 `docs/plan/agent-runtime-orchestration-and-tool-pool-refactor-plan.md` 中“不引入微服务、不新增依赖”的运行时决策；该计划的模块拆分历史保留。

## Context

1.0 的多 Agent 后端目前由 FastAPI、Celery 与 Python worker 承载。随着专业 Agent 动作增多，运行层暴露出几个结构性问题：

- `AgentRun` / `AgentTask`（即 **Agent 编排运行** / **Agent 工作单元**）的状态写入分散在 orchestration、governance 和 worker 中，引入第二个执行器后容易形成双写竞争。
- 事件流由 run 当前 status 反推，无法重放细粒度的工具调用与步骤事件。
- 工具池的六个领域工具是进程内同步函数，能力白名单只在 dispatch 时部分生效，跨进程调用需要新的鉴权边界。
- agent loop、provider 适配、流式输出和取消语义长期由自研 Python 运行时维护，成本高且难以跟上上游能力。

pi 是一个 MIT 许可的 TypeScript agent harness。`@earendil-works/pi-agent-core` 提供 agent loop、工具调度、取消和事件，`@earendil-works/pi-ai` 提供 provider 适配与流式模型调用；两者当前版本为 1.3.0，要求 Node ≥ 22.19。项目决定采用这两个包承载运行层，但产品边界仍是 408 数据结构 **备考学习闭环**，不是通用 Agent 平台。

## Decision

采用 pi 作为 **Agent 运行时** 的实现，形态为独立部署的 Node/TS sidecar 服务，代码位于新仓库 [`HeZ2z/agent-learning-agent-runtime`](https://github.com/HeZ2z/agent-learning-agent-runtime)。

- 精确锁定 `@earendil-works/pi-agent-core@1.3.0` 与 `@earendil-works/pi-ai@1.3.0`，不使用 `^` 或 `~` 范围。
- 运行时以内部 HTTP 服务运行，不对外暴露；通过 Docker Compose 作为 `agent-runtime` 服务加入本地与演示环境。
- FastAPI **后端服务** 保留 **AgentRun / AgentTask 状态权威**、领域事实、治理策略、工具实现、鉴权、审计、前端 SSE 契约和 embeddings。
- 运行时通过内部接口调用后端工具并上报事件；它不直接连接 Postgres 或 Redis，也不直接写入任何学习领域事实。

### Responsibility split

| 能力 | 归属 |
| --- | --- |
| agent loop、工具调度、单 run 并发控制 | pi 运行时 |
| provider 选择、模型调用、流式增量、abort 传播 | pi 运行时（`pi-ai`） |
| pi 原始事件到 canonical 事件的映射 | pi 运行时 |
| 内存 run registry、健康检查 | pi 运行时 |
| `AgentRun` / `AgentTask` 状态机与状态写入 | 后端服务 |
| 领域事实、治理策略、能力白名单、审计 | 后端服务 |
| 六个领域工具的实现与执行 | 后端服务（经内部 HTTP 暴露） |
| 公开 API、前端 SSE 投影、embeddings | 后端服务 |
| 超时 watchdog、失败收敛、灰度与回退 | 后端服务 |

六个领域工具是 `vector_retrieval_tool`、`read_learning_session`、`read_student_profile`、`read_learning_path_node`、`read_resource_studio_context` 和 `create_resource_studio_version`。TypeScript 侧只声明与后端 schema 对齐的 TypeBox 工具 schema 和 HTTP 桥接，不复制领域写入逻辑。

### Deployment and credentials

- 运行时镜像基于 Node ≥ 22.19，启动时校验两个 pi 包的精确版本；`GET /healthz` 返回 `{ status: "ok", version }`。
- 后端到运行时使用服务级 Bearer token（`AGENT_RUNTIME_TOKEN`）；运行时只监听 Compose 内部网络，不映射公网端口。
- 每次 run 由后端签发短期 **运行作用域凭据**。运行时在 `POST /v1/runs` 的 run spec 中收到它，并仅用它调用该 run 的工具接口与事件上报接口。
- run token 至少绑定 `runId`，建议使用 `HMAC(secret, runId)` 或一次性随机 token 的哈希存储；后端使用常量时间比较，失败返回 401，越权工具返回 403。
- 服务 token、run token、provider key 和完整工具入参不得写入事件、日志或前端响应。

### Runtime contract

运行时对外提供以下内部 API：

| Method | Path | Behavior |
| --- | --- | --- |
| `POST` | `/v1/runs` | 接收 run spec，按 `runId` 幂等；成功返回 `202 { "accepted": true }` |
| `GET` | `/v1/runs/{runId}/events` | SSE 输出 canonical 事件，支持按 `seq` 重连与 heartbeat |
| `POST` | `/v1/runs/{runId}/cancel` | 触发 `agent.abort()`，按 `runId` 幂等；成功返回 202 |
| `GET` | `/healthz` | 存活与版本检查 |

`POST /v1/runs` 的 run spec 至少包含：

```json
{
  "runId": "uuid",
  "taskId": "uuid",
  "actionType": "generate_concept_explanation",
  "capabilitySet": ["vector_retrieval_tool", "create_resource_studio_version"],
  "input": {},
  "context": {},
  "toolBridge": {
    "baseUrl": "http://backend:8000",
    "runToken": "<run-scoped-token>"
  }
}
```

运行时只把 `capabilitySet` 当作注册工具的依据；后端在执行工具时始终从 `AgentRun.capability_set` 重新校验，不信任请求体。

后端提供给运行时的内部接口：

- `POST /internal/agent-tools/{toolName}`：请求头 `X-Agent-Run-Id`、`X-Agent-Run-Token`，请求体 `{ "runId": "...", "args": { ... } }`；成功返回 `{ "ok": true, "result": ... }`，工具失败返回 `{ "ok": false, "error": { "code": "...", "message": "..." } }`。鉴权或越权使用 401/403，工具业务失败不伪装成传输错误。
- `POST /internal/agent-runs/{runId}/events`：批量上报 canonical 事件，按 `(runId, seq)` 幂等；重复上报不重复插入。
- 两个内部接口都不进入公开 OpenAPI 文档。

canonical 事件字段固定为 `eventType`、`runId`、`seq`、`visibility`、`status`、`message`、`payload`、`createdAt`。`seq` 在每个 run 内单调递增，终态事件唯一，连接关闭后不再产生新事件。运行时的 SSE 用于内部排查和重连；后端事件日志才是持久化与前端投影的事实源。

事件命名映射：

| pi 事件 | 运行时 canonical | 后端前端投影 |
| --- | --- | --- |
| `agent_start` | `run_started` | `turn_started` |
| `tool_execution_start` | `agent_step_started` | `agent_step_started` |
| `tool_execution_end` | `agent_step_completed` | 内部事件，不由前端直接消费 |
| `agent_end`（正常，有产物） | `artifact_created` | `artifact_created` |
| `agent_end`（正常） | `run_completed` | `turn_completed` |
| `agent_end`（abort） | `run_cancelled` | `turn_stopped` |
| `agent_end`（错误） | `run_failed` | `turn_failed` |
| heartbeat | 不落事件表 | 仅保活 |

前端 SSE 仍由后端从事件日志提供，事件名、字段和 `visibility=student` 语义保持不变；后端的 `/api/v1/agent-runs/{runId}/events` 是唯一前端契约，前端不直连运行时。

### Rollout and rollback

- 后端配置 `agent_runtime_backend: "python" | "pi"`，默认 `python`；支持按 `action_type` 覆盖，用于逐 action 灰度。
- 灰度顺序由 action 级别控制：先 `generate_concept_explanation`，再节点对话流、资料研读与画像分析、治理 Agent。
- 只有确认运行时未接受 run（例如连接失败或明确的非 202 响应）时，dispatch 才允许回退 Python worker 或按配置标记失败；一旦返回 202，后续失败按该 run 失败处理，不自动重跑 Python，避免重复工具调用和双写。超时等无法确认是否接受的场景按失败收敛，不自动回退。
- 回退操作是把 `agent_runtime_backend` 切回 `python`（或移除对应 action 覆盖）并重新部署后端；运行时可以继续运行，不需要数据迁移。
- 取消由后端转发到运行时，运行时执行 `agent.abort()`；后端 watchdog 将超时或失去心跳的非终态 run 收敛为 `failed`，并记录 `failure_type=timeout`。取消不承诺强杀进程，也不回滚已经提交的领域事务。

## Alternatives considered

| 方案 | 放弃理由 |
| --- | --- |
| **独立 sidecar HTTP 服务（采用）** | 进程隔离和部署边界清楚，健康检查、取消、灰度、回退和独立升级都可由 Compose 承载；代价是新增一个运维组件。 |
| **CLI / RPC 方式调用 pi** | 后端为每个 run 启动 `pi --mode rpc` 或维护长驻 stdio 进程。省掉 HTTP 服务，但多 run 并发、背压、取消传播、进程回收、容器健康检查和可观测性都更差；工具回调仍需要一条 HTTP 桥，实际复杂度没有降低。 |
| **Python 移植 pi** | 在 Python 中重写 agent loop、provider 适配和事件流，维护成本高，provider 行为难与上游保持一致，也失去 pi 版本升级带来的修复。 |
| **保留现有 Python 运行时** | 无法解决状态写入分散、事件不可重放和工具跨进程调用的问题，agent loop 与 provider 适配仍需长期自研。 |

## Consequences

- 运行层从 Python worker 中剥离，后端可以聚焦领域事实、状态机、治理、审计和前端契约；pi 负责它更擅长的 loop、provider、流式与取消。
- 新增 Node ≥ 22.19、pnpm 和独立镜像/Compose 服务，本地开发与 CI 需要同时维护 Python 和 TypeScript 两条工具链。
- pi 1.x 仍可能引入破坏性变更，因此精确 pin 到 1.3.0；任何升级都按独立 issue 处理，并必须通过 golden tests。
- 跨语言调试、事件契约漂移和 run token 泄露成为新的边界风险；ADR 通过 canonical 事件、幂等事件日志、内部鉴权、run 级 token 和契约测试约束这些风险。
- 运行时进程内存中的 run registry 不是事实源；进程重启后由后端 watchdog 收敛，未完成 run 不会伪装成成功。
- pi-ai 不提供 embeddings，向量检索与 embeddings 继续留在后端；这不影响 `vector_retrieval_tool` 的现有行为。
- 本 ADR 不改变 ADR-0030 的可见协作 Agent 领域边界，也不把运行时变成第二套产品状态机。

## Risks and mitigations

| 风险 | 缓解 |
| --- | --- |
| pi 1.x 破坏性变更 | 精确 pin 1.3.0 并提交 lockfile；升级单独 issue，先跑 golden tests，再逐 action 放量。 |
| Python 治理与 pi 编排双写竞争 | 阶段 0 先收口 `AgentRun` / `AgentTask` 状态写入；运行时没有数据库写权限；同一 run 只允许一个后端 dispatch；202 之后不回退 Python。 |
| 跨语言调试困难 | 所有日志、事件和错误都携带 `runId` / `taskId`；canonical 事件日志可重放；用 mock runtime 做后端集成测试，用 faux provider 做运行时测试。 |
| 事件契约漂移 | canonical schema 由运行时单点定义，后端映射到既有前端事件名；映射表和 golden tests 纳入 CI，变更需同步更新本 ADR。 |
| 新增运维组件 | 仅内网可达、healthcheck、资源限制、重启策略和 watchdog；默认 `python`，运行时故障不影响主流程。 |
| 运行时重启丢内存状态 | 不使用内存 registry 作为事实源；后端 watchdog 收敛超时 run；学生重试创建新 run，不复用旧执行态。 |
| token 或敏感入参泄露 | 服务 token 与 run token 分离；常量时间比较；日志脱敏；事件 payload 不记录 provider key、完整 prompt 或工具入参。 |

## Phases

本 ADR 由 [issue #10](https://github.com/HeZ2z/agent-learning/issues/10) 交付，整体迁移由 [Epic #12](https://github.com/HeZ2z/agent-learning/issues/12) 跟踪。阶段 0 不引入 pi 依赖，先把后端边界做真，再开始阶段 1。

### Phase 0 — 后端硬化（pi 迁移前置）

- [backend #7](https://github.com/HeZ2z/agent-learning-backend/issues/7)：所有 run/task 状态写入经过 orchestration，补齐 `AgentTaskStatus` 状态机。
- [backend #8](https://github.com/HeZ2z/agent-learning-backend/issues/8)：新增 `agent_run_events` 事件表，SSE 改为回放 + tail。
- [backend #9](https://github.com/HeZ2z/agent-learning-backend/issues/9)：内部工具 API、run token 与运行作用域能力强制。
- [backend #10](https://github.com/HeZ2z/agent-learning-backend/issues/10)：清理死 worker 路径和 dispatch/dependency 记账。
- [backend #11](https://github.com/HeZ2z/agent-learning-backend/issues/11)：补齐 PostgreSQL + Redis 的后端 CI。

**Exit criteria**：状态写入只有一个入口；事件可按 `seq` 重放；内部工具 API 的 401/403 与幂等事件上报有测试；全量 `uv run pytest` 通过；后端仍未依赖 pi。

### Phase 1 — pi sidecar 与首个纵切

- [runtime #1](https://github.com/HeZ2z/agent-learning-agent-runtime/issues/1)：bootstrap Node/TS 服务、精确依赖、`/v1/runs`、SSE、cancel、healthcheck 与 CI。
- [runtime #2](https://github.com/HeZ2z/agent-learning-agent-runtime/issues/2)：canonical 事件契约、pi 事件映射、断线重连与 golden tests。
- [runtime #3](https://github.com/HeZ2z/agent-learning-agent-runtime/issues/3)：后端工具桥、abort 传播、超时与错误映射。
- [runtime #4](https://github.com/HeZ2z/agent-learning-agent-runtime/issues/4)：`generate_concept_explanation` 首个 action handler。
- [root #11](https://github.com/HeZ2z/agent-learning/issues/11)：将 runtime 注册为根仓库第三子模块。
- [backend #12](https://github.com/HeZ2z/agent-learning-backend/issues/12)：pi dispatch 客户端、feature flag、超时/取消/5xx 测试。

**Exit criteria**：`agent_runtime_backend=pi` 时 `generate_concept_explanation` 可在 mock 或 faux provider 下端到端完成；前端 SSE 事件名不变；取消、超时和 5xx 均有测试；默认配置仍走 Python。

### Phase 2 — 业务迁移（逐 action 收编）

- [backend #13](https://github.com/HeZ2z/agent-learning-backend/issues/13)：概念讲解工作流迁移到 pi。
- [backend #14](https://github.com/HeZ2z/agent-learning-backend/issues/14)：节点对话 turn 流式迁移到 pi。
- [backend #15](https://github.com/HeZ2z/agent-learning-backend/issues/15)：资料研读与画像分析的 LLM 调用迁移到 pi。
- [backend #16](https://github.com/HeZ2z/agent-learning-backend/issues/16)：Critic / Council / revision agents 迁移到 pi。

**Exit criteria**：每个 action 都有 parity 测试和独立回退开关；前端契约、治理结论和学习事实写入语义不回归；任一 action 可单独切回 Python。

### Phase 3 — 收尾

- [backend #17](https://github.com/HeZ2z/agent-learning-backend/issues/17)：默认切换到 pi，退役旧 Python worker。

**Exit criteria**：默认 `agent_runtime_backend=pi`；旧 Python worker 与重复 dispatch 路径删除；运行手册记录通过重新部署上一个后端镜像回退的方式；删除配置开关前完成约定的 bake 期。

## Superseded decision

`docs/plan/agent-runtime-orchestration-and-tool-pool-refactor-plan.md` 中“不引入微服务、不新增依赖”的运行时决策由本 ADR 取代。该计划中的 `Agent 编排运行` / `Agent 工具池` 模块拆分、工具注册与 dispatch 收口仍然有效，作为历史设计参考保留；其“待实施”状态仅描述当时的模块拆分工作，不再代表运行时部署决策。

## References

- [pi.dev](https://pi.dev)
- [`earendil-works/pi`](https://github.com/earendil-works/pi)
- [`@earendil-works/pi-agent-core`](https://www.npmjs.com/package/@earendil-works/pi-agent-core)
- [`@earendil-works/pi-ai`](https://www.npmjs.com/package/@earendil-works/pi-ai)
- [Epic #12](https://github.com/HeZ2z/agent-learning/issues/12)
