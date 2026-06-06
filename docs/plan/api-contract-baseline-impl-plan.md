> **状态**: 已完成（2026-06-06）。本计划已实施完毕，保留作为历史记录和复盘参考。

# Implementation Plan: API 契约收口

## 目标

把 v0.1 已存在的 HTTP API 响应契约收口为可回归基线，先解决错误响应形状、核心响应模型、OpenAPI 导出和前端类型漂移风险。

本计划不新增产品能力，不改变 **备考学习闭环** 的状态流转，不引入 CORS、中间件策略或启动失败结构化。CORS 和启动期行为留到演示/部署硬化阶段。

## 当前事实

- `CONTEXT.md` 已明确 v0.1 的 **API 契约** 以后端 FastAPI/Pydantic 产生的 OpenAPI schema 为源头。
- `CONTEXT.md` 已确认 **错误响应信封** 为三字段：`error`、`message`、`details`。
- `CONTEXT.md` 已确认 HTTP 状态码和 `error` 机器码分层：HTTP 状态码表达传输层错误族，`error` 表达产品/API 契约层原因。
- `backend/app/api/errors.py` 和 `backend/app/api/schemas.py` 已存在但未跟踪，像是 Phase 1/2 的草稿；实现前应先评估并接入，不从零重写。
- `backend/app/main.py` 已注册全局异常处理器（7 个 handler，2026-06-06 完成）。
- `backend/app/api/routes/learning_sessions.py` 仍存在 `JSONResponse` 422、`HTTPException(detail={...})` 503 和多处裸 `dict[str, Any]` 返回。
- `backend/app/api/routes/workspace.py` 仍存在 `LLM_UNAVAILABLE` 这类手写错误码。
- `backend/app/services/workspace.py` 当前用 `RuntimeError` 表达对话能力不可用；这会把普通运行时 bug 和外部能力不可用混在一起。
- `backend/app/api/routes/health.py` 只有 `/health/judge` 有 `response_model`，`/health` 和 `/health/db` 裸返 dict。
- `frontend/src/lib/types.ts` 仍使用旧 `ApiError` 形状：`code` 字段、`attemptId` 顶层字段，以及面向 code_lab 的窄 `details` 类型。
- `frontend/src/lib/api/request.ts` 当前读取 `body.code`，需要改为读取统一错误信封的 `body.error`。

## 已确认契约决策

### 错误响应信封

```json
{
  "error": "PROFILE_ANALYSIS_UNAVAILABLE",
  "message": "画像分析暂不可用。",
  "details": {}
}
```

- `error`: 稳定机器码，`UPPER_SNAKE_CASE`。
- `message`: 可读说明，可用于前端提示和日志摘要。
- `details`: 结构化附加上下文，外层固定为对象，内部结构由 `error` 机器码定义。
- v0.1 不加入 `timestamp`、`path`、`requestId`。

### 机器码命名规则

- 404: 按公开 API 资源类型命名，例如 `LEARNING_SESSION_NOT_FOUND`、`TASK_NOT_FOUND`。
- 409: 按 **动作驱动 API** 的动作或流程语义命名，例如 `PROFILING_ALREADY_COMPLETED`、`DIAGNOSIS_NOT_AVAILABLE`。
- 422: 按修复责任命名，例如 `REQUEST_VALIDATION_FAILED`、`PROFILING_SUBMISSION_VALIDATION_FAILED`、`CODE_LAB_SUBMISSION_VALIDATION_FAILED`。
- 503: 按公开产品能力命名，例如 `PROFILE_ANALYSIS_UNAVAILABLE`、`RESOURCE_GENERATION_UNAVAILABLE`、`CONVERSATION_UNAVAILABLE`。
- 机器码集中定义，异常映射、路由和测试共用，不在多处手写字符串。
- 机器码不能暴露 ORM 模型、数据库表、具体模型名、内部 endpoint 或凭证配置。

### 服务层边界

- 服务层保留领域/流程专用异常，例如 `ProfilingSubmissionValidationError`、`CodeLabSubmissionValidationError`、`LearningSessionConflictError`。
- API 层通过专用异常处理器把服务层异常转换成 `(HTTP status, ErrorCode, details)`。
- 服务层不抛绑定 HTTP 状态码或错误响应信封的通用 `ApiError`。

