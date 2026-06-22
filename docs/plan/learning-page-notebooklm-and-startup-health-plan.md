# 学习页 NotebookLM 化与启动期健康检查计划

> **状态**: 已完成（2026-06-22 评估）。学习页三栏布局和启动期健康检查已落地。关于"不新增独立资料研读页"的约定已被后续实现覆盖——当前项目已有独立资料研读页（`MaterialStudyPage`），与学习页共享聊天组件但数据空间独立。

## 目标

把当前项目推进到一个可开发、可验收的版本：

1. 后端启动时先校验数据库连通性，失败则直接退出。
2. 后端启动时检查 Piston 连通性，失败只记录 warning，不阻断后端启动。
3. 学习页收敛为一个 notebook-like 工作区：左侧知识卡片，中央对话学习区，右侧资源生成区。
4. 学习结束由学生显式确认，不由模型自动判定。
5. 节点反馈前必须存在至少一次有效 `code_lab` 判题结果；`quiz` 不计入门禁。

> **状态说明**：本计划中的学习页三栏布局和启动期健康检查已落地。关于"不新增独立资料研读页"的约定已被后续实现覆盖——当前项目已有独立资料研读页（`MaterialStudyPage`），与学习页共享聊天组件但数据空间独立。
>
> 本计划保留历史价值以追溯学习页初始设计上下文，但不再作为决策依据。

本计划以 `CONTEXT.md` 里已确认的学习页边界为准，不新增独立资料研读页。

## 已确认边界

- 学习页就是学习工作区，不是自由聊天页。
- 中央对话区只能围绕当前学习节点和学习包工作。
- “学习完成确认”必须由学生显式触发。
- 简单测验评估属于 profiling 阶段，不进入后续节点反馈门禁。
- `quiz` 可以是学习过程中的练习，但不能替代 `code_lab` 门禁。
- `code_lab` 的 `passed=false` 仍算有效结果；`validation_failed` 和基础设施失败不算。

## API 契约

先定契约，再分头实现。前端不写 mock 业务流程，后端不补临时私有字段。

### Canonical session resource

`GET /api/v1/learning-sessions/{sessionId}` 继续作为会话主投影，只保留会话状态、当前画像、路径、学习包、`nextAction` 和 `profilingProvider`。

### Workspace subresource

`GET /api/v1/learning-sessions/{sessionId}/workspace` 作为学习页专用投影，提供三栏工作区所需数据：

- left: `knowledgePanel`
- center: `conversationPanel`
- right: `resourcePanel`
- `actionState.canCompleteLearning`
- `actionState.canSubmitNodeFeedback`
- `actionState.availablePractices`

### Write actions

- `POST /api/v1/learning-sessions/{sessionId}/conversation-messages`
- `POST /api/v1/learning-sessions/{sessionId}/learning-completions`
- existing `POST /code-lab-submissions`
- existing `POST /node-feedback`

### Conversation runtime

- Conversation replies use the existing LLM configuration (`llm_model`, `llm_base_url`, `llm_api_key`).
- The system prompt is derived from the current learning node and its knowledge cards.
- The model must stay scoped to the active learning node, not general chat.

### Gate exposure

节点反馈门禁由后端派生并暴露为只读 gate 字段，例如 `actionState.canSubmitNodeFeedback`，前端不重复实现门禁规则。

### Resource panel

右栏暂不引入独立“按需资源生成” mutation。v0.1 先消费当前学习包资源和资源生成摘要；如果后续确实需要按需生成，再补独立子资源。

### Frontend toolchain

当前前端工具链已存在，可直接使用 `pnpm typecheck`、`pnpm lint`、`pnpm test`、`pnpm build`。不需要先搭建脚手架。

## 后端计划

### 1. 启动期健康检查分层

目标是把“数据库必须可用”和“Piston 只做诊断”拆开。

实施方向：

- 在 FastAPI 启动阶段增加数据库连接检查。
- 数据库检查失败时直接抛错，让后端进程退出。
- Piston 检查保留为只读诊断。
- Piston 不可达时仅输出 warning，不阻塞后端启动。
- 保留现有 `/health`、`/health/db`、`/health/judge` 的职责分工，不把判题引擎塞进根健康检查。

