# 中部对话栏重构与流式对话实施计划

## 目标

围绕学习页和资料研读页的中部对话栏做一次桌面端体验升级：先重构共享 chat 组件，让 AI 回答从普通聊天气泡升级为阅读优先的 AI 学习卡片；再新增基于 SSE 的流式对话轮次 API，让学习页对话和资料研读 QA 都能以真实增量事件驱动前端渲染。

本计划承接 `CONTEXT.md` 中 **中部对话栏**、**AI 学习卡片**、**流式对话轮次** 的定义，以及 ADR-0027 的 SSE turn events 决策。

## 范围

### 必做

- 重构 `frontend/src/components/chat/` 下的共享组件：
  - `ChatPanelShell.tsx`
  - `ChatBubble.tsx`
  - `ChatComposer.tsx`
  - 新增 AI 学习卡片、快捷问题 chips、流式状态展示等小组件。
- 让 `ConversationPanel.tsx` 和 `MaterialQuestionPanel.tsx` 复用同一套中部对话栏骨架。
- 学习页和资料研读页保留业务语义差异：
  - 学习页：围绕当前学习节点和学习包资源。
  - 资料研读页：围绕当前资料研读材料和来源引用。
- 输入区从单行 input 升级为自适应多行 composer。
- 有消息后在 composer 上方显示轻量快捷问题 chips，支持更多和收起。
- AI 回答以一张学习卡片逐步填充，卡片顶部显示轻量阶段状态。
- 新增 SSE turn/events API：
  - 创建 turn。
  - 订阅 turn events。
  - 显式 stop turn。
- 用户主动停止生成时持久化部分回答，并标记 `answerStatus=partial`、`finishReason=user_stopped`。
- 系统失败不写入正式历史，只在当前界面显示可重试失败卡片。
- 保留现有同步 JSON 接口一段时间，避免一次性破坏现有调用和测试。

### 不做

- 不做移动端重构；本轮以桌面三栏工作区为目标。
- 不重排 `LearningWorkspace.tsx` / `MaterialWorkspace.tsx` 的整体三栏布局。
- 不把中部对话栏做成通用聊天产品。
- 不引入暗色主风格，只借鉴底部快捷 action chips、状态摘要和 composer 结构。
- 不实现多 agent 切换 UI；只在事件协议中预留 `agentId`、`agentName`、`role` 等字段。
- 不引入整套 UI 组件库。
- 不把 token 级增量逐条写入数据库。

## 当前事实

- 学习页中部栏由 `frontend/src/components/ConversationPanel.tsx` 承载，并复用：
  - `frontend/src/components/chat/ChatPanelShell.tsx`
  - `frontend/src/components/chat/ChatBubble.tsx`
  - `frontend/src/components/chat/ChatComposer.tsx`
- 资料研读页中部栏由 `frontend/src/components/MaterialQuestionPanel.tsx` 承载，并复用同一套 chat 组件，同时包含 `InlineCites` / `CitationFootnotes` 来源交互。
- 学习页发送消息当前调用 `sendConversationMessage()`，走 `POST /learning-sessions/{sessionId}/conversation-messages`，返回完整 JSON。
- 资料研读页提问当前调用 `askMaterialQuestion()`，走 `POST /learning-sessions/{sessionId}/material-session/questions`，返回完整 JSON。
- 后端 `backend/app/api/routes/workspace.py` 提供 `conversation-messages` 同步接口。
- 后端 `backend/app/services/workspace.py` 当前使用 OpenAI Chat Completions 一次性生成完整回答后写入 `conversation_context`。
- 后端 `backend/app/api/routes/material_session.py` 和 `backend/app/services/material_study_agent.py` 当前提供资料研读同步问答。
- 现有代码搜索未发现 `StreamingResponse`、SSE、`EventSource` 或前端 `ReadableStream` 消费。

## 设计原则

- 阅读优先：AI 回答首先是学习内容，不是调度日志。
- 骨架统一：学习页和资料研读页共享中部对话栏组件骨架。
- 语义分化：学习页叫参考资源，资料研读页叫材料依据。
- 真流式：使用 SSE 增量事件，不用前端假打字效果伪装。
- 历史克制：只保存完成回答和用户主动停止后的部分回答。
- 桌面聚焦：本轮不承担移动端信息架构重排。
- API 资源化：按 turn 和 events 建模，不新增含糊的 `/streamChat` 动作端点。