## 范围

### 做

- 接入统一 `ErrorResponse` Pydantic 模型。
- 新增或完善集中 `ErrorCode` 字符串枚举。
- 注册全局异常处理器。
- 把路由中的手写 `JSONResponse` 和 dict `detail` 收敛到统一错误映射。
- 给核心读端点和健康检查端点补齐 `response_model`。
- 导出 OpenAPI schema。
- 对照前端 `types.ts` 与 OpenAPI schema，更新前端错误类型和 API 请求错误解析。
- 更新 `docs/design/learning-session-api-v0.1.md`、`docs/plan/README.md` 和必要的 API 契约说明。

### 不做

- 不新增 CORS 或部署中间件。
- 不结构化 `lifespan` 启动失败输出。
- 不改变学习会话状态机。
- 不新增多模块动态路径规划。
- 不引入前端状态管理库或 OpenAPI 自动类型生成依赖。
- 不重构数据库模型或迁移。

## Phase 0: 草稿审计与测试锁定

### 0.1 审计现有未跟踪草稿

文件：

- `backend/app/api/errors.py`
- `backend/app/api/schemas.py`

判断标准：

- `ErrorResponse` 是否符合三字段契约。
- 是否已经定义可复用响应模型。
- 是否已有全局异常 handler，但未注册。
- 是否存在 `code` 字段、通用 `CONFLICT` / `NOT_FOUND` 默认机器码等需要改掉的设计。

处理原则：

- 能复用则接入并修正。
- 不合约的部分直接调整，不保留兼容分支。
- 不把草稿中的 `timestamp`、`path`、`requestId` 加入 v0.1。

### 0.2 锁定当前错误行为测试

新增或更新后端测试，先覆盖目标行为：

- FastAPI 请求体结构错误返回 `422 + REQUEST_VALIDATION_FAILED`。
- 不存在学习会话返回 `404 + LEARNING_SESSION_NOT_FOUND`。
- 重复建档返回 `409 + PROFILING_ALREADY_COMPLETED`。
- 建档语义不可接受返回 `422 + PROFILING_SUBMISSION_VALIDATION_FAILED`。
- code_lab 预筛选拒绝返回 `422 + CODE_LAB_SUBMISSION_VALIDATION_FAILED`。
- LLM 严格模式画像失败返回 `503 + PROFILE_ANALYSIS_UNAVAILABLE`。
- 对话 LLM 失败抛出 `ConversationUnavailableError`，并返回 `503 + CONVERSATION_UNAVAILABLE`。

测试断言统一检查：

```python
assert response.json().keys() == {"error", "message", "details"}
```

## Phase 1: ErrorResponse + ErrorCode + 异常映射

### 1.1 后端错误模型

文件：

- `backend/app/api/schemas.py`
- `backend/app/api/error_codes.py` 或 `backend/app/api/errors.py`

建议：

```python
from enum import StrEnum

class ErrorCode(StrEnum):
    REQUEST_VALIDATION_FAILED = "REQUEST_VALIDATION_FAILED"
    LEARNING_SESSION_NOT_FOUND = "LEARNING_SESSION_NOT_FOUND"
    TASK_NOT_FOUND = "TASK_NOT_FOUND"
    CODE_LAB_SUBMISSION_NOT_FOUND = "CODE_LAB_SUBMISSION_NOT_FOUND"
    PROFILING_ALREADY_COMPLETED = "PROFILING_ALREADY_COMPLETED"
    DIAGNOSIS_NOT_AVAILABLE = "DIAGNOSIS_NOT_AVAILABLE"
    DIAGNOSIS_ALREADY_COMPLETED = "DIAGNOSIS_ALREADY_COMPLETED"
    CODE_LAB_SUBMISSION_NOT_AVAILABLE = "CODE_LAB_SUBMISSION_NOT_AVAILABLE"
    NODE_FEEDBACK_NOT_AVAILABLE = "NODE_FEEDBACK_NOT_AVAILABLE"
    PROFILING_SUBMISSION_VALIDATION_FAILED = "PROFILING_SUBMISSION_VALIDATION_FAILED"
    CODE_LAB_SUBMISSION_VALIDATION_FAILED = "CODE_LAB_SUBMISSION_VALIDATION_FAILED"
    PROFILE_ANALYSIS_UNAVAILABLE = "PROFILE_ANALYSIS_UNAVAILABLE"
    RESOURCE_GENERATION_UNAVAILABLE = "RESOURCE_GENERATION_UNAVAILABLE"
    CONVERSATION_UNAVAILABLE = "CONVERSATION_UNAVAILABLE"
    INTERNAL_SERVER_ERROR = "INTERNAL_SERVER_ERROR"
```

