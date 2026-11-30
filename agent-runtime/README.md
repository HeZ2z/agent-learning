# agent-learning-agent-runtime

基于 [pi](https://github.com/earendil-works/pi)（`@earendil-works/pi-agent-core` + `@earendil-works/pi-ai`）的 Agent Runtime sidecar，为 agent-learning 的 FastAPI 后端提供 agent loop、工具调度、provider 接入、取消与事件流。

本仓库已实现 **bootstrap（issue #1）**、**canonical 事件契约 / pi 事件映射（issue #2）**、**后端工具桥客户端（issue #3）**、首个真实 action **`generate_concept_explanation`（issue #4）**、**有界 run registry 生命周期（issue #6：并发背压、retention、优雅停机）** 与 **内部 provider 补全端点（issue #13：非 agent LLM 调用）**。bootstrap action 继续使用 pi 的 `fauxProvider()` 执行，不访问外部网络、不需要 LLM key；`generate_concept_explanation` 默认也运行在 faux provider 上（测试与本地演示），生产通过 `RUNTIME_PROVIDER=openai-compatible` 接入真实模型。6 个后端工具的 TypeBox schema、pi 适配层与确定性工具调用已接入 action 层。

## 架构与边界

```text
FastAPI backend (领域事实 / AgentRun / AgentTask / SSE 前端契约 / 内部工具 API)
        ^
        |  Bearer token，HTTP + SSE（/v1/*）
        |  X-Agent-Run-Id + X-Agent-Run-Token（POST /internal/agent-tools/{toolName}）
        v
agent-learning-agent-runtime (本服务)
        |
        |  pi Agent loop / AgentEvent
        v
provider（`RUNTIME_PROVIDER=faux` 或 `openai-compatible`）
```

- **后端是权威**：`AgentRun` / `AgentTask` 状态、业务事实、工具实现、能力裁决与面向前端的 SSE 契约留在 FastAPI。
- **本服务只负责执行面**：接收 run spec、驱动 pi Agent、把 pi 事件映射为 canonical 事件、转发取消、通过内部 HTTP 调用后端工具。
- **状态不持久化、单副本假设**：run registry 与 SSE 订阅都是进程内状态；registry 按 `MAX_CONCURRENT_RUNS` / `RUN_RETENTION_MS` / `RUN_RETENTION_MAX` 有界，详见「运行限制与生命周期」与「已知限制」。
- **Node ≥ 22.19**：与 pi 的 `engines` 对齐。TypeScript strict + ESM，HTTP 使用 Node 内置 `node:http`，不引入 Web 框架。

## 环境变量

| 变量 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `AGENT_RUNTIME_TOKEN` | 是 | — | `/v1/*` 的 Bearer token；缺失或为空时进程启动失败 |
| `RUNTIME_PROVIDER` | 否 | `faux` | provider 选择：`faux`（本地/测试，无网络）或 `openai-compatible` |
| `LLM_BASE_URL` | 否 | `https://api.openai.com/v1` | OpenAI 兼容 API 的 base URL；仅 `openai-compatible` 时使用 |
| `LLM_API_KEY` | `openai-compatible` 时是 | — | LLM API key；不写入日志或事件 |
| `LLM_MODEL` | `openai-compatible` 时是 | — | 模型 id；faux 模式忽略该变量 |
| `HOST` | 否 | `0.0.0.0` | 监听地址 |
| `PORT` | 否 | `8080` | 监听端口（1–65535） |
| `HEARTBEAT_INTERVAL_MS` | 否 | `15000` | SSE heartbeat 间隔（100–300000 ms） |
| `MAX_CONCURRENT_RUNS` | 否 | `20` | 同时处于 `running` / `cancelling` 的 run 上限（1–10000）；超限时 `POST /v1/runs` 返回 `429 capacity_exceeded` |
| `RUN_RETENTION_MS` | 否 | `900000` | 终态 run 的事件历史 / registry 记录保留时长（0–86400000 ms）；`0` 关闭 TTL 回收 |
| `RUN_RETENTION_MAX` | 否 | `200` | 最多保留的终态 run 数（0–1000000）；超出按终态时间淘汰最旧；`0` 关闭数量淘汰 |
| `SHUTDOWN_GRACE_MS` | 否 | `10000` | SIGTERM / SIGINT 后等待 in-flight run 收尾的时间（0–300000 ms），超时强制 abort 并退出 |
| `EVENT_PAYLOAD_LIMIT_BYTES` | 否 | `262144` | 单个 canonical 事件 `payload` 的 JSON 序列化上限（1024–16777216 bytes，默认 256 KiB） |
| `LOG_LEVEL` | 否 | `info` | `debug` / `info` / `warn` / `error` |

`RUNTIME_PROVIDER` 缺省为 `faux`：测试与本地运行不读取 `LLM_API_KEY`、不访问网络。选择 `openai-compatible` 时必须提供 `LLM_API_KEY` 与 `LLM_MODEL`，否则进程启动失败；`LLM_BASE_URL` 仍默认指向 OpenAI 公共端点。provider 通过 pi-ai 的 `createModels()` / `createProvider()` / `openAICompletionsApi()` 构造，见 `src/providers/models.ts`。

日志为单行 JSON，只记录 run 元数据与状态，不记录 token 或请求头。healthz 不鉴权，其余路径均要求 `Authorization: Bearer <token>`。工具桥的 run 作用域凭据不来自环境变量，而是由每个 run spec 的 `toolBridge.runToken` 提供。

## 运行限制与生命周期（issue #6）

run registry 仍是进程内状态，但有明确的容量、retention 与停机边界。

### 并发与背压

- 「运行中」指 `status` 为 `running` 或 `cancelling` 的 run；终态 run 不占用并发额度。
- 达到 `MAX_CONCURRENT_RUNS` 后，新 run 不会被注册，`POST /v1/runs` 返回：

  ```json
  { "error": { "code": "capacity_exceeded", "message": "max concurrent runs reached; retry after an in-flight run finishes" } }
  ```

- 相同 `runId` 的重复提交仍按幂等返回 `202 { "accepted": true }`，即使 registry 已满。
- 运行中的 run 完成、失败或被取消后额度立即释放，后续请求可再次被接受。
- 被拒绝的 run 不进入事件历史，也不会出现在 `GET /v1/runs`；拒绝会写入 warning 日志（含 `runId` / `taskId` / 当前并发数，不含请求体或凭据）。

### 终态 retention

- run 进入终态（`completed` / `failed` / `cancelled`）后，事件历史与 registry 记录保留 `RUN_RETENTION_MS`；默认 15 分钟，`0` 关闭 TTL 回收。
- 终态 run 数超过 `RUN_RETENTION_MAX`（默认 200）时，按 `finishedAt` 淘汰最旧的记录；`0` 关闭数量淘汰。
- 回收在 run 进入终态时以及周期性 sweep 中执行；到期/超量后：
  - `GET /v1/runs` 不再列出该 run；
  - `GET /v1/runs/{runId}/events` 返回 `404 run_not_found`；
  - 事件数组与 SSE listeners 被清空，避免长时间运行的内存增长。
- **retention 只影响 SSE 回放窗口**，不改变已经发生的业务事实；跨重启收敛仍由后端 watchdog 负责。
- 聚合配置示例：`RUN_RETENTION_MS=900000 RUN_RETENTION_MAX=200`；如需保留更久，应同时调大两个值，并评估进程内存。

### 事件 payload 上限

- `EVENT_PAYLOAD_LIMIT_BYTES`（默认 262144 = 256 KiB）限制**单个 canonical 事件 `payload` 字段的 JSON 序列化字节数**，不含 envelope 其他字段。
- 超限时不会写入该事件，也不会静默截断；run 以 `run_failed` 结束，payload 为：

  ```json
  { "code": "event_payload_too_large", "message": "event payload for <eventType> is <n> bytes; limit is <limit> bytes" }
  ```

- 该规则对 `artifact_created` 与终态 `run_completed.output` 同样生效。
- 请求体上限保持 1 MiB，超过返回 `413 payload_too_large`。

### 优雅停机

- `src/index.ts` 监听 `SIGTERM` / `SIGINT`，停机逻辑由 `createShutdownHandler({ runs, server, logger, graceMs, exit })` 构建且可单测（测试注入 exit / server，不发送真实信号）。
- 顺序：停止接受新连接 → 对全部运行中 run 发起 abort（取消原因 `shutdown`）→ 等待 prompt settle 并写出 `run_cancelled`（payload `{ "reason": "shutdown" }`）→ 最多等待 `SHUTDOWN_GRACE_MS`。
- 在 grace 内全部收尾则 `process.exit(0)`；超时则再次 abort、强制断开 SSE/keep-alive 连接，并以 `1` 退出。
- 停机期间新连接会被拒绝；已建立的 SSE 连接在 grace 内仍可收到终态事件。

### 部署假设

- 仍按**单副本**部署：run registry 与 SSE 订阅都是进程内状态，多副本之间不共享 run 或事件历史。
- 本 issue 不实现多副本共享 registry、跨重启持久化或事件日志外置；这些由后续独立 issue 处理。
- retention 上限是进程内存的硬边界；部署时应结合并发数与事件 payload 上限评估内存。

## Canonical 事件契约

事件 envelope 固定为 8 个字段，由 `src/runs/events.ts` 定义并在写入 registry 前通过 `assertRunEvent` 做运行时校验。SSE 的 `data` 就是同一个 envelope。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `eventType` | 枚举 | `run_started` / `agent_step_started` / `agent_step_completed` / `artifact_created` / `run_completed` / `run_failed` / `run_cancelled` |
| `runId` | string | 本次 run 的 id |
| `seq` | number | run 内从 1 开始、单调递增且连续；SSE `id` 使用该值 |
| `visibility` | `"student"` \| `"internal"` | 默认 `student`；当前所有事件均为 `student` |
| `status` | 枚举 | `running` / `completed` / `failed` / `cancelled`；非终态事件为 `running`，终态事件与自身类型匹配 |
| `message` | string | 产品可读文案，不承载机器字段 |
| `payload` | object | 事件专属数据；不得包含 provider key、完整 prompt 或工具输入 |
| `createdAt` | string | ISO-8601 UTC 时间戳（毫秒精度） |

事件类型、`status` 与 payload：

| `eventType` | `status` | `message` | `payload` |
| --- | --- | --- | --- |
| `run_started` | `running` | `已开始处理` | `{ taskId, actionType, capabilitySet, allowedTools }` |
| `agent_step_started` | `running` | `正在执行：<toolName>` | `{ toolName, toolCallId }` |
| `agent_step_completed` | `running` | `已完成：<toolName>` 或 `执行失败：<toolName>` | `{ toolName, toolCallId, isError, durationMs? }` |
| `artifact_created` | `running` | `已生成学习产物` | action 通过运行上下文提交的 artifact 对象 |
| `run_completed` | `completed` | `处理完成` | `{ output, stopReason }` |
| `run_failed` | `failed` | `处理失败` | `{ code, message }` |
| `run_cancelled` | `cancelled` | `已取消处理` | `{ reason }` |

不变量：

- 每个 run 的第一个事件是 `run_started`，`seq` 从 1 开始连续递增。
- 终态事件唯一，且是 SSE 历史中的最后一个事件；终态之后不再产生任何事件。
- 内部状态 `cancelling` 只出现在 `GET /v1/runs` 摘要中；取消完成前产生的非终态事件仍标记 `status=running`。
- 本服务不写后端数据库；事件历史只保存在进程内 registry，供 SSE 回放。

### pi → canonical 映射

`RunManager` 在调用 `agent.prompt()` 前订阅 `agent.subscribe`，按下面的表映射：

| pi 事件 | canonical 事件 | 处理方式 |
| --- | --- | --- |
| `agent_start` | `run_started` | 触发唯一的 `run_started`；同时写入 run spec 元数据 |
| `tool_execution_start` | `agent_step_started` | payload 含 `toolName`、`toolCallId` |
| `tool_execution_end` | `agent_step_completed` | payload 含 `toolName`、`toolCallId`、`isError`、可选 `durationMs` |
| `agent_end`（正常） | `run_completed` | prompt settle 后由 `RunManager` 裁决 |
| `agent_end`（取消请求） | `run_cancelled` | prompt settle 后由 `RunManager` 裁决；不产生第二个终态 |
| `agent_end`（错误） | `run_failed` | prompt settle 后由 `RunManager` 裁决 |
| `turn_start` / `turn_end` / `message_*` / `tool_execution_update` | — | 不进入 canonical 流 |
| heartbeat | — | 仅 SSE keepalive，不写入事件历史 |

`artifact_created` 由 action 层通过运行上下文主动上报，而不是在 `agent_end` 时猜测：

```ts
const agent = createAgent(spec, context);
// action 执行期间：
context.emitArtifact({ kind: "learning_page", title: "快速排序" });
```

bootstrap faux action 不产生 artifact；`generate_concept_explanation` 在版本写入成功后通过该入口上报 artifact。artifact 事件在 `run_completed` 之前按 `seq` 顺序写入历史。

## Action 层（issue #4）

`RunManager` 按 `actionType` 从 action registry 取工厂，构造一个 action 后先订阅 agent 事件、再执行 action：

```ts
const action = createAction(spec, context, dependencies);
record.agent = action.agent;          // RunManager 订阅 action.agent
await action.execute(action.agent);  // 终态仍由 RunManager 裁决
```

```ts
interface RunAction {
  agent: Agent;
  execute(agent: Agent): Promise<void>;
}
```

- **`ActionDependencies`**：`provider`（进程级 `RuntimeModelProvider`）与 `createToolBridgeClient`。测试通过注入 faux provider 脚本化 LLM 输出。
- **`RunContext`**：`runId` / `taskId` / `signal` / `emitArtifact(payload)` / `runToolStep(toolName, fn)`。
  - `signal` 在 `POST /v1/runs/{runId}/cancel` 时 abort，action 必须把它传给工具桥调用。
  - `runToolStep` 执行一次确定性后端工具调用，并按与 pi 工具执行相同的 envelope 发 `agent_step_started` / `agent_step_completed`；工具失败时 `isError=true` 后原样重新抛出。
- **bootstrap 保持原行为**：`bootstrap.echo` 仍用 faux provider 直接 prompt，不产生 artifact；终态裁决与事件序列不变。
- **未知 action**：返回 `run_failed`，payload code 为 `unsupported_action`。

当前 registry：

| `actionType` | 说明 |
| --- | --- |
| `bootstrap.echo` | 运行时自检/回归用 faux action，直接 prompt `input.prompt` |
| `generate_concept_explanation` | Resource Studio 补充讲解卡：检索引用 → LLM 生成 → 校验 → 写入版本 → artifact |

### `generate_concept_explanation`

输入（`run spec.input`）：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `prompt` | 是 | 学生请求，检索 query 与生成上下文都使用它 |
| `learningSessionId` | 是 | 学习会话 id（后端 UUID 字符串） |
| `learningPathNodeId` | 是 | 学习路径节点 id（后端 UUID 字符串） |
| `sourceMessageId` | 否 | 来源助手消息 id；写入 `generation_input` 与 LLM user payload，不拼接正文 |
| `sourceMessageText` | 否 | 来源助手消息正文；由后端派发注入，提供时必须为非空字符串。参与检索 `query_text` 与 LLM user payload（`sourceAssistantMessage`），不写入 `generation_input` |

run spec 还必须提供 `toolBridge`；缺少时 action 以 `transient` 失败。

流程（与 Python worker 语义一致）：

1. `vector_retrieval_tool`：`{ learning_path_node_id, query_text, top_k: 5, allow_one_hop: true }`；`query_text` 为 `prompt` 与可选 `sourceMessageText` 以 `\n` 拼接并去空白（无正文时仅 `prompt`），与 Python worker 的 `"\n".join([prompt, source.content])` 语义一致；结果规范化为 Studio citation。检索失败或无引用映射为 `semantic`。
2. 用固定 system prompt（408 数据结构备考、严格 JSON、只基于 citations）调用一次 LLM；user JSON 包含 `studentPrompt`、citations 与可选 `sourceAssistantMessage`（来源正文），与 Python worker 对齐。
3. 本地校验响应：JSON 对象；顶层 `title`；`content` 为对象且包含非空 `title` / `summary` / `explanation` / 非空字符串数组 `key_points`；允许可选 `example` / `common_misconceptions` / `next_step`；禁止 `quiz` / `mastery_delta` / `profile_patch` / `path_change` / `completion_gate` / `difficulty_score`。允许用 Markdown JSON 代码块包裹响应。任何不合法映射为 `validation_failed`，且不会调用写入工具。
4. `create_resource_studio_version`：`{ learning_session_id, learning_path_node_id, title, content, citations, generation_input }`；`generation_input` 含 `agentRunId` / `agentTaskId` / `promptPreview` / 可选 `sourceMessageId` / `citationIds`。工具失败映射为 `transient`。
5. 校验返回的 `versionId` 后发出 `artifact_created`，payload 固定为：

```json
{
  "resourceStudioVersionId": "<version uuid>",
  "resourceType": "concept_explanation",
  "title": "<version title>"
}
```

成功事件顺序：

```text
run_started
agent_step_started(vector_retrieval_tool)
agent_step_completed(vector_retrieval_tool)
agent_step_started(create_resource_studio_version)
agent_step_completed(create_resource_studio_version)
artifact_created
run_completed
```

失败码（`run_failed.payload.code`，与后端 `failure_type` 对齐）：

| code | 触发条件 |
| --- | --- |
| `semantic` | 检索工具失败、返回空引用或引用结构非法 |
| `validation_failed` | action 输入缺失；LLM 输出非 JSON、缺字段、`key_points` 非法或包含禁止字段 |
| `transient` | 缺少 `toolBridge`、LLM/provider 错误、写入版本失败或返回缺少 version id |

取消优先于失败：取消请求后以 `run_cancelled`（`reason: "cancelled_by_request"`）结束，不产生 `run_failed`；in-flight 工具请求通过 `RunContext.signal` 中止。

## HTTP API v1

错误统一返回：

```json
{ "error": { "code": "invalid_run_spec", "message": "..." } }
```

### `GET /healthz`

无需鉴权。监听端口上的 liveness 探针：

```json
{ "status": "ok", "version": "0.1.0" }
```

### `POST /v1/runs`

接受 run spec 并异步执行，返回 `202`：

```json
{ "accepted": true }
```

请求体：

```json
{
  "runId": "run-123",
  "taskId": "task-456",
  "actionType": "generate_concept_explanation",
  "capabilitySet": "learning_page_resource_artifact",
  "allowedTools": ["vector_retrieval_tool", "create_resource_studio_version"],
  "input": {
    "prompt": "解释一下快速排序的时间复杂度",
    "learningSessionId": "11111111-1111-4111-8111-111111111111",
    "learningPathNodeId": "22222222-2222-4222-8222-222222222222"
  },
  "context": { "studentId": "s-1" },
  "toolBridge": {
    "baseUrl": "http://backend:8000",
    "runToken": "<run-scoped-token>"
  }
}
```

- `runId` / `taskId` / `actionType`：非空字符串；`actionType` 必须是 runtime 已注册的 action（见「Action 层」）。
- `capabilitySet`：**后端能力集名称**（`AgentRun.capability_set`），非空字符串，例如 `learning_page_resource_artifact`。后端以该名称作为能力裁决依据；当前 runtime 仅透传并写入 `run_started`。
- `allowedTools`：可选的字符串数组，缺省 `[]`，数组每项为非空字符串。**仅作为运行时注册工具的提示**，例如 `["vector_retrieval_tool"]`，不是授权依据。
- `input.prompt`：非空字符串。bootstrap action 直接把它作为 prompt；`generate_concept_explanation` 的完整输入见「Action 层」。
- `context`：可选 JSON 对象，默认 `{}`。
- `toolBridge`：可选。提供时 `baseUrl` 必须是 http(s) URL（忽略结尾 `/`），`runToken` 必须是**非空字符串**；缺省表示该 run 不启用工具桥，bootstrap 继续可用，`generate_concept_explanation` 会以 `transient` 失败。凭据只保存在进程内 run spec，不写入 run 摘要、日志或 canonical 事件，并且只用于该 `runId` 的内部工具调用与 canonical 事件上报（`POST /internal/agent-runs/{runId}/events`，见「后端事件上报」）。
- **幂等**：相同 `runId` 重复提交返回 `202 { accepted: true }`，不会重复创建或执行 agent；payload 不参与比较。
- **背压**：运行中 run 达到 `MAX_CONCURRENT_RUNS` 时返回 `429 capacity_exceeded`，被拒绝的 spec 不注册、不执行（见「运行限制与生命周期」）。
- 请求体上限 1 MiB（超限 `413 payload_too_large`）；非法 JSON 返回 `400 invalid_json`，非法 spec 返回 `400 invalid_run_spec`。

> `capabilitySet` 是后端能力集名称；`allowedTools` 仅作为运行时注册工具的提示；后端执行工具时始终从 `AgentRun.capability_set` 重新校验，不信任请求体。`generate_concept_explanation` 只通过 run spec 的 `toolBridge` 调用后端工具，不直接访问数据库。

### `GET /v1/runs/{runId}/events`

SSE 事件流，输出 canonical 事件。连接后先回放 `seq > Last-Event-ID` 的事件，再推送实时事件；run 进入终态后发送终态事件并关闭流。

SSE 帧固定为：

```text
id: <seq>
event: <eventType>
data: <canonical envelope JSON>
```

示例：

```text
id: 1
event: run_started
data: {"eventType":"run_started","runId":"run-123","seq":1,"visibility":"student","status":"running","message":"已开始处理","payload":{"taskId":"task-456","actionType":"bootstrap.echo","capabilitySet":"learning_page_resource_artifact","allowedTools":["vector_retrieval_tool"]},"createdAt":"2026-10-19T13:00:00.000Z"}

event: heartbeat
data: {"type":"heartbeat","runId":"run-123","timestamp":"2026-10-19T13:00:15.000Z"}

id: 2
event: run_completed
data: {"eventType":"run_completed","runId":"run-123","seq":2,"visibility":"student","status":"completed","message":"处理完成","payload":{"output":"[faux] 解释一下快速排序的时间复杂度","stopReason":"stop"},"createdAt":"2026-10-19T13:00:16.000Z"}
```

- `heartbeat` 只在 run 处于活动状态时按 `HEARTBEAT_INTERVAL_MS` 发送；帧为 `event: heartbeat`，不带 `id`/`seq`，不写入事件历史。
- **`Last-Event-ID` 语义**：请求头取客户端已处理的最大 `seq`；服务端只回放 `seq > Last-Event-ID` 的事件，不重复发送。缺失或非法值按 `0` 处理（全量回放）。
- 重连时若 run 已终态：回放剩余事件后立即关闭；若仍在运行：先回放 backlog，再继续 tail，并在终态事件后关闭。
- 未知 `runId`、或该 run 已因 retention 被回收时返回 `404 run_not_found`。
- `run_failed` 的 `payload` 为 `{ code, message }`；`run_cancelled` 的 `payload` 为 `{ reason: "cancelled_by_request" }`。

### `POST /v1/runs/{runId}/cancel`

同时 abort pi `agent.abort()` 与 `RunContext.signal`（用于 in-flight 工具桥请求），返回 `202`：

```json
{ "accepted": true }
```

- 取消后等待 in-flight prompt / 工具请求收尾，再按顺序发送 `run_cancelled`，保证生命周期顺序。
- 已处于终态且仍在 retention 窗口内的 run 再取消仍返回 `202`，状态不变；已回收的 run 返回 `404 run_not_found`。
- 未知 `runId`、或该 run 已因 retention 被回收时返回 `404 run_not_found`。

### `GET /v1/runs`

排查用列表，返回内存中仍保留的 run（受 retention 约束）：

```json
{
  "runs": [
    {
      "runId": "run-123",
      "taskId": "task-456",
      "actionType": "bootstrap.echo",
      "status": "completed",
      "createdAt": "2026-10-19T13:00:00.000Z",
      "startedAt": "2026-10-19T13:00:00.001Z",
      "finishedAt": "2026-10-19T13:00:16.000Z",
      "lastEventSeq": 2
    }
  ]
}
```

`status` 取值：`running`、`cancelling`、`completed`、`failed`、`cancelled`。终态 run 会保留 `RUN_RETENTION_MS` 或最多 `RUN_RETENTION_MAX` 条用于 SSE 回放，回收后不再出现在列表中（见「运行限制与生命周期」）。

## Provider 补全端点（issue #13）

后端的非 agent LLM 调用（节点对话流式 token、资料研读摘要/问答、画像分析结构化 JSON、治理 critic/council/revision）通过这两个内部端点复用 runtime 的 provider、配置与取消语义。端点仅供 FastAPI 后端内部调用，不面向前端或公网，统一要求 `Authorization: Bearer ${AGENT_RUNTIME_TOKEN}`。

### 与 `/v1/runs` 的边界

- 这两个端点是无状态的一次性补全：不创建 `AgentRun`、不写 run registry、不产生 canonical 事件、不使用工具桥，也不接受工具声明。
- `/v1/runs` 继续负责多轮 agent loop、工具编排、取消与 canonical SSE 事件；需要这些能力时必须走 run 端点。
- 模型、base URL 与 API key 由服务端环境变量决定（`RUNTIME_PROVIDER` / `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`，见「环境变量」），请求方不能覆盖。
- 与 run 共用同一个 provider 实例，因此 `RUNTIME_PROVIDER=faux` 时同样不访问网络、不读取 key。
- 不持有 run 状态，也不提供 `GET` 查询或取消端点；请求结束即释放。

### `POST /v1/completions`（非流式）

请求体：

```json
{
  "messages": [
    { "role": "system", "content": "You are a careful tutor." },
    { "role": "user", "content": "解释快速排序的平均时间复杂度" }
  ],
  "temperature": 0.3,
  "maxTokens": 2048,
  "responseFormat": "text"
}
```

- `messages`：非空数组；每项 `role` ∈ `system` / `user` / `assistant`，`content` 为非空字符串；按原顺序传给 provider。
- `temperature`：可选，数值 0–2。
- `maxTokens`：可选，正整数。
- `responseFormat`：可选，`"text"`（默认）或 `"json"`。`json` 仅在 system prompt 末尾追加“只输出一个 JSON object”的指令，原样返回模型文本；runtime **不做 JSON 解析或 schema 校验**，由后端负责。
- 请求体上限沿用 1 MiB；超过返回 `413 payload_too_large`。

成功响应 `200`：

```json
{
  "text": "平均时间复杂度为 O(n log n)。",
  "finishReason": "stop",
  "usage": { "inputTokens": 42, "outputTokens": 18 }
}
```

- `finishReason` 透传 provider 的停止原因（如 `stop` / `length`）；无工具调用时不会出现 `toolUse`。
- `usage` 按 provider 上报情况提供，字段可缺省。

错误：

| 状态码 | `error.code` | 说明 |
| --- | --- | --- |
| `400` | `invalid_completion_request` | messages / temperature / maxTokens / responseFormat 校验失败 |
| `401` | `unauthorized` | 缺失或错误 Bearer token |
| `413` | `payload_too_large` | 请求体超过 1 MiB |
| `502` | `provider_error` | provider 调用失败；`message` 固定为 `provider request failed`，不包含 key、prompt 或 provider 原始响应 |

### `POST /v1/completions/stream`（流式 SSE）

请求体与非流式相同，但 `responseFormat` 只接受 `"text"`；传 `"json"` 返回 `400 invalid_completion_request`。成功时响应 `Content-Type: text/event-stream; charset=utf-8`，帧格式：

```text
event: delta
data: {"text":"平均"}

event: delta
data: {"text":"时间复杂度"}

event: done
data: {"finishReason":"stop","usage":{"inputTokens":42,"outputTokens":18}}
```

- `delta` 可产生零到多个，按 provider 增量顺序拼接即为完整文本。
- 成功流以 `done` 结束；`done` 与 `error` 合计只出现一次，且不会在任一方之后再发送帧。
- provider 失败时以 `error` 结束（HTTP 状态已为 `200`）：

```text
event: error
data: {"code":"provider_error","message":"provider request failed"}
```

- 客户端断开（连接关闭 / `req.on("close")` 对应的 socket 关闭）会 abort provider 请求（`AbortSignal`），服务端不再推送 `delta` 或终态帧；断连不会产生 unhandled rejection。
- 该端点同样不创建 run、不写 run registry、不产生 canonical 事件；排查事件回放仍使用 `/v1/runs/{runId}/events`。

### 调用示例

```bash
curl -N http://127.0.0.1:8080/v1/completions/stream \
  -H "Authorization: Bearer $AGENT_RUNTIME_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"用一句话解释栈"}],"temperature":0.2}'
```

## 后端工具桥（issue #3）

run spec 提供 `toolBridge` 后，runtime 通过后端内部 API 执行领域工具。工具实现、能力校验、领域写入与审计全部留在后端；runtime 只声明 schema、桥接 HTTP，不复制领域逻辑。

### 请求契约

```text
POST {toolBridge.baseUrl}/internal/agent-tools/{encodeURIComponent(toolName)}

X-Agent-Run-Id: <runId>
X-Agent-Run-Token: <runToken>
Content-Type: application/json

{ "runId": "<runId>", "args": { ... } }
```

成功（2xx）：

```json
{ "ok": true, "result": { } }
```

工具业务失败（2xx，不是 HTTP 传输错误）：

```json
{ "ok": false, "error": { "code": "...", "message": "..." } }
```

鉴权失败返回 `401`，工具超出该 run 的能力范围返回 `403`，未知工具返回 `404`。后端每次执行都会从 `AgentRun.capability_set` 复核工具白名单，不信任请求里的 `allowedTools`。

### 工具 schema

`src/tools/definitions.ts` 声明以下 6 个工具，参数与后端 `app/agent_runtime/tool_pool.py` 的 `ToolDef.input_schema` 对齐（ID 为 UUID 字符串）：

| 工具名 | 必填参数 | 可选参数 | 说明 |
| --- | --- | --- | --- |
| `vector_retrieval_tool` | `learning_path_node_id` | `query_text`、`top_k`、`allow_one_hop` | 检索锚定在当前节点的可信学习来源引用 |
| `read_learning_session` | `learning_session_id` | — | 读取学习会话 |
| `read_student_profile` | `profile_id` | — | 读取学生画像 |
| `read_learning_path_node` | `node_id` | — | 读取学习路径节点 |
| `read_resource_studio_context` | `learning_session_id`、`learning_path_node_id` | — | 读取资源工作室上下文 |
| `create_resource_studio_version` | `learning_session_id`、`learning_path_node_id`、`title`、`content` | `citations`、`generation_input` | 创建 concept explanation 资源工作室版本 |

`content` 与 `generation_input` 使用宽松对象 schema（`additionalProperties: true`），内部结构由后端拥有；`citations` 是对象数组，可选。后端 handler 还接受 `parent_version_id` / `revision_number` 等修订内部字段，但它们不在后端 `ToolDef.input_schema` 中，因此不暴露给模型。

### 客户端行为

`createToolBridgeClient({ baseUrl, runId, runToken, fetchImpl?, timeoutMs? })`：

- 每次调用发送 `X-Agent-Run-Id` / `X-Agent-Run-Token` 与 `{ runId, args }`，并对 `toolName` 做 URL 编码。
- 默认超时 30s，可通过 `timeoutMs` 覆盖；超时信号与调用方 `AbortSignal` 通过 `AbortSignal.any` 组合，二者都会中止 fetch。
- 调用方 abort 时以 `DOMException`（`name: "AbortError"`）reject，而不是 `ToolBridgeError`，这样 pi 能把工具调用标记为 aborted；不会继续等待后端响应。
- 客户端不自动重试；可重试性通过 `ToolBridgeError.retryable` 暴露给调用方。
- 成功时返回后端 `result`；失败时抛 `ToolBridgeError`（`code` / `status` / `retryable` / `toolName`）。
- 不在日志或错误信息中输出 run token 或完整工具入参；`ToolBridgeError.message` 可能包含后端返回的业务错误文案，因此后端不得在 `error.message` 中回显入参或凭据。

`src/tools/agent-tools.ts` 把 `allowedTools` 中的已知工具名映射为 pi `AgentTool[]`：

- `execute(toolCallId, params, signal)` 调用 `callTool`，成功返回 `{ content: [{ type: "text", text: JSON.stringify(result) }], details: { toolName } }`。
- 失败直接 throw，由 pi 记录为 tool error（`isError: true`）。
- 未知工具名抛 `UnknownToolError`（fail fast，避免静默丢掉后端已授予的能力）；重复工具名只注册一次；空列表返回 `[]`，bootstrap 不受影响。

### 错误码语义

| 场景 | `ToolBridgeError.code` | `status` | `retryable` |
| --- | --- | --- | --- |
| 2xx `{ ok: false, error }` | 后端 `error.code`（缺失时 `tool_execution_failed`） | 2xx | `false` |
| 401 鉴权失败 | `unauthorized` | `401` | `false` |
| 403 越权工具 | `forbidden` | `403` | `false` |
| 404 未知工具 | `tool_not_found` | `404` | `false` |
| 5xx | `backend_error` | 5xx | `true` |
| 408 / 429 | `http_error` | 对应状态码 | `true` |
| 其他非 2xx | `http_error` | 对应状态码 | `false` |
| 超时 | `timeout` | — | `true` |
| 网络错误 | `network_error` | — | `true` |
| 2xx 但 JSON 或 envelope 非法 | `invalid_response` | 2xx | `false` |
| 参数不是对象或不可 JSON 序列化 | `invalid_arguments` | — | `false` |
| 调用方 abort | 不做包装，抛 `DOMException` `AbortError` | — | — |

工具业务失败不会伪装成鉴权或传输错误；`ToolBridgeError.code` 为后端错误码时，调用方应优先按后端语义处理。

### 安全边界

- `runToken` 是按 run 签发的短期运行作用域凭据，只放在 `X-Agent-Run-Token` 请求头中；不写入 URL、事件、日志或 run 摘要，也不做持久化。
- runtime 只用该凭据调用对应 `runId` 的工具端点；后端仍以 `AgentRun.capability_set` 做最终授权，`toolBridge` 本身不扩大权限。
- `baseUrl` 来自后端签发的 run spec，应指向 Compose 内部网络地址；本服务不对外暴露后端工具 API。
- 工具桥测试使用 `node:http` 本地 mock server，不访问真实后端或外部网络。

## 后端事件上报（issue #15）

带 `toolBridge` 的 run 在事件写入进程内 canonical registry 后，会按 `seq` 串行上报给后端 ingest。工具调用与事件上报复用同一 run 作用域连接：

```text
POST {toolBridge.baseUrl}/internal/agent-runs/{encodeURIComponent(runId)}/events

X-Agent-Run-Id: <runId>
X-Agent-Run-Token: <runToken>
Content-Type: application/json

{ "events": [ <canonical event> ] }
```

- 每个请求只携带一个 canonical 事件；同一 run 的事件串行投递，后端看到的顺序与 `seq` 一致。后端按 `(runId, runtimeSeq)` 幂等，重试不会产生重复事件。
- 2xx 视为成功；非 2xx、网络错误和超时按 `retryDelaysMs` 重试（默认 `[100, 300, 1000]`，即最多 4 次尝试）。最终失败只记 `warn`，日志字段仅含 `runId`、`eventType`、`seq`、尝试次数与错误摘要，**不包含 token 或事件 payload**，也不会抛出。
- run 进入终态后，`RunManager` 在 `execute()` 返回前等待 `flush()`，最多 5s（`eventReporterFlushTimeoutMs`）；超时只记日志，未完成的投递继续 best-effort。`flush()` 只等待调用前入队的事件，之后仍可继续 `report()`。
- 没有 `toolBridge` 的 run（bootstrap）不上报，行为不变。`eventReporterFactory` 是测试/嵌入钩子，可注入 fetch 或关闭上报。
- 事件上报是 **best-effort**：后端的 `agent_run_events` 仍是持久化事实源，runtime 的进程内 registry 只用于本地 SSE 回放；进程重启后仍由后端 watchdog 收敛孤儿 run。
- 测试使用 `node:http` 本地 mock ingest，不访问真实后端或外部网络。

## 本地运行

要求 Node.js ≥ 22.19、pnpm 10.30.3：

```bash
pnpm install --frozen-lockfile

# 默认 faux provider：不读 LLM key，不访问网络
AGENT_RUNTIME_TOKEN=dev-token pnpm dev

# 接真实 OpenAI 兼容端点
RUNTIME_PROVIDER=openai-compatible \
LLM_BASE_URL=http://127.0.0.1:1234/v1 \
LLM_API_KEY=dev-key \
LLM_MODEL=local-model \
AGENT_RUNTIME_TOKEN=dev-token pnpm dev

# 另一个终端
curl http://127.0.0.1:8080/healthz
```

生产构建与启动：

```bash
pnpm build
AGENT_RUNTIME_TOKEN=dev-token node dist/index.js
```

使用 faux provider 时，`generate_concept_explanation` 需要预置脚本化响应才能产出合法 JSON；本地演示与测试均通过 `fauxProvider().setResponses(...)` 注入（见 `test/concept-explanation.test.ts`），不会调用真实模型。

### 验证

```bash
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

测试使用 `fauxProvider()`，不访问真实网络或 LLM。golden tests 覆盖正常、工具调用、取消、失败四条路径，以及 SSE `Last-Event-ID` 续传、heartbeat 和终态关闭；工具桥测试用 `node:http` 本地 mock server 覆盖 header/body 转发、错误映射、超时与调用方 abort 传播。后端事件上报测试覆盖：带 `toolBridge` 的 run 按 seq 投递 `run_started`/`run_completed`、ingest header/body、前两次 500 后重试成功、持续 5xx 时 run 仍正常终态且可 flush、无 `toolBridge` 零请求、`run_failed` 终态投递，以及 flush 后可继续 report。`generate_concept_explanation` 测试覆盖：正常 artifact 流程与两次工具桥请求、`sourceMessageText` 注入检索 query 与 LLM 上下文（含空值校验）、检索失败 `semantic`、非法 JSON/内容 `validation_failed`、工具调用中取消 `run_cancelled`；provider 测试覆盖 faux 默认值与 `openai-compatible` 环境变量校验，均不访问网络。生命周期测试覆盖：并发上限 429 / 释放后恢复、TTL 与数量上限回收（GET 不再列出、SSE 404）、注入时钟与 timer、SIGTERM 优雅停机（`run_cancelled` reason `shutdown`、grace 超时强制退出）以及事件 payload 超限失败。provider 补全端点测试覆盖：非流式 text/json、temperature/maxTokens 透传、finishReason/usage、401/400/502、流式多段 delta 顺序与唯一 done、`responseFormat` json 拒绝、provider 错误事件、客户端 abort 后 provider signal 中止且不再产生终态事件；当前共 174 个测试。

### Docker

```bash
docker build -t agent-learning-agent-runtime .
docker run --rm -p 8080:8080 \
  -e AGENT_RUNTIME_TOKEN=dev-token \
  agent-learning-agent-runtime
```

镜像为 `node:22-bookworm-slim` 多阶段构建，运行时以非 root 的 `node` 用户启动，内置基于 `/healthz` 的 `HEALTHCHECK`。

## 已知限制

- **run registry 有界但仍无持久化**：终态记录按 TTL / 数量上限回收，回收后无法再通过 SSE 回放；进程重启后由后端 watchdog 收敛孤儿 run，本服务不提供跨重启恢复。`toolBridge.runToken` 同样只在进程内存在。
- **action 覆盖有限**：当前只实现 `bootstrap.echo` 与 `generate_concept_explanation`；节点对话、资料研读、画像分析与治理 action 由后续 issue 迁移。
- **CI 不调用真实 provider**：`openai-compatible` 只做工厂与配置单测；真实 endpoint 的联调由后端集成测试与部署验证覆盖。
- **单副本假设**：run registry 与 SSE 订阅都是进程内状态，当前部署不应水平扩展多个无共享存储的副本。
- 多副本共享 registry、跨重启持久化与事件日志外置不在 #6 范围内，由后续独立 issue 处理；当前不引入新依赖。

## 依赖与版本

所有依赖精确锁定（`.npmrc` 设置 `save-exact=true`），并提交 `pnpm-lock.yaml`：

- `@earendil-works/pi-agent-core@1.3.0`
- `@earendil-works/pi-ai@1.3.0`
- `typebox@1.3.27`（pi 传递依赖，显式声明）
- Node 首方模块 + 开发期 `typescript` / `vitest` / `eslint` 工具链

## 安全

- `AGENT_RUNTIME_TOKEN` 是服务级入站凭据，只从环境变量读取，不写入代码、日志或镜像。
- `toolBridge.runToken` 是每个 run 独立的短期出站凭据，只保存在进程内 run spec 与请求头中，不进入事件、日志、run 摘要或前端响应；工具桥错误信息不包含 token 或完整工具入参。事件上报的失败日志同样只记录 `runId` / `eventType` / `seq` / 尝试次数 / 错误摘要，不包含 token 或事件 payload。
- healthz 不鉴权；所有 `/v1/*` 路由统一 Bearer 校验（timing-safe 比较）。
- 日志不打印 token、Authorization 头或请求体。
- 事件 payload 不记录 provider key、完整 prompt 或工具输入；内部服务不暴露公网。

## 后续

- 后端派发：`HeZ2z/agent-learning-backend#12`（pi runtime dispatch client / feature flag）。
- 迁移 parity：`HeZ2z/agent-learning-backend#13`（concept explanation workflow 迁移到 pi，并跑 golden parity）。
- 后端非 agent 调用迁移：`HeZ2z/agent-learning-backend#14` / `#15` / `#16` 将使用上述 provider 补全端点替代直接 `OpenAI(...)` 调用（节点对话、资料研读、画像分析/治理）。
- 其余后续：真实 provider 联调、其它 action 迁移、多副本共享 registry / 持久化事件日志（另行 issue）与可观测性按实际 issue 推进。
