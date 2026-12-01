# Backend

`uv + FastAPI` 后端工程，承载 408 数据结构备考个性化学习系统的完整 API。

## 核心能力

### 轻量身份与恢复

| 端点                                        | 说明                                                          |
| ------------------------------------------- | ------------------------------------------------------------- |
| `POST /api/v1/identity`                     | 创建或恢复身份（name + 可选 PIN），自动判断 create-vs-restore |
| `GET /api/v1/users/{userId}/resume-context` | 已记住用户的只读续传入口                                      |
| `GET /api/v1/users/{userId}`                | 用户档案投影                                                  |
| `POST /api/v1/users/{userId}/pin`           | 设置 PIN                                                      |
| `PUT /api/v1/users/{userId}/pin`            | 修改 PIN                                                      |
| `DELETE /api/v1/users/{userId}/pin`         | 清除 PIN                                                      |

身份 seam 是会话创建的前置条件。详见 [ADR-0020](../docs/adr/0020-lightweight-identity-entry.md)。

### 学习会话与路径推进

| 端点                                                              | 说明                                                |
| ----------------------------------------------------------------- | --------------------------------------------------- |
| `POST /api/v1/learning-sessions`                                  | 创建 IDLE 学习会话（路径页建档前置态触发）          |
| `GET /api/v1/learning-sessions/{sessionId}`                       | 会话主投影（state / nextAction / pathNodes / pack） |
| `POST .../profiling-submissions`                                  | 建档问卷提交，触发画像分析                          |
| `GET .../diagnosis-questions`                                     | 获取诊断题目                                        |
| `POST .../diagnosis-submissions`                                  | 提交诊断结果                                        |
| `POST .../path-nodes/{nodeId}/open`                               | 打开路径节点                                        |
| `POST .../path-nodes/{nodeId}/practice-submissions`               | 提交节点练习                                        |
| `GET .../path-nodes/{nodeId}/practice-submissions`                | 列举节点练习提交                                    |
| `GET .../path-nodes/{nodeId}/practice-submissions/{submissionId}` | 获取练习提交详情                                    |
| `POST .../node-feedback`                                          | 节点反馈提交                                        |
| `POST .../resources/{resourceItemId}/complete`                    | 标记资源完成                                        |

### Agent 运行时事件流（SSE）

| 端点                                   | 说明                                                                 |
| -------------------------------------- | -------------------------------------------------------------------- |
| `GET /api/v1/agent-runs/{runId}/events` | 先回放 `agent_run_events`，再每 2s tail 新事件，直到 run 终态或 120s |
| `POST /api/v1/agent-runs/{runId}/cancel` | 取消 run，并写入 `turn_stopped` 事件                                  |

事件持久化在只追加的 `agent_run_events` 表，`(agent_run_id, seq)` 唯一，`seq` 单调递增。SSE 帧带 `id: {seq}`，客户端断线重连时可用 `Last-Event-ID` 或 `after_seq` 从指定位置续传；无新事件时发送 `: keep-alive` 心跳。

终态判定复用 `AgentRun` 状态机的 `is_terminal()`：`completed` / `partial_failed` / `failed` / `cancelled` / `expired` 均为终态，流在回放完最后一条事件后立即关闭。

前端事件名保持不变：`turn_started`、`agent_step_started`、`artifact_created`、`turn_completed`、`turn_failed`、`turn_stopped`；`data` 仍为 `agentRunId` / `agentId` / `eventType` / `visibility` / `status` / `message`。部分事件在 `payload` 中保存内部上下文（如 `artifact_created.payload.resourceStudioVersionId`），不会改变前端字段契约。

### Internal Agent API（仅 sidecar）

供 pi Agent 运行时 sidecar 跨进程调用领域工具、上报 canonical 事件，**不面向前端**，全部路由 `include_in_schema=False`，不出现在公开 OpenAPI 文档中，也不改变 `/api/v1` 契约。

鉴权使用运行作用域凭据：请求头 `X-Agent-Run-Id`（UUID）与 `X-Agent-Run-Token`。token 为 `HMAC-SHA256(AGENT_RUN_TOKEN_SECRET, str(runId))` 的十六进制摘要，由后端在派发时签发、sidecar 仅用于该 run；比较使用 `hmac.compare_digest`。部署必须配置 `AGENT_RUN_TOKEN_SECRET`，未配置时内部端点返回 503。