`ErrorResponse`:

```python
class ErrorResponse(BaseModel):
    error: ErrorCode | str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
```

说明：

- 如果 Pydantic/OpenAPI 对 `ErrorCode | str` 生成过宽 schema，可改为 `error: str`，但代码内部仍使用 `ErrorCode`。
- `ErrorCode` 的 `StrEnum` 值等于机器码字符串，路由和测试直接复用。

### 1.2 异常映射

文件：

- `backend/app/api/errors.py`
- `backend/app/main.py`

设计：

- `request_validation_exception_handler`: FastAPI/Pydantic 校验错误 → `422 + REQUEST_VALIDATION_FAILED`。
- `http_exception_handler`: 仅兜底处理暂未迁移的 `HTTPException`，不鼓励新代码继续传 dict `detail`。
- 专用异常 handler 是服务层异常进入 HTTP 契约的唯一主路线：
  - `ProfilingSubmissionValidationError` → `422 + PROFILING_SUBMISSION_VALIDATION_FAILED`
  - `CodeLabSubmissionValidationError` → `422 + CODE_LAB_SUBMISSION_VALIDATION_FAILED`
  - `LLMProfileAnalysisError` → `503 + PROFILE_ANALYSIS_UNAVAILABLE`
  - `ConversationUnavailableError` → `503 + CONVERSATION_UNAVAILABLE`
- `unhandled_exception_handler`: `500 + INTERNAL_SERVER_ERROR`，不暴露内部异常字符串。

注册：

```python
app.add_exception_handler(RequestValidationError, request_validation_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(ProfilingSubmissionValidationError, profiling_submission_validation_handler)
app.add_exception_handler(CodeLabSubmissionValidationError, code_lab_submission_validation_handler)
app.add_exception_handler(LLMProfileAnalysisError, profile_analysis_unavailable_handler)
app.add_exception_handler(ConversationUnavailableError, conversation_unavailable_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)
```

路由不再 catch 服务层异常后手动调用 `raise_api_error(...)`。这种写法只是把当前手写 `JSONResponse` 换成 helper，仍会让映射逻辑散落在路由里。新路由应直接调用服务层，让专用 handler 统一映射。

### 1.3 路由清理

文件：

- `backend/app/api/routes/learning_sessions.py`
- `backend/app/api/routes/workspace.py`
- `backend/app/services/workspace.py`

改动：

- 移除 `from fastapi.responses import JSONResponse`。
- 路由不再捕获 `ProfilingSubmissionValidationError`、`CodeLabSubmissionValidationError`、`LLMProfileAnalysisError` 后手写 HTTP 响应。
- `workspace.py` 服务层新增 `ConversationUnavailableError`，对话 LLM 能力不可用时抛出该专用异常。
- 路由不再 catch `RuntimeError` 映射为 503；普通 `RuntimeError` 应进入 `INTERNAL_SERVER_ERROR`，不能伪装成对话能力不可用。
- `LLM_UNAVAILABLE` 被替换为 `CONVERSATION_UNAVAILABLE`。
- `LookupError` 和 `LearningSessionConflictError` 不能长期只按异常类型统一处理；本轮如继续在路由上下文中映射，必须集中到 helper/handler 注册区，并在后续服务层拆出更具体异常。

### 1.4 服务层异常补齐

文件：

- `backend/app/services/workspace.py`

新增：

```python
class ConversationUnavailableError(RuntimeError):
    """Conversation learning capability is temporarily unavailable."""
```

使用规则：

- 只有外部 LLM/对话能力不可用时抛出 `ConversationUnavailableError`。
- 服务层内部 bug、数据结构错误、未预期状态不应包装成 `ConversationUnavailableError`。
- API 层专用 handler 将其映射为 `503 + CONVERSATION_UNAVAILABLE`。