## API 契约计划

### 学习页对话 turn

新增：

```text
POST /api/v1/learning-sessions/{sessionId}/conversation-turns
GET  /api/v1/learning-sessions/{sessionId}/conversation-turns/{turnId}/events
POST /api/v1/learning-sessions/{sessionId}/conversation-turns/{turnId}/stop
```

`POST /conversation-turns` 创建一次流式对话轮次，返回：

```json
{
  "turnId": "uuid",
  "status": "pending",
  "eventsUrl": "/api/v1/learning-sessions/{sessionId}/conversation-turns/{turnId}/events"
}
```

`GET /events` 返回 `text/event-stream`，事件必须可被前端增量消费。

`POST /stop` 表示学生主动停止生成。它不是网络断开，也不是系统失败。

### 资料研读 question turn

新增：

```text
POST /api/v1/learning-sessions/{sessionId}/material-session/question-turns
GET  /api/v1/learning-sessions/{sessionId}/material-session/question-turns/{turnId}/events
POST /api/v1/learning-sessions/{sessionId}/material-session/question-turns/{turnId}/stop
```

资料研读 turn 必须保留 source-grounded 语义：

- 只有 `answered` 状态可以进入 LLM 内容生成。
- 非 `answered` 状态仍返回结构化状态，不伪装成通用回答。
- 来源引用继续使用资料研读现有 source ref 语义。

### SSE event schema

事件采用多 agent 友好结构，即使本轮只显示单 agent：

```json
{
  "turnId": "uuid",
  "sequence": 12,
  "eventType": "message.delta",
  "agentId": "primary",
  "agentName": "AI 学习向导",
  "role": "assistant",
  "stage": "answering",
  "contentDelta": "这里是增量文本",
  "sourceRefs": [],
  "turnStatus": "streaming",
  "createdAt": "2026-07-02T00:00:00Z"
}
```

建议事件类型：

- `turn.created`
- `turn.stage`
- `message.delta`
- `source.refs`
- `turn.completed`
- `turn.partial`
- `turn.failed`
- `turn.heartbeat`

建议阶段：

- `retrieving`
- `thinking`
- `answering`
- `finalizing`

### 状态与持久化

Turn 状态：

- `pending`
- `streaming`
- `completed`
- `partial`
- `failed`
- `cancelled`

回答状态：

- `completed`
- `partial`
- `failed`

结束原因：

- `completed`
- `user_stopped`
- `upstream_error`
- `policy_blocked`

持久化规则：

- `completed + completed`：写入正式历史。
- `partial + user_stopped`：写入正式历史，但 UI 必须标注“部分回答 · 用户停止生成”。
- `failed + upstream_error`：不写正式历史，仅保留当前界面的临时失败卡片。
- SSE 断开不能自动视为用户停止；只有 stop endpoint 才能触发 `user_stopped`。

### 兼容策略

- 保留现有：
  - `POST /learning-sessions/{sessionId}/conversation-messages`
  - `POST /learning-sessions/{sessionId}/material-session/questions`
- 新 UI 可以先通过 feature flag 或分阶段接入 turn/events。
- 旧同步接口继续用于现有测试、回退和非流式调用。

## 前端计划

### Phase 1: 静态中部栏重构

目标：不改 API，先把 UI 结构升级到目标形态。

修改范围：

- `frontend/src/components/chat/ChatPanelShell.tsx`
- `frontend/src/components/chat/ChatBubble.tsx`
- `frontend/src/components/chat/ChatComposer.tsx`
- 新增：
  - `AssistantAnswerCard.tsx`
  - `ChatQuickActions.tsx`
  - `StreamingStatusLine.tsx`
  - `ChatSourceRefs.tsx` 或复用现有引用组件后封装业务标签。

要求：