| 端点 | 说明 |
| --- | --- |
| `POST /internal/agent-tools/{toolName}` | 请求体 `{ "runId": "...", "args": { ... } }`；鉴权后按 `AgentRun.capability_set` 强制 `allowed_tools` 与写作用域，再经唯一入口 `tool_pool.execute` 派发 |
| `POST /internal/agent-runs/{runId}/events` | 请求体 `{ "events": [ ... ] }`，事件字段 `eventType` / `seq` / `visibility` / `status` / `message` / `payload` / `createdAt`；canonical 名映射为前端投影名，按 `(runId, seq)` 幂等，返回 `{ "accepted": n, "skipped": m }` |

工具调用的传输语义：成功 `{ "ok": true, "result": ... }`；工具业务失败仍为 HTTP 200，返回 `{ "ok": false, "error": { "code": "...", "message": "..." } }`，不伪装成传输错误。

| 状态码 | 含义 |
| --- | --- |
| 400 | 请求体/工具参数不合法、body 与 header 的 runId 不一致、未知 canonical 事件类型 |
| 401 | 缺少/错误 run token 或 `X-Agent-Run-Id` |
| 403 | 工具不在 `allowed_tools`，或写工具命中 `denied_writes` |
| 404 | AgentRun 不存在，或工具未注册 |
| 503 | 部署未配置 `AGENT_RUN_TOKEN_SECRET` |

事件映射：`run_started→turn_started`、`agent_step_started→agent_step_started`、`agent_step_completed→agent_step_completed`（`visibility=internal`）、`artifact_created→artifact_created`、`run_completed→turn_completed`、`run_failed→turn_failed`、`run_cancelled→turn_stopped`。`runtimeSeq` 写入 `payload.runtimeSeq` 用于幂等去重；重复上报不会产生重复事件。

### Agent Runtime 后端选择（python/pi）

`app/agent_runtime/dispatch.py` 是唯一的派发入口，按 `action_type` 选择执行器；默认后端为 `pi`，`python` 仅作为 bake 窗口内的显式回滚路径保留：

- `python`（bake 窗口回滚）：调用现有 Celery worker，行为与引入 pi 前保持一致；首次使用会记录一次性的 deprecation 日志。
- `pi`（默认）：组装 run spec（`runId` / `taskId` / `actionType` / `capabilitySet` / `allowedTools` / `input` / `context` / `toolBridge`）并 `POST {AGENT_RUNTIME_BASE_URL}/v1/runs`，携带服务级 `Authorization: Bearer` 与本次 run 的 HMAC run token。若 `input.sourceMessageId` 能解析到 `NodeConversationMessage`，把该消息的完整正文写入 `input.sourceMessageText`（不截断、不写日志；消息不存在时省略），使 runtime 与 Python worker 使用一致的检索/LLM 上下文。runtime 返回 202 后，把 `{"agentRuntime":"pi","runtimeAcceptedAt":...}` 合并进 `AsyncTask.payload`。

| 配置 | 默认值 | 说明 |
| --- | --- | --- |
| `AGENT_RUNTIME_BACKEND` | `pi` | 全局后端：`pi` 或回滚值 `python` |
| `AGENT_RUNTIME_ACTION_BACKENDS` | `{}` | 按 `action_type` 覆盖的 JSON 对象，例如 `{"generate_concept_explanation":"pi"}` |
| `AGENT_RUNTIME_BASE_URL` | `http://localhost:8080` | runtime sidecar 地址 |
| `AGENT_RUNTIME_TOKEN` | 空 | 后端调用 runtime 的服务级 Bearer token |
| `AGENT_RUNTIME_TIMEOUT_SECONDS` | `10.0` | 派发/取消请求超时 |
| `AGENT_RUNTIME_DISPATCH_FALLBACK` | `true` | 仅当确认 runtime 未接受 run 时是否回退 Python worker；无法确认接受时始终失败收敛 |
| `AGENT_RUNTIME_TOOL_BRIDGE_BASE_URL` | `http://localhost:8000` | sidecar 回调后端的内部地址（Compose 内通常为 `http://backend:8000`） |
| `AGENT_RUNTIME_WATCHDOG_TIMEOUT_SECONDS` | `300` | pi run 超时收敛阈值 |