## Phase 2: 核心响应模型补齐

目标：让 FastAPI OpenAPI schema 真实描述前端消费的核心响应。

### 2.1 共享响应模型

文件：

- `backend/app/api/schemas.py`

模型清单：

- `HealthResponse`
- `DatabaseHealthResponse`
- `JudgeHealthResponse`
- `LearningSessionView`
- `DiagnosisQuestionsResponse`
- `TaskView`
- `CodeLabSubmissionView`
- `WorkspaceResponse`

约束：

- Pydantic 模型描述公开 API 投影，不镜像 ORM。
- `LearningResourceItemView` 可保留 `extra="allow"`，因为资源 `content` 会按资源类型展开。
- `WorkspaceResponse` 可阶段性保留部分 `dict[str, Any]`，但必须覆盖顶层稳定字段。

### 2.2 路由 response_model

文件：

- `backend/app/api/routes/health.py`
- `backend/app/api/routes/learning_sessions.py`
- `backend/app/api/routes/workspace.py`

补齐：

- `GET /health` → `HealthResponse`
- `GET /health/db` → `DatabaseHealthResponse`
- `GET /health/judge` → `JudgeHealthResponse`
- `POST /learning-sessions` → `LearningSessionView`
- `GET /learning-sessions/{session_id}` → `LearningSessionView`
- `GET /learning-sessions/{session_id}/diagnosis-questions` → `DiagnosisQuestionsResponse`
- `GET /tasks/{task_id}` → `TaskView`
- `GET /code-lab-submissions/{submission_id}` → `CodeLabSubmissionView`
- `GET /learning-sessions/{session_id}/workspace` → `WorkspaceResponse`

暂缓：

- `POST /profiling-submissions`
- `POST /diagnosis-submissions`
- `POST /code-lab-submissions`
- `POST /resources/{resource_item_id}/complete`
- `POST /node-feedback`
- `POST /conversation-messages`
- `POST /learning-completions`

这些提交类端点仍需统一错误信封，但 response_model 可在后续阶段补齐，避免一次性扩大响应模型面。

## Phase 3: OpenAPI 导出与前端类型对照

### 3.1 OpenAPI 导出脚本

文件：

- `backend/scripts/export_openapi.py`

行为：

```bash
cd backend
uv run python scripts/export_openapi.py > openapi.json
```

要求：

- 通过 `app.main:create_app()` 获取 schema。
- 输出稳定排序 JSON，便于 diff。
- 不连接数据库、不触发外部服务、不启动 ASGI server。

如果当前 `create_app()` 的 `lifespan` 只在 server 启动时触发，导出脚本可直接调用 `create_app().openapi()`。

### 3.2 前端类型对照

文件：

- `frontend/src/lib/types.ts`
- `frontend/src/lib/api/request.ts`

更新：

```ts
export interface ApiError {
  message: string;
  status?: number;
  error?: string;
  details?: Record<string, unknown>;
}
```

前端只导出并让组件消费 `ApiError`。`ErrorResponse` 是后端 OpenAPI 响应体形状，只在 `request.ts` 内部作为解析输入使用，不从 `types.ts` 公开导出，避免组件在 `ErrorResponse` 和 `ApiError` 之间二选一。

兼容处理：

- `request.ts` 读取 `body.error`。
- `request.ts` 把 HTTP status 与响应体 `{ error, message, details }` 合并为 `ApiError`。
- code_lab 违规列表从 `details.violations` 读取时先做类型收窄。
- 移除或废弃 `code` 字段，避免和新信封双轨。
- `attemptId` 不再作为顶层信封字段；如仍需要，必须放在 `details.attemptId` 或保持为后端专用迁移项并在计划中标记。

React 最佳实践约束：

- 不新增全局状态管理库。
- 不在组件中解析 HTTP message 字符串做分支。
- API 错误解析集中在 `request.ts`，页面组件只消费规范化后的 `ApiError`。
- 处理 code_lab violations 时用局部 helper 做类型收窄，避免在渲染里重复遍历和断言。
- 条件渲染继续使用 ternary，避免 `&&` 裸条件导致非布尔值渲染。

### 3.3 手工差异清单

在计划完成时记录：