- 用户消息仍是短气泡，右侧对齐。
- AI 消息默认使用学习卡片样式，宽度更适合阅读。
- AI 学习卡片支持 Markdown 渲染、列表、代码块、行内代码和来源区。
- 卡片内部不强制 JSON 模板，但对标题、列表、引用区做清晰样式。
- `ChatComposer` 改为 textarea：
  - 默认 1 行。
  - 最多 5 行自动增高。
  - `Enter` 发送。
  - `Shift+Enter` 换行。
- 有消息时显示一行轻量快捷 chips：
  - 最多 3 个可见。
  - 超出显示更多入口。
  - 支持本会话内收起。
- 学习页 chips 围绕当前学习节点。
- 资料研读页 chips 围绕当前材料。
- 不使用暗色主风格。

验收：

- 学习页和资料研读页中部栏视觉骨架一致。
- AI 回答明显比用户气泡更适合阅读。
- composer 不会因为长问题撑破中部栏。
- chips 不进入消息流，不抢占主阅读空间。

### Phase 2: 业务接入层整理

目标：让两个业务 panel 只表达语义差异，不重复中部栏结构。

修改范围：

- `frontend/src/components/ConversationPanel.tsx`
- `frontend/src/components/MaterialQuestionPanel.tsx`

学习页接入：

- eyebrow/title 保持“学习对话 / AI 学习向导”或更贴合 **对话学习区** 的文案。
- 来源区标签使用“参考资源”。
- 完成学习 CTA 保留在 header action 区。
- 空状态建议围绕当前学习节点。

资料研读页接入：

- eyebrow/title 保持“材料对话 / AI 研读助手”或更贴合资料研读。
- subtitle 使用当前材料标题。
- 来源区标签使用“材料依据”。
- `InlineCites` / `CitationFootnotes` 迁入统一引用区域或通过 adapter 接入。
- 非 `answered` 状态显示来源不足、问题过宽或材料不足的学习性提示。

验收：

- `ConversationPanel` 和 `MaterialQuestionPanel` 不再各自维护重复的空态/chips/composer 结构。
- 业务差异集中在 props、adapter 或小的 render slot。

### Phase 3: 前端流式状态层

目标：在接后端 SSE 前，把前端状态模型准备好。

新增或调整：

- `useStreamingTurn` hook：
  - 创建 turn。
  - 订阅 SSE。
  - 聚合 `contentDelta`。
  - 处理 stage。
  - 处理 stop。
  - 处理 failed。
- `TransientAssistantMessage` 状态：
  - `turnId`
  - `content`
  - `stage`
  - `status`
  - `sourceRefs`
  - `answerStatus`
  - `finishReason`
- `ChatComposer` 在 streaming 时按钮切换为“停止生成”。

前端规则：

- 流式中不允许同时发送第二个问题。
- 点击停止后调用 stop endpoint，而不是仅关闭 EventSource。
- stop 成功后将临时卡片转为历史卡片。
- upstream failure 显示失败卡片和重试按钮。
- 重试创建新的 turn。

验收：

- 用 mock SSE 或测试替身可以验证 delta 聚合。
- 用户停止和系统失败在 UI 上可区分。
- SSE 断开不被误判为用户停止。

## 后端计划

### Phase 4: turn 数据模型

目标：为学习页和资料研读页提供流式轮次生命周期。

可选实现路径：

1. 先用现有 JSONB 字段保存 turn 状态，减少迁移面。
2. 新增 `conversation_turns` / `material_question_turns` 表，结构更清晰。

推荐：新增表。理由是 turn 有独立生命周期、状态、结束原因和事件序号，长期放在 JSONB 中会让并发和测试变复杂。

建议字段：

- `id`
- `learning_session_id`
- `material_id` nullable
- `kind`: `learning_conversation` / `material_question`
- `question`
- `answer`
- `answer_status`
- `finish_reason`
- `status`
- `agent_id`
- `agent_name`
- `event_sequence`
- `source_refs`
- `created_at`
- `started_at`
- `completed_at`
- `stopped_at`
- `failed_at`
- `error_code`
- `error_message`

迁移要求：

- 新增 Alembic migration。
- 更新 SQL head snapshot。
- 后端模型使用 SQLAlchemy 2.x 显式类型。

### Phase 5: learning conversation turn API

目标：学习页对话支持真流式。

修改范围：