**默认值与灰度/回滚（bake 窗口）**：默认 `AGENT_RUNTIME_BACKEND=pi`，所以本地默认需要按 [runbook](#本地-pi-路径-runbook) 启动 compose 的 `agent-runtime`（默认 faux provider）。bake 窗口内仍可逐 action 灰度：用 `AGENT_RUNTIME_ACTION_BACKENDS` 覆盖单个 action 的执行器。回滚只需显式设置 `AGENT_RUNTIME_BACKEND=python`（或移除对应的 action 覆盖）并重启后端，runtime 可继续运行，不需要数据迁移；首次走回 python 的派发会记录一次 `legacy python agent worker path is deprecated; scheduled for removal after the pi bake window`。bake 窗口结束后的旧代码删除由 issue #31 承接。

**失败与回退语义**：遵循 ADR-0032，只有确认 runtime 未接受 run 才允许回退；无法确认是否接受的场景一律失败收敛。

| 派发结果 | 判定依据 | `AGENT_RUNTIME_DISPATCH_FALLBACK=true` | `false` |
| --- | --- | --- | --- |
| `not_accepted` | `httpx.ConnectError` / `httpx.ConnectTimeout`、明确的非 202（如 4xx 拒绝）、本地配置错误（如 `RunTokenNotConfiguredError`） | 回退 Python worker | 标记 failed |
| `unknown` | `httpx.ReadTimeout` / `httpx.WriteTimeout` / `httpx.RemoteProtocolError`、请求可能已发出后的其他 `httpx.RequestError`、5xx | 标记 failed，不回退 | 标记 failed，不回退 |

标记 failed 时通过 `mark_dispatch_result` 写入 `failure_type=transient` 并产生 `turn_failed` 事件。一旦 runtime 返回 202，后端不再自动回退，避免重复工具调用与双写。

**取消与看门狗**：`POST /api/v1/agent-runs/{runId}/cancel` 在确认该 run 由 pi 执行后，best-effort 转发到 `POST /v1/runs/{runId}/cancel`；转发失败只记日志，不影响后端取消结果。`app/agent_runtime/watchdog.py` 的 `reconcile_stale_runs` 把超时未收敛的 pi run 经 orchestration 标记为 `failed`（`failure_type=timeout`）并写 `turn_failed`。

**pi 终态收敛（`generate_concept_explanation` 已迁移）**：runtime 通过 `POST /internal/agent-runs/{runId}/events` 上报 `run_completed` / `run_failed` / `run_cancelled` 后，事件批次先在自己的事务中落库；随后 `app/agent_runtime/pi_completion.py` 在同一请求内收敛后端状态（异常只记日志，不丢事件、不返回 500）：

- `run_completed`：从 `artifact_created.payload` 取 `resourceStudioVersionId` / `resourceType` / `title`，缺失时回退 `ResourceStudioVersion.agent_run_id` 血缘查询；`transition_task_to_completed` 写入结果，run → `waiting_for_governance`，写 `major_agent_result` AgentTrace，再经共享 helper `app/agent_runtime/governance_start.py` 用与 Python worker 相同的 immutable snapshot 启动 `GovernanceCoordinator.start_review`。
- `run_failed`：`payload.code` 映射 `semantic` / `validation_failed` / `transient`（未知码降级 `transient`），失败摘要取 `payload.message`；`turn_failed` 已由 ingest 写入，不重复写终态事件。
- `run_cancelled`：仅当 run/task 仍非终态时收敛为 `cancelled`；用户已取消后迟到的 runtime 终态事件会被 ingest 丢弃，保证一个 run 只有一个终态事件。
- 幂等：重复、乱序上报以 run/task 终态、`turn_started`/终态事件唯一性和 `GovernanceReview` 存在性为守卫；`turn_stopped` 写入也做存在性检查。

**pi 前置条件与回滚**：默认后端是 `pi`，新环境启动前需配置 `AGENT_RUNTIME_BASE_URL`、`AGENT_RUNTIME_TOKEN`、`AGENT_RUN_TOKEN_SECRET`，并确保 pi sidecar 可达。`docker/docker-compose.yml` 已编排 `agent-runtime` 服务；本地启动、健康检查、灰度、回滚与排障见[本地 pi 路径 runbook](#本地-pi-路径-runbook)。bake 窗口内如需重新逐 action 灰度，可先把全局改回 `python`，再按 action 覆盖：

```bash
AGENT_RUNTIME_BACKEND=python
AGENT_RUNTIME_ACTION_BACKENDS='{"generate_concept_explanation":"pi"}'
```

全量使用 pi 是默认配置（`AGENT_RUNTIME_BACKEND=pi`）。回滚删除 action 覆盖并显式设置 `AGENT_RUNTIME_BACKEND=python`，重启后端即可，无需数据迁移。双路径 parity 用例见 `tests/fixtures/concept_explanation_golden.py` 与 `tests/test_pi_concept_explanation_parity.py`。

### code_lab / Practice

| 端点                                              | 说明               |
| ------------------------------------------------- | ------------------ |
| `POST .../code-lab-submissions`                   | 提交 code_lab 判题 |
| `GET /api/v1/code-lab-submissions/{submissionId}` | 获取判题结果       |
| `GET /api/v1/tasks/{taskId}`                      | 轮询异步判题任务   |

判题链路：代码规范化 → 静态安全校验 → Docker 沙箱执行（Piston）→ 错误模式/风格标签映射。

### 资料研读与回流信号

| 端点                                                            | 说明                 |
| --------------------------------------------------------------- | -------------------- |
| `POST /api/v1/students/{studentId}/materials`                   | 上传材料             |
| `GET /api/v1/students/{studentId}/materials`                    | 材料列表             |
| `GET /api/v1/students/{studentId}/materials/{materialId}`       | 材料元数据           |
| `DELETE /api/v1/students/{studentId}/materials/{materialId}`    | 删除材料             |
| `GET .../material-session`                                      | 资料研读会话视图     |
| `POST .../material-session/activate`                            | 激活材料             |
| `POST .../material-session/close`                               | 关闭研读             |
| `POST .../material-session/questions`                           | 提问（始终尝试回答） |
| `POST .../material-session/summary`                             | 生成摘要             |
| `POST .../material-session/local-resources`                     | 局部资源生成         |
| `GET .../material-session/backflow-signals`                     | 回流信号列表         |
| `POST .../material-session/backflow-signals/{signalId}/confirm` | 确认回流信号         |

### LLM 接入点

- **画像分析 Agent**：`LLMProfileAnalysisService`，LLM 优先 + 规则降级（`LLM_BACKEND=pi` 时经 `PiCompletionClient`）
- **资源生成 Agent**：`LLMResourceGenerationService`，包级结构化输出 + 整包 static 回退
- **资料研读 Agent**：`MaterialStudyAgentService`，始终尝试回答 + 规则兜底（`LLM_BACKEND=pi` 时经 `PiCompletionClient`）
- **治理 Agent**：Critic 双视角审阅、Council 裁决、Owner revision 的单次 LLM 调用；`LLM_BACKEND=pi` 时经 `app/agent_runtime/llm_call.py` 走 `PiCompletionClient`，聚合/状态机/重试/幂等仍由 Python `GovernanceCoordinator` 持有
- **对话学习 Agent**：`ConversationPanel` 后端，围绕当前学习节点的对话交互
- **LLM 客户端工厂**：`app/services/llm_client_factory.py` 的 `build_llm_client()` 统一按 `LLM_BACKEND` 构造客户端

### 健康检查

- `GET /api/v1/health`
- `GET /api/v1/health/db`
- `GET /api/v1/health/judge` — 只读检查 Piston 连通性

## 本地启动

```bash
# 1. 启动 PostgreSQL、Redis 和 pi runtime（默认后端；compose 默认 faux provider）
docker compose -f docker/docker-compose.yml up -d postgres redis agent-runtime

# 2. 创建 .env
cp .env.example .env

# 3. 运行迁移
uv run alembic upgrade head

# 4. 启动 API
uv run uvicorn app.main:app --reload

# 5. 仅在显式回滚到 python 派发时需要：另开终端启动 Celery worker
# Windows 本地开发使用 solo pool，并关闭 Celery 节点发现，避免 worker 卡在 mingle
uv run celery -A app.agent_runtime.celery_app:celery_app worker --loglevel=info --pool=solo --without-mingle --without-gossip --without-heartbeat
```

## LLM 配置

资料研读和画像分析默认使用 LLM。默认 `LLM_BACKEND=pi`，provider 凭据由 runtime 持有；只有显式回滚到 openai 直连时才需要在 backend `.env` 配置：

```
LLM_API_KEY=sk-your-key
LLM_MODEL=gpt-4o-mini           # 可选
LLM_BASE_URL=https://...         # 可选，兼容第三方 provider
```

openai 回滚路径下，不配 `LLM_API_KEY` 时画像分析自动降级为 rule-based（`profilingProvider=llm_fallback_rule_based`），资料研读走规则兜底，资源生成整包回退 static；pi 默认路径不要求 backend 配置 `LLM_API_KEY`。

### LLM 后端（openai / pi）

`LLM_BACKEND` 统一控制节点对话、资料研读、画像分析和治理 Agent 的 LLM 调用：

- `openai`（bake 窗口回滚）：后端经 `OpenAILLMClient` / `app/agent_runtime/llm_call.py` 的 OpenAI 分支直连 OpenAI 兼容 API，行为与迁移前一致；显式设置时首次调用会记录一次 deprecation 日志。
- `pi`（默认）：节点对话的流式回答与建议追问改走 runtime 的 `POST /v1/completions/stream` 与 `POST /v1/completions`；资料研读的摘要 / 问答 / 局部资源 / 建议追问、画像分析的结构化输出，以及治理 Agent 的 Critic / Council / Owner revision 结构化 JSON 调用改走 runtime 的 `POST /v1/completions`（`complete_text` / `complete_json`）。后端仍持有 `NodeConversationTurn` / 消息事实、`Material` / `MaterialQuestionAnswer` / `AgentTrace`、`StudentProfile` 等学习事实，回流信号与材料元数据仍由 Python 写入。

治理策略不随 `LLM_BACKEND` 迁移：快照哈希、硬约束、置信度阈值、2 次修订上限、幂等键、`GovernanceCoordinator` 的聚合与状态机全部留在 Python；runtime 只执行单次 LLM 调用，返回的结构化字段在 Python 侧再校验一次。失败语义不变：runtime 4xx/配置错误按不可用或失败收敛，5xx / 429 / 网络错误 / 非法 JSON 进入原有技术重试，任何 runtime 失败都不会自动通过审阅。

客户端构造统一收敛到 `app/services/llm_client_factory.py` 的 `build_llm_client()`：`pi` 返回 `PiCompletionClient`，`openai` 在有 key 时返回 `OpenAILLMClient`、无 key 时返回 `None`。因此 pi 模式不要求后端配置 `LLM_API_KEY`，provider key 由 runtime 持有。

**默认值与 deprecation**：`LLM_BACKEND` 默认 `pi`；`openai` 只在 bake 窗口内显式回滚时使用。回滚后，节点对话/资料研读/画像/治理的首次客户端构造会按进程记录一次 `LLM_BACKEND=openai is deprecated; default is pi...`，不会按请求刷屏。bake 窗口结束后删除 `openai` 直连代码由 issue #31 承接。

```
LLM_BACKEND=pi
AGENT_RUNTIME_BASE_URL=http://127.0.0.1:8080
AGENT_RUNTIME_TOKEN=<service-token>
```

pi 模式前置条件：sidecar 已启动（Node ≥ 22.19）且 `GET /healthz` 可用，`AGENT_RUNTIME_TOKEN` 与 sidecar 配置一致；runtime 已配置 `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`。缺失 runtime 地址/token 时：

- 节点对话请求失败并收敛为 `turn.failed`；停止对话时后端关闭 runtime SSE 连接，runtime 会 abort 上游 provider。
- 资料研读按原有规则兜底：摘要回退首 200 字（`rule_fallback`），问答回退段落摘录（`rule_fallback`），局部资源回退 `source_excerpt_card`，建议追问返回空列表。
- 画像分析在非严格模式下回退 `llm_fallback_rule_based`，在 `PROFILE_ANALYSIS_PROVIDER=llm_strict` 下仍返回 503；`analysis_provider` 字段语义不变。

**回滚**：bake 窗口内把 `LLM_BACKEND` 显式设为 `openai`（不能删除变量，删除后默认是 `pi`）并重启后端即可，runtime 可继续运行，消息/问答/画像/治理表结构不变、无需数据迁移。`LLM_BACKEND` 与 `AGENT_RUNTIME_BACKEND` 可以独立回滚；治理 Agent 的 LLM 调用可在不改动 `GovernanceCoordinator` 的前提下单独切回 openai。

**embedding 不在 pi 迁移范围内**：pi-ai 不提供 embeddings，认证资料向量化仍由后端直连 OpenAI 兼容 API，使用独立的 `EMBEDDING_API_KEY` / `EMBEDDING_MODEL` / `EMBEDDING_BASE_URL`，行为不变。

## 本地 pi 路径 runbook

`docker/docker-compose.yml` 的 `agent-runtime` 服务从仓库根目录下的 `agent-runtime/` 目录构建（`build.context: ../../agent-runtime`），只映射 `127.0.0.1:8080`，**不要将该端口暴露到公网**。默认 `RUNTIME_PROVIDER=faux`：离线、不读 LLM key、不访问网络，适合验证启动、健康检查与派发链路；faux 没有预置 `generate_concept_explanation` 的脚本化响应，要产出真实讲解卡需把 `RUNTIME_PROVIDER` 切到 `openai-compatible`，并提供 `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`。

### 启动

```bash
cd backend
# compose 从 shell 环境或 docker/.env 插值；默认值仅用于本地开发。
export AGENT_RUNTIME_TOKEN=dev-agent-runtime-token
docker compose -f docker/docker-compose.yml up -d postgres redis agent-runtime

# runtime 健康检查
curl -fsS http://127.0.0.1:8080/healthz
# {"status":"ok","version":"..."}
```

默认配置需要 `agent-runtime`。`docker compose -f docker/docker-compose.yml up -d postgres redis` 在单独 clone 的 backend 中仍可用于显式回滚到 `AGENT_RUNTIME_BACKEND=python` 的部署；只有构建或启动 `agent-runtime` 时才需要 `../../agent-runtime` 路径存在。首次构建会安装 Node 依赖，耗时取决于网络；后续复用镜像层。

在 `backend/.env` 中配置与 compose 对齐的值：

```dotenv
AGENT_RUNTIME_BASE_URL=http://127.0.0.1:8080
AGENT_RUNTIME_TOKEN=dev-agent-runtime-token
AGENT_RUN_TOKEN_SECRET=<change-me>
# 后端跑在宿主机、runtime 在 compose 容器内：runtime 不能用 127.0.0.1 回调宿主机
AGENT_RUNTIME_TOOL_BRIDGE_BASE_URL=http://host.docker.internal:8000
```

Linux 上 `host.docker.internal` 不会自动解析，需要给 runtime 增加 `host-gateway` 映射；macOS/Windows Docker Desktop 可直接使用。

然后迁移并启动 API（默认全部 action 走 pi；只有显式回滚到 python 的 action 才需要 Celery worker）：

```bash
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

> `AGENT_RUNTIME_TOKEN` 两端必须一致，否则 runtime 以 401 拒绝派发；修改 token 时同步 compose 与后端。生产环境不要使用示例 token/secret。

### 灰度

默认已是 `AGENT_RUNTIME_BACKEND=pi`、`LLM_BACKEND=pi`，直接按上面的启动步骤运行即可。bake 窗口内如需重新逐 action 灰度，可先把全局降回 `python`，再只把 `generate_concept_explanation` 的 run 派发切到 pi：

```dotenv
AGENT_RUNTIME_BACKEND=python
AGENT_RUNTIME_ACTION_BACKENDS='{"generate_concept_explanation":"pi"}'
LLM_BACKEND=pi
```

- `AGENT_RUNTIME_ACTION_BACKENDS` 只决定 run 由谁执行；`LLM_BACKEND=pi` 只决定节点对话/资料研读/画像/治理的 LLM 调用是否走 runtime 的 `/v1/completions*`。两者可以独立开启和回滚。
- 改完重启后端；触发一次 concept explanation 后，确认 `agent_runs.status` 进入 `waiting_for_governance`，且 `agent_run_events` 出现 `turn_started` / `artifact_created`。
- runtime 日志应出现对应 `runId` / `taskId`：`docker compose -f docker/docker-compose.yml logs -f agent-runtime`。

### 回滚

bake 窗口内回滚：

1. 显式设置 `AGENT_RUNTIME_BACKEND=python`、`LLM_BACKEND=openai`（不能删除变量，删除后走新的 pi 默认值），删除 `AGENT_RUNTIME_ACTION_BACKENDS` 中的 pi 条目（或整体改回 `{}`），然后重启后端。首次使用旧路径会各记录一次 deprecation warning。
2. runtime 可以继续运行，不需要数据迁移。确认无在途 run 后可选停掉：`docker compose -f docker/docker-compose.yml stop agent-runtime`。
3. **已经返回 202 的 run 不会回退到 Python 重跑**。它们继续由 runtime 执行，或由 `AGENT_RUNTIME_WATCHDOG_TIMEOUT_SECONDS`（默认 300s）收敛为 `failure_type=timeout`，避免重复工具调用与双写。回滚只影响回滚之后的新派发。
4. bake 窗口结束、确认 pi 稳定后，由 issue #31 删除旧 Python worker 与 `openai` 直连代码，届时本回滚矩阵同步移除。

### 排障

先用 `runId` / `taskId` 定位一次 run，再按以下顺序串联：

```bash
# 1) backend 日志：派发、终态收敛、治理启动
grep -E '<runId>|<taskId>' backend.log

# 2) runtime 日志：接受/拒绝、action 结果、取消、停机；不含 token/请求体
docker compose -f docker/docker-compose.yml logs -f agent-runtime

# 3) run 与 task 状态
docker exec agent-learning-postgres psql -U agent_learning -d agent_learning -c \
  "SELECT id, status, failure_type, failure_summary FROM agent_runs WHERE id = '<runId>';"
docker exec agent-learning-postgres psql -U agent_learning -d agent_learning -c \
  "SELECT id, agent_type, status, failure_type, error FROM agent_tasks WHERE id = '<taskId>';"

# 4) 事件日志：前端 SSE 的事实源
docker exec agent-learning-postgres psql -U agent_learning -d agent_learning -c \
  "SELECT seq, event_type, visibility, status, message, payload FROM agent_run_events WHERE agent_run_id = '<runId>' ORDER BY seq;"

# 5) 治理审阅：run 完成后的下一段链路
docker exec agent-learning-postgres psql -U agent_learning -d agent_learning -c \
  "SELECT id, status, attempt, failure_level, revision_decision FROM governance_reviews WHERE agent_run_id = '<runId>' ORDER BY attempt;"
```

常见现象：

- `curl /healthz` 失败：看 `docker compose -f docker/docker-compose.yml ps agent-runtime` 与对应日志；`AGENT_RUNTIME_TOKEN` 缺失时进程会直接退出。
- 派发 401：backend 与 runtime 的 `AGENT_RUNTIME_TOKEN` 不一致。
- 派发连接失败后回到 Python：`AGENT_RUNTIME_DISPATCH_FALLBACK=true` 且已确认 runtime 未接受 run；若要直接失败收敛，设为 `false`。
- run 卡在非终态：检查 runtime 是否存活/重启；watchdog 会在 `AGENT_RUNTIME_WATCHDOG_TIMEOUT_SECONDS` 后收敛为 timeout。
- tool bridge 失败：确认 `AGENT_RUNTIME_TOOL_BRIDGE_BASE_URL` 在容器内可达（宿主机场景用 `host.docker.internal`），且 `AGENT_RUN_TOKEN_SECRET` 已配置。

## 认证资料 RAG 向量化

学习路径和学习页使用仓库维护的认证资料作为 RAG 补充上下文，不复用资料研读页的用户上传材料。向量化前先把本地 OCR/PDF/DOCX 资料清洗成 JSONL，再写入 `learning_source_segments` 和 `learning_source_embeddings`。

原始资料放在 `course_fact_source/for-rag/`，清洗产物默认写到 `course_fact_source/certified_materials/`。这两个目录属于本地资料资产，已被 `.gitignore` 忽略；代码提交只包含生成、入库和向量化脚本。

资料源由 `course_fact_source/for_rag_manifest.json` 描述。新增或替换资料时，先把文件放入 `course_fact_source/for-rag/`，再在 manifest 中配置 `fileName`、`sourceId`、`sourceKind` 和 `title`；不需要修改生成脚本。

配置 `.env`：

```
EMBEDDING_API_KEY=sk-your-key
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_BASE_URL=https://api.openai.com/v1
```

本地 PostgreSQL 需要 pgvector，`docker/docker-compose.yml` 已使用 `pgvector/pgvector:pg18`：

```bash
docker compose -f docker/docker-compose.yml up -d postgres
uv run alembic upgrade head
```

生成清洗后的 segment JSONL：

```bash
uv run python scripts/build_for_rag_segments.py
```

入库并生成 embedding：

```bash
uv run python scripts/embed_learning_sources.py --batch-size 32
```

如只想验证链路且不落库，可加 `--dry-run --limit 1`。脚本会先按 `segmentId` 幂等写入 segment，再按 `provider + model + contentHash` 跳过已完成的 embedding。

### Provider 配置

| 配置项                         | 默认值 | 说明                                              |
| ------------------------------ | ------ | ------------------------------------------------- |
| `PROFILE_ANALYSIS_PROVIDER`    | `llm`  | `llm` / `llm_strict`（严格模式 LLM 失败返回 503） |
| `RESOURCE_GENERATION_PROVIDER` | `llm`  | `llm` / `static`                                  |

## code_lab 判题链路

需要启动 Piston 才能判题：

```bash
docker compose -f docker/docker-compose.yml up -d postgres redis piston-api
```

判题运行时安装：

```bash
cli/index.js -u http://localhost:2000 ppman install python=3.11.0
```

运行时检查：

```bash
uv run python scripts/check_piston_runtime.py --base-url http://localhost:2000 --runtime-version 3.11.0
```

## 验证

```bash
uv run pytest
uv run alembic upgrade head --sql
```

### CI

PR 和 push 到 `main` 会自动运行 `Backend CI`（[`.github/workflows/backend-ci.yml`](../.github/workflows/backend-ci.yml)）。workflow 启动 `pgvector/pgvector:pg18` 与 `redis:7-alpine` service 容器，依次执行 `uv sync --frozen` → `uv run alembic upgrade head` → `uv run pytest -q`，并用 `astral-sh/setup-uv` 的 `enable-cache` 缓存 uv 依赖。CI 不注入任何真实密钥，`LLM_API_KEY` / `EMBEDDING_API_KEY` 显式为空，LLM 相关路径走内置 fallback。

本地等价复现（需先 `docker compose -f docker/docker-compose.yml up -d postgres redis`）：

```bash
export DATABASE_URL='postgresql+psycopg://agent_learning:agent_learning@localhost:5432/agent_learning'
export REDIS_URL='redis://localhost:6379/0'
export LLM_API_KEY= EMBEDDING_API_KEY=
# 代理/沙箱环境需要清掉代理变量，普通本地环境可跳过
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy NO_PROXY no_proxy

uv run alembic upgrade head
uv run pytest -q
```

> 该 workflow 需在仓库 Settings → Branches 中配置为 `main` 的 required check；workflow 文件本身无法自动设置分支保护。

## 项目结构

```
backend/
├── app/
│   ├── api/routes/           # 路由模块（按能力分文件）
│   │   ├── health.py
│   │   ├── identity.py
│   │   ├── users.py
│   │   ├── learning_sessions.py
│   │   ├── materials.py
│   │   ├── material_session.py
│   │   ├── practice.py
│   │   └── workspace.py
│   ├── core/config.py        # 基础配置 + LLM 参数 + Provider 配置
│   ├── db/                   # SQLAlchemy engine、session dependency
│   ├── models/runtime.py     # 完整学习闭环 ORM 模型
│   └── services/             # 业务服务层
│       ├── identity.py
│       ├── learning_sessions.py
│       ├── code_lab.py
│       ├── profile_analysis.py / llm_profile_analysis.py
│       ├── resource_generation.py
│       ├── material_library.py / material_session.py / material_study_agent.py
│       ├── path_planning.py / diagnosis.py
│       └── judge_health.py
├── alembic/                  # 数据库迁移（6+ 版本）
├── docker/docker-compose.yml # 本地 PostgreSQL + Redis + Piston + pi runtime 编排
└── .env.example
```