建议实现方式：

- 将数据库健康检查抽成可复用的启动校验函数。
- 在 `app.main` 的应用工厂或 lifespan 阶段调用它。
- Piston 检查只用于日志和运维诊断，不作为启动门禁。

### 2. 启动期测试

补充测试覆盖：

- 数据库可达时，应用正常创建。
- 数据库不可达时，应用启动失败。
- Piston 不可达时，应用仍可启动，但会产生可观测 warning。

### 3. 保持判题边界不变

现有 code_lab 语义不改：

- `code_lab` 仍由后端封装判题执行引擎。
- 判题基础设施失败仍然和学生失败分离。
- 节点反馈门禁继续以有效 `code_lab` 判题结果为准。

### 4. 新增学习页动作 API

实现学习页工作区契约对应的新 endpoint：

- `GET /api/v1/learning-sessions/{sessionId}/workspace`
- `POST /api/v1/learning-sessions/{sessionId}/conversation-messages`
- `POST /api/v1/learning-sessions/{sessionId}/learning-completions`

要求：

- `workspace` 返回学习页三栏所需的只读投影。
- `conversation-messages` 同步返回用户消息和助手回复，前端不需要再发第二次拉取请求才能展示一轮对话。
- `learning-completions` 返回刷新后的 `workspace`，让前端直接切到练习 / code_lab 的下一步。
- `canSubmitNodeFeedback` 由后端派生并随 `workspace.actionState` 返回。

## 前端计划

### 1. 学习页改造为 notebook-like 工作区

学习页采用三栏布局：

- 左栏：知识卡片 / 当前学习节点要点
- 中栏：对话学习区
- 右栏：资源生成区 / 当前学习包资源

要求：

- 不新增独立 notebooklm 页面。
- 不让对话区变成自由聊天产品。
- 所有展示都围绕当前 `learningSession` 投影。
- `workspace` 是学习页的主要数据来源，不在前端拼接 chat mock 或 gate mock。

### 2. 学习流控

学习页只做表达，不自建业务状态机。

要求：

- “完成学习，进入练习”由学生显式点击。
- `nextAction` 继续由后端派生。
- 学习页根据 `nextAction` 显示当前可执行动作，而不是自己推理状态。

### 3. 练习与门禁

前端只渲染后端允许的练习入口：

- `available_practices` / 学习包资源决定可见入口。
- `quiz` 只作为过程练习展示。
- 节点反馈入口只在存在有效 `code_lab` 判题结果后开放。

### 4. 组件拆分

建议把学习页拆成清晰的展示组件：

- `LearningWorkspace`
- `KnowledgePanel`
- `ConversationPanel`
- `ResourcePanel`
- `NextActionBanner`
- `NodeFeedbackForm`

保持单向数据流：

- 用户动作 -> API 调用 -> 刷新会话 -> 重新渲染

## 验证计划

后端：

- `uv run pytest`
- `uv run alembic upgrade head --sql`

前端：

- `pnpm typecheck`
- `pnpm lint`
- `pnpm test`
- `pnpm build`

前置条件：

- API 契约文档已先定稿并与实现计划对齐。
- 前端可直接基于 `workspace` 投影实现，不需要先写临时假数据。

端到端：

- 启动后端时，数据库失败应阻断启动。
- 启动后端时，Piston 失败只 warning。
- 学习页能显示三栏工作区。
- 学生显式完成学习后，进入练习或 code_lab 流程。
- 节点反馈前必须存在有效 `code_lab` 结果。

## 暂不做

- 不新增独立资料研读页。（**已在后续迭代中实现**——当前项目已有独立的 `MaterialStudyPage`，与学习页共享聊天组件但数据空间独立。）
- 不让模型自动判定“学习结束”。
- 不让 `quiz` 替代 `code_lab` 门禁。
- 不引入前端全局状态管理库。
- 不把 Piston 暴露成通用代码运行接口。

## 完成标准

- 数据库是后端启动硬门槛。
- Piston 是只读诊断依赖，不阻断后端启动。
- 学习页已收敛为 notebook-like 工作区。
- 学习完成与节点反馈门禁规则已落入代码和测试。
- 前后端验证命令通过。