- OpenAPI 中 `ErrorResponse` 是否为三字段。
- OpenAPI 中核心读端点是否有明确 response schema。
- 前端 `LearningSessionView`、`WorkspaceResponse`、`TaskView`、`CodeLabSubmissionResult` 是否与 OpenAPI 同名字段一致。
- 前端是否还有 `ApiError.code` 消费点。

自动生成 TypeScript 类型留到后续阶段，不在本轮引入依赖。

## Phase 4: 健康检查契约标准化

文件：

- `backend/app/api/routes/health.py`
- `backend/app/api/schemas.py`
- `backend/tests/test_startup_health.py`
- `backend/tests/test_judge_health.py`

改动：

- 删除 route-local `JudgeHealthResponse`，改用共享 schema。
- `/health` 返回 `HealthResponse`。
- `/health/db` 返回 `DatabaseHealthResponse`。
- `/health/judge` 保持 `healthy -> 200`，`degraded/unavailable -> 503`。

不做：

- 不改变根 `/health` 是否串联 Piston 的既有决策。
- 不给健康检查加 API key。
- 不改 `lifespan` 启动失败。

## Phase 5: 文档同步与验收基线

文件：

- `docs/design/learning-session-api-v0.1.md`
- `docs/design/code-lab-judge-v0.1.md`
- `docs/design/learning-workspace-api-v0.1.md`
- `docs/adr/0005-openapi-as-api-contract.md`
- `docs/plan/README.md`
- `CONTEXT.md`

更新内容：

- 记录 `ErrorResponse` 三字段契约。
- 记录 `error` 机器码命名规则。
- 标记 OpenAPI schema 导出命令。
- 更新 v0.1 当前验收基线，说明 API 契约收口完成后再进入多模块动态路径规划。
- 不新增 ADR，除非实现时发现必须改变 ADR-0005 的核心决策。当前只是落实 ADR-0005，不是新架构选择。

## 错误码初始清单

| HTTP | ErrorCode | 触发场景 |
| --- | --- | --- |
| 404 | `LEARNING_SESSION_NOT_FOUND` | 学习会话不存在 |
| 404 | `TASK_NOT_FOUND` | 异步任务不存在 |
| 404 | `CODE_LAB_SUBMISSION_NOT_FOUND` | code_lab 提交不存在 |
| 409 | `PROFILING_ALREADY_COMPLETED` | 重复提交建档 |
| 409 | `DIAGNOSIS_NOT_AVAILABLE` | 当前状态不能读取或提交诊断 |
| 409 | `DIAGNOSIS_ALREADY_COMPLETED` | 重复提交诊断 |
| 409 | `CODE_LAB_SUBMISSION_NOT_AVAILABLE` | 当前学习会话不能提交 code_lab |
| 409 | `RESOURCE_COMPLETION_NOT_AVAILABLE` | 当前资源不能标记完成；本轮确认后再落枚举 |
| 409 | `NODE_FEEDBACK_NOT_AVAILABLE` | 当前状态不能提交节点反馈 |
| 422 | `REQUEST_VALIDATION_FAILED` | 请求结构、类型、枚举、必填字段不符合 Pydantic 契约 |
| 422 | `PROFILING_SUBMISSION_VALIDATION_FAILED` | 建档问卷结构合法但领域语义不可接受 |
| 422 | `CODE_LAB_SUBMISSION_VALIDATION_FAILED` | code_lab 原始提交被预筛选拒绝 |
| 422 | `PROFILING_MODULE_NOT_AVAILABLE` | 建档问卷所选模块不在当前演示闭环支持范围内 |
| 503 | `PROFILE_ANALYSIS_UNAVAILABLE` | 画像分析 Agent 严格模式不可用 |
| 503 | `RESOURCE_GENERATION_UNAVAILABLE` | 资源生成能力不可用且不能回退 |
| 503 | `CONVERSATION_UNAVAILABLE` | 对话学习区 LLM 调用不可用 |
| 503 | `JUDGE_UNAVAILABLE` | 判题能力请求期不可用；如果仍只通过异步任务 `judge_error` 表达，则本轮不落 API 错误码 |
| 500 | `INTERNAL_SERVER_ERROR` | 未预期后端异常 |

实现时可以根据现有服务异常再补充，但必须遵守命名规则。

待实现确认：