- `backend/app/api/routes/workspace.py`
- `backend/app/services/workspace.py`
- `backend/app/api/schemas.py` 或新增专用 schemas。
- `backend/tests/` 中新增或更新 workspace/conversation tests。

实现要求：

- `POST /conversation-turns` 校验学习会话和当前学习包。
- `GET /events` 使用 `StreamingResponse` 输出 `text/event-stream`。
- OpenAI 调用切换为 streaming。
- delta 事件按顺序输出。
- completed 时写入正式 `conversation_context` 或新的 turn 历史投影。
- failed 时不写正式历史。
- stop endpoint 需要能把当前累计内容写入 partial 历史。

风险点：

- FastAPI sync route 与 streaming generator 的组合。
- 数据库 session 生命周期不能跨长流错误使用。
- stop endpoint 和正在运行的 generator 之间需要共享 turn 状态。

建议先实现保守版本：

- 每个 turn 的生成循环定期读取 turn 状态。
- stop endpoint 将状态置为 stop requested。
- generator 观察到 stop requested 后写 partial 并发 `turn.partial`。

### Phase 6: material question turn API

目标：资料研读 QA 支持真流式，同时保留 source-grounded 门控。

修改范围：

- `backend/app/api/routes/material_session.py`
- `backend/app/services/material_study_agent.py`
- `backend/app/services/material_session.py`
- `backend/tests/test_material_session_api.py`
- `backend/tests/test_material_study_agent.py`

实现要求：

- 创建 question turn 前先执行现有材料激活和门控校验。
- 非 `answered` 状态可直接完成 turn，不进入 LLM streaming。
- `answered` 状态进入流式 LLM 回答。
- source refs 可先在 `source.refs` 事件中输出，也可在 completed 事件中输出。
- completed 后写入 `MaterialQuestionAnswer` 正式历史。
- user stopped 后写入 partial 历史，并标记 finish reason。
- upstream failure 不写正式 QA 历史。

验收：

- 无 active material 仍返回冲突错误。
- insufficient source 不伪装成通用回答。
- 用户停止和系统失败可测试。

## 测试策略

### 前端单元测试

建议覆盖：

- `ChatComposer`：
  - textarea 自动增高。
  - Enter 发送。
  - Shift+Enter 换行。
  - streaming 时显示停止生成。
- `AssistantAnswerCard`：
  - completed 状态。
  - partial + user_stopped 标签。
  - failed 临时卡片。
  - source refs 标签差异。
- `ChatQuickActions`：
  - 空状态强展示。
  - 有消息后轻量 chips。
  - 收起状态。
- `useStreamingTurn`：
  - delta 聚合。
  - stage 更新。
  - completed 转历史。
  - stop 调用。
  - failed 不入历史。

### 后端测试

建议覆盖：

- 创建 learning conversation turn。
- SSE event 格式和顺序。
- completed 写入历史。
- user stop 写入 partial。
- upstream failure 不写历史。
- 创建 material question turn。
- material non-answered 状态不进入 LLM。
- source refs 输出。
- stop endpoint 幂等性。

### 集成测试

建议覆盖：

- 学习页发送问题 -> SSE delta -> completed -> workspace 刷新显示历史。
- 学习页发送问题 -> stop -> partial 历史可见。
- 资料研读页提问 -> source refs -> completed -> QA window 刷新。
- 资料研读页 upstream failure -> 当前失败卡片可重试，刷新后不进入历史。

### 手工验收

桌面端路径：

1. 创建或恢复学习会话。
2. 进入路径页并打开学习节点。
3. 在学习页中部对话栏发送问题。
4. 观察 AI 学习卡片流式填充。
5. 点击停止生成，确认历史中显示“部分回答 · 用户停止生成”。
6. 再次发送问题，确认没有并发 turn。
7. 打开资料研读入口，激活材料。
8. 发送材料相关问题，确认材料依据可点击。
9. 触发来源不足问题，确认不会生成无来源通用回答。
10. 验证底部快捷 chips 有消息后仍可用且可收起。

## 验证命令

前端修改后：