- `RESOURCE_COMPLETION_NOT_AVAILABLE` 是否已有足够前端分支价值；如果只是普通冲突，可先用更具体的现有动作语义码。
- `JUDGE_UNAVAILABLE` 是否需要作为同步 API 错误返回。当前 code_lab 判题基础设施失败主要进入异步任务结果 `failed + judge_error`，若提交端点本身不直接返回 503，则不新增该机器码。

## 测试计划

### 后端

新增或更新：

- `backend/tests/test_api_errors.py`
- `backend/tests/test_learning_session_api.py`
- `backend/tests/test_startup_health.py`
- `backend/tests/test_judge_health.py`

覆盖：

- 全局请求结构校验错误。
- 404/409/422/503 信封 shape。
- code_lab 预筛选拒绝仍包含 violations。
- `HTTPException(detail="...")` 兜底也被包成 `ErrorResponse`。
- response_model 不改变成功响应 JSON 字段名。
- OpenAPI schema 包含 `ErrorResponse`、`LearningSessionView`、`DiagnosisQuestionsResponse`、`WorkspaceResponse`。

命令：

```bash
cd backend
uv run pytest
uv run python scripts/export_openapi.py > openapi.json
```

如本轮不提交 `openapi.json`，至少在测试/验收输出中确认导出命令成功。

### 前端

更新：

- `frontend/src/lib/api/request.ts`
- `frontend/src/lib/api/health.test.ts`
- `frontend/src/app/App.test.tsx` 或新增 request 单元测试

覆盖：

- 新信封 `{ error, message, details }` 能被解析为 `ApiError`。
- code_lab violations 仍能生成可读错误提示。
- 旧 `code` 字段不再作为主路径依赖。
- 未知 `error` 机器码回退到通用错误展示。

命令：

```bash
cd frontend
pnpm typecheck
pnpm lint
pnpm test
pnpm build
```

## 实施顺序

| Phase | 任务 | 完成标准 |
| --- | --- | --- |
| 0 | 审计草稿 + 写失败测试 | 明确复用/修改 `errors.py`、`schemas.py`，测试描述目标契约 |
| 1 | ErrorResponse/ErrorCode/异常映射 | 404/409/422/503 均返回三字段信封 |
| 2 | response_model 补齐 | 核心读端点和健康检查端点 OpenAPI 有明确 schema |
| 3 | OpenAPI 导出 + 前端类型对照 | 导出脚本可运行，前端读取 `error` 而非 `code` |
| 4 | 健康检查模型化 | `/health`、`/health/db`、`/health/judge` schema 一致 |
| 5 | 文档同步 | 设计文档和计划 README 反映 API 契约收口基线 |

## 风险与控制

- **风险：错误机器码过细导致过早固化。** 控制：只按公开 API 资源、动作语义、修复责任和公开能力边界命名，不按 ORM 或内部函数命名。
- **风险：response_model 过严导致现有动态资源内容被裁剪。** 控制：资源项和 workspace 的局部模型允许 `extra="allow"`，先固定顶层契约。
- **风险：全局异常 handler 吞掉测试中的真实错误。** 控制：`INTERNAL_SERVER_ERROR` handler 不暴露内部信息，但测试仍应在服务层单元测试中覆盖异常路径；集成测试只断言 API 契约。
- **风险：前端过度分支机器码。** 控制：只在确有用户旅程差异时按 `error` 分支；默认未知码走通用错误提示。
- **风险：OpenAPI 导出触发依赖连接。** 控制：导出脚本只调用 `create_app().openapi()`，不启动 lifespan。

## 完成标准

- 后端所有 4xx/5xx API 错误响应使用 `{ error, message, details }`。
- 现有手写 `JSONResponse` 422 被移除或集中化。
- `PROFILE_ANALYSIS_UNAVAILABLE`、`CONVERSATION_UNAVAILABLE` 等机器码由集中枚举提供。
- 核心读端点和健康检查端点具备 `response_model`。
- OpenAPI schema 可通过脚本导出。
- 前端 `request.ts` 消费 `error` 字段，类型定义与新信封一致。
- `CONTEXT.md`、设计文档、计划 README 与实现行为一致。
- 验证通过：`uv run pytest`、`pnpm typecheck`、`pnpm lint`、`pnpm test`、`pnpm build`。