```text
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

后端修改后：

```text
uv run pytest
uv run alembic upgrade head --sql
```

如果只完成 Phase 1-3 且不改后端 schema，可不运行 Alembic SQL 渲染，但必须说明未改数据库迁移。

## 实施顺序

1. 文档和契约收口
   - 保持 ADR-0027。
   - 本计划作为执行入口。
   - 如 API 字段再变化，先更新本计划再实现。

2. UI 静态重构
   - 新增 AI 学习卡片、composer、chips 等共享组件。
   - 迁移学习页和资料研读页接入层。
   - 使用现有同步 API 验收视觉和交互。

3. 前端流式状态模型
   - 新增 hook 和 transient message 层。
   - 用 mock event source 或测试替身覆盖 delta 聚合。
   - 暂不切真实后端。

4. 后端 learning conversation turn/events
   - 新增模型、迁移、schema、route、service。
   - 接 OpenAI streaming。
   - 覆盖 completed、partial、failed。

5. 前端接入 learning conversation SSE
   - `ConversationPanel` 切换到 turn/events。
   - 保留旧同步接口回退路径。

6. 后端 material question turn/events
   - 保留资料研读门控。
   - 接 streaming。
   - 覆盖来源、partial、failed。

7. 前端接入 material question SSE
   - `MaterialQuestionPanel` 切换到 question-turn/events。
   - 保留旧同步接口回退路径。

8. 全链路验收
   - 跑自动化测试。
   - 手工跑学习页和资料研读页桌面流程。
   - 记录剩余风险。

## 验收标准

### 视觉与交互

- 中部对话栏在学习页和资料研读页共享同一套骨架。
- AI 回答以阅读卡片展示，不像普通聊天气泡堆叠。
- 用户消息、AI 回答、状态行、来源区和快捷 chips 层级清楚。
- composer 支持多行输入，生成中可停止。
- 有消息后快捷入口采用轻量 chips，不进入消息流。
- 不出现暗色聊天产品主风格。

### API

- turn 创建、events 订阅、stop 端点语义清晰。
- SSE event payload 支持多 agent 字段预留。
- stop endpoint 和网络断开语义分离。
- user stopped 写 partial 历史。
- upstream failure 不写正式历史。
- 旧同步接口仍可用。

### 数据

- 不持久化 token 级增量。
- 历史记录可区分 completed 和 partial。
- 资料研读 QA 仍满足 source-grounded 边界。
- 学习页对话仍受当前学习节点和学习包约束。

### 测试

- 前端 lint/typecheck/test/build 通过。
- 后端 pytest 通过。
- 如果新增迁移，Alembic SQL 渲染通过。
- 手工桌面验收路径通过。

## 风险与缓解

- 风险：SSE 与 FastAPI DB session 生命周期处理不当。
  - 缓解：流式生成过程避免长期持有可变 ORM 对象；需要写状态时打开短事务。

- 风险：stop endpoint 与 streaming generator 竞争。
  - 缓解：turn 状态持久化，generator 定期读取 stop requested 状态。

- 风险：资料研读流式化破坏来源门控。
  - 缓解：先执行检索门控，只有 `answered` 进入 LLM streaming。

- 风险：AI 学习卡片变成复杂模板，拖慢输出。
  - 缓解：保留 Markdown 主体，只做轻结构样式，不要求模型返回严格 JSON。

- 风险：多 agent 预留字段诱导本轮过度实现。
  - 缓解：事件 schema 预留字段，但 UI 不展示 agent 切换，也不实现 agent 编排台。

- 风险：旧同步接口和新流式接口并存导致分支复杂。
  - 缓解：前端 API client 明确命名同步与流式方法，旧接口只作为回退和兼容路径。

## 暂不做

- 移动端三栏降级、tab 或 accordion 重排。
- WebSocket。
- 用户可见多 agent 切换 UI。
- agent 调度日志消息流。
- 完整历史分页、搜索或加载更多。
- 暗色模式。
- 大型 UI 库迁移。

## 完成标准

- `CONTEXT.md` 和 ADR-0027 与实现一致。
- 中部对话栏桌面体验完成静态重构。
- 学习页和资料研读页都能通过 SSE 真流式输出。
- 用户主动停止生成后可在历史中看到部分回答状态。
- 系统失败可重试且不污染正式历史。
- 自动化验证和桌面手工验收均通过。
