# 资料研读 1.0 实施计划

> **状态**: 核心已完成 / 待收尾（2026-06-22 评估）。后端核心和前端 `MaterialStudyPage` 已落地：材料库、material-session、摘要、QA（始终尝试回答）、局部资源、回流信号、节点反馈消费弱信号、NotebookLM 式引用交互均已实现，后端/前端测试通过。**3 项待补**：边界场景回归覆盖率、节点反馈消费弱信号事务端到端手工验收、剩余 8 条验收脚本端到端回归执行。

## 目标

实现 1.0 **资料研读入口** 的完整纵切：学生可以上传或粘贴资料、激活材料、生成摘要、基于来源分段问答、生成局部资源、确认回流信号，并在节点反馈边界把待消费弱信号纳入画像更新。

本计划以 `CONTEXT.md` 和 `docs/adr/0017-persistent-material-study-library.md` 为事实源。资料研读是辅助空间，不控制主学习路径，不直接写学生画像，不进入主模式 RAG。

实施前置：确认 `docs/adr/0017-persistent-material-study-library.md` 已存在并纳入版本控制；如果缺失，应先创建 ADR 或把持久化材料库的关键决策完整写入本计划。

## 范围

### 必做

- 学生维度 **资料研读材料库**：上传、列表、详情元数据、删除。
- 学习会话维度 `material-session`：激活、关闭、读取当前状态。
- 资料研读结构层：文本输入校验、50000 字符上限、500 字符最小门槛、规则分段；PDF 纯文本抽取作为本计划主动纳入的可选加分项，若实现则必须遵守同一结构层门槛。
- 资料研读内容层：摘要、QA、局部资源，全部有 schema 校验和规则兜底。
- 回流信号候选：规则计数、独立列表、幂等确认、写入 `pending_signals`。
- 节点反馈消费弱信号：同一事务写画像、写 Agent 痕迹、清空 `pending_signals`。
- 前端资料研读入口和工作区。
- 8 条 **资料研读验收脚本**。

### 不做

- OCR、图片 PDF、Word、PPT、多文件上传。
- 向量库、embedding、LLM 语义分段。
- 用户上传资料进入主模式 RAG。
- 局部资源进入主学习包、完成门禁、code_lab/code_case。
- `signalDecisions` 学生可见 API 投影。

## API 设计

按资源边界拆分两层 API：材料生命周期属于学生维度，资料研读活动属于学习会话维度。

### 学生维度材料库

```http
POST   /api/v1/students/{student_id}/materials
GET    /api/v1/students/{student_id}/materials
GET    /api/v1/students/{student_id}/materials/{material_id}
DELETE /api/v1/students/{student_id}/materials/{material_id}
```

约束：

- `POST` 只写材料库，不隐式激活材料。
- 列表和详情只返回材料元数据，不返回原文、分段正文或 QA 历史。
- 删除使用硬删除；因为删除端点是学生维度，删除材料时必须清理该学生所有引用该材料的 learning sessions，而不是只处理某个“当前 session”。
- 若某个 learning session 的 `active_material_id` 指向被删除材料，删除事务应将该 session 的 `active_material_id` 置空、清空资料研读会话临时层，并让后续 `GET material-session` 返回 `no_active_material`。
- 同一学生最多 50 份材料。

上传成功响应应包含：

```json
{
  "materialId": "mat_002",
  "title": "我的排序笔记",
  "charCount": 12350,
  "truncated": false,
  "segmentCount": 8,
  "summaryStatus": "not_generated",
  "createdAt": "2026-06-07T16:00:00Z"
}
```

### 学习会话维度资料研读空间

```http
GET  /api/v1/learning-sessions/{session_id}/material-session
POST /api/v1/learning-sessions/{session_id}/material-session/activate
POST /api/v1/learning-sessions/{session_id}/material-session/close
POST /api/v1/learning-sessions/{session_id}/material-session/questions
POST /api/v1/learning-sessions/{session_id}/material-session/summary
POST /api/v1/learning-sessions/{session_id}/material-session/local-resources
GET  /api/v1/learning-sessions/{session_id}/material-session/backflow-signals
POST /api/v1/learning-sessions/{session_id}/material-session/backflow-signals/{signal_id}/confirm
```

约束：

- `material-session.status` 只有 `active` 和 `no_active_material`。
- 主投影只返回 `candidateSignalCount`，候选列表走独立 GET。
- `activate` 只激活已有材料，不创建材料。
- `activate` 必须校验材料归属：`material.student_id == learning_session.student_id`，跨学生材料激活返回 404 或 403 语义的稳定错误，不能把其他学生材料加载进当前会话。
- 切换材料等同于关闭当前研读空间并激活新空间，清空会话临时层。
- `confirm` 幂等；候选清空后返回 `SIGNAL_NO_LONGER_AVAILABLE`。

### 错误码

新增稳定错误码：

- `MATERIAL_TEXT_TOO_SHORT`，HTTP 422，text 归一化后少于 500 字符。
- `MATERIAL_TEXT_EXTRACTION_FAILED`，HTTP 422，PDF 无法提取足够文本。
- `MATERIAL_LIMIT_EXCEEDED`，HTTP 409，同一学生材料数量已达到 50。
- `SIGNAL_NO_LONGER_AVAILABLE`，HTTP 404，候选因切换、关闭或删除已清空。

错误响应沿用三字段信封：`error`、`message`、`details`。

## 后端计划

### 数据模型和迁移

新增或扩展运行时模型：

- `Material`
  - student_id
  - title
  - char_count
  - truncated
  - segment_count
  - summary
  - summary_status
  - summary_provider
  - created_at / updated_at
- `MaterialSegment`
  - material_id
  - segment_index
  - text
  - char_start
  - char_end
- `MaterialQuestionAnswer`
  - material_id
  - question
  - answer
  - answer_status
  - answer_provider
  - source_refs
  - created_at
- `BackflowSignal`
  - learning_session_id
  - material_id nullable
  - signal_type
  - target
  - confidence
  - source_refs
  - evidence_summary
  - confirmed_at
  - source_deleted
  - consumed_at nullable
- `AgentTrace`
  - learning_session_id
  - agent_name
  - action_name
  - evidence_summary
  - output_summary
  - adopted
  - source_material_id nullable
  - source_deleted
  - created_at
- `LearningSession`
  - active_material_id
  - pending_signals
  - material_session_context JSONB，至少包含：
    - `candidateSignals`
    - `resourcePreferenceCounters`
    - `suspectedWeakModuleCounters`
    - `suspectedStuckPointCounters`
    - `localResource`
  - 如复用现有 `material_reflection_context`，必须先固定同等 JSON schema，不能继续作为无约束杂项上下文使用。
- `StudentProfile`
  - 新增 JSONB 字段保存 `signalDecisions`

说明：

- `pending_signals` 可以保存待消费 `BackflowSignal` 的 ID 和必要快照；确认后的回流信号必须有独立持久化落点，不能只存在即将被清空的 `pending_signals` JSON 中。
- `AgentTrace` 是资料摘要、回流信号确认、画像更新等关键 Agent 动作的公开时间线来源；删除材料后的痕迹脱敏也依赖该表。
- `signalDecisions` 是画像版本解释上下文，存入 `StudentProfile` JSONB，不进入学生可见 API 投影。

迁移要求：

- 使用 SQLAlchemy 2.x 类型化写法。
- 新增 Alembic 迁移。
- 生成迁移 SQL 验证。

### 服务层

建议新增服务模块：

- `MaterialLibraryService`
  - 上传、列表、详情元数据、删除。
  - 上传同步执行结构层：input_mode 校验、归一化、截断、最小长度、规则分段、入库。
  - 若本阶段启用 PDF 纯文本抽取，PDF 提取失败不创建任何记录。
  - 删除材料在一个事务内完成：硬删除材料持久数据、清理所有引用该材料的 session 激活状态和会话临时层、脱敏相关 `AgentTrace`、脱敏相关 `BackflowSignal`。
- `MaterialSessionService`
  - 激活、关闭、读取当前投影、切换材料。
  - 激活时校验 material 和 learning session 属于同一学生。
  - 删除当前激活材料后返回 `activeMaterial=null` / `status=no_active_material`。
  - 激活视图只返回 QA 展示窗口：`qaWindow.total` 表示完整 QA 轮数，`qaWindow.recent` 只包含最近 10 轮 answered QA。
  - LLM 问答上下文只使用最近 3 轮 answered QA 做指代消解，不能把完整 QA 历史放进 prompt。
- `MaterialStudyAgentService`
  - 摘要、QA、局部资源内容层调用。
  - 所有 LLM 输出 schema 校验，失败走规则兜底。
- `BackflowSignalService`
  - 候选计数、候选列表、幂等确认、写入 `pending_signals` 和资料研读 Agent 痕迹。
  - confirm 首次成功时同时写 `BackflowSignal` 持久记录；重复 confirm 返回已有记录，不重复写 `pending_signals` 或 `AgentTrace`。

### 结构层规则

- 最小可用文本长度：500 字符。
- 最大处理文本：50000 字符，超出截断并返回 `truncated=true`。
- 分段规则：
  - 按空行初切。
  - 合并短段，目标 800-1200 字符。
  - 不孤立少于 300 字符的短段。
  - 超过 2000 字符按句号、分号或换行切分。
  - `segment_index` 从 0 连续编号，创建后不可变。
- QA 检索策略（v1.0 实际实现 — **不再使用三门禁式拒绝状态**）：
  - 规则检索 `topK=3`，按关键词重叠和长度惩罚计算相关性。
  - **始终尝试回答**：即使检索命中 0 个分段，也不返回 `insufficient_source`，而是降级取材料前 `topK` 个分段（score=0.0）。
  - 所有问题都进入 LLM 内容层；LLM 失败时走规则兜底回答，标记 `answerProvider=rule_fallback`。
  - 不再使用 `material_too_short`、`question_too_broad`、`insufficient_source` 作为主展示门禁。
  - sourceRefs 由结构层根据检索命中分段生成，格式固定为 `material:{material_id}:segment:{segment_index}`；多个分段可返回多条 sourceRef，或使用 `material:{material_id}:segments:{segment_indices}`。
  - sourceRefs 只能引用检索命中的 `segment_index`，不能由 LLM 生成或选择。

### 内容层降级

- 摘要：
  - 成功：`summaryStatus=ready`、`summaryProvider=llm`
  - 失败：前 200 字符规则摘要、`summaryProvider=rule_fallback`
- QA：
  - **所有问题始终进入 LLM 内容层**（无 `insufficient_source` / `question_too_broad` / `material_too_short` 门禁）
  - LLM 成功返回 `answerStatus=answered`、`answerProvider=llm`
  - LLM 失败时返回命中分段摘录，保持 `answerStatus=answered`、`answerProvider=rule_fallback`
  - QA 内容层已接 **LLM text seam**（文本生成），不再复用 profile-analysis 的 JSON seam
- 局部资源：
  - LLM 失败返回 `source_excerpt_card`
  - `localResourceProvider=rule_fallback`
  - 不触发回流候选

### 弱信号消费

节点反馈后的画像更新应在同一事务内完成：

1. 读取 `pending_signals` 快照。
2. 画像分析 Agent 产生 `signalDecisions`。
3. 写 `StudentProfile(vN+1)`。
4. 写画像更新 Agent 痕迹，三段式 `outputSummary`。
5. 清空 `pending_signals`。

任何一步失败都回滚，`pending_signals` 保留待重试。

### 后端测试

优先补以下测试：

- 上传 text 成功并生成稳定分段。
- text 少于 500 字符返回 `MATERIAL_TEXT_TOO_SHORT`。
- 同一学生材料数量达到 50 时返回 `MATERIAL_LIMIT_EXCEEDED`。
- PDF 提取失败返回 `MATERIAL_TEXT_EXTRACTION_FAILED` 且不创建记录；如果本轮不实现 PDF 纯文本抽取，应把该场景从必跑验收中移到可选加分验收。
- 同一学生材料数量达到 50 时拒绝继续上传。
- 跨学生激活材料被拒绝，不能泄漏材料元数据或分段正文。
- 同一文本分段多次结果一致。
- 激活、切换、关闭、删除当前激活材料的状态变化。
- 学生维度删除材料会清理所有引用该材料的 learning sessions，并脱敏相关 `AgentTrace` 和 `BackflowSignal`。
- QA 始终返回 `answered`，验证检索弱命中降级取前段的行为。
- 所有 QA 都写入 QA 历史，最近 3 轮用于指代消解上下文。
- LLM 摘要、QA、局部资源失败的规则兜底。
- 回流候选计数、独立列表、confirm 幂等。
- 节点反馈消费 `pending_signals` 的事务回滚和成功路径。
- `StudentProfile.signalDecisions` 落库但不出现在学生可见 API 投影。

## 前端计划

### 功能结构

当前已实现的功能切片：

```text
frontend/src/pages/MaterialStudyPage.tsx       # 资料研读页入口
frontend/src/components/                        # 已实现组件（名称与实际文件对齐）
  MaterialLibraryPanel.tsx                      # 左侧材料库面板
  MaterialWorkspace.tsx                         # 资料研读工作区（中央+右侧）
  MaterialSummaryPanel.tsx                      # 摘要面板
  MaterialQuestionPanel.tsx                     # QA 面板（共享聊天组件）
  MaterialContentPanel.tsx                      # 局部资源面板（原名 LocalResource）
  BackflowSignalPanel.tsx                       # 回流信号面板
  chat/
    ChatPanelShell.tsx                          # 共享聊天外壳
    ChatBubble.tsx                              # 消息气泡
    ChatComposer.tsx                            # 消息输入框
    InlineCitations.tsx                         # 行内引用渲染
    useCitation.ts                              # 引用交互 hook
```

### React 实现要求（当前已落地）

按 React 最佳实践控制性能和状态边界：

- API 客户端和 UI 组件分离，传输类型来自共享类型定义。
- 进入资料研读页时并行拉取材料列表和 `material-session` 主投影，避免 waterfall。
- 候选信号列表使用独立请求，只在 `candidateSignalCount > 0`、QA、局部资源生成、confirm 后刷新，避免首屏无条件串行拉取候选列表。
- 不在浏览器重建业务状态机；以 `material-session.status`、`summaryStatus`、`answerStatus` 等后端字段驱动 UI。
- 大段材料分段列表使用折叠或轻量分页展示，避免一次渲染过多正文。
- 用 `useMemo` 派生按钮可用性和状态标签，不用 effect 同步派生状态。
- 交互型请求使用明确 loading/error 状态，失败文案转换成学生可理解语言。
- 不新增全局状态管理库。

### UI 行为（当前已落地）

- 材料库：
  - 上传 text。
  - 展示材料元数据、summaryStatus、segmentCount、createdAt。
  - 删除前确认；删除当前激活材料后回到选择态。
- 研读空间：
  - `no_active_material` 显示材料选择和上传入口。
  - `active` 显示摘要、QA（中央区+双气泡消息流）、局部资源、候选信号提示。
  - `candidateSignalCount > 0` 时展示候选提示，点击后拉取候选列表。
- 中央区视觉（当前已实现）：
  - 资料研读中央区与学习页中央区共享同一套聊天组件：
    - `ChatPanelShell` — 聊天外壳（标题栏 + 消息列表 + 输入区）
    - `ChatBubble` — 双气泡消息流（user / assistant 两种角色）
    - `ChatComposer` — 受控输入框（Enter 提交 + 按钮）
  - `ConversationPanel.tsx`（学习页对话区）和 `MaterialQuestionPanel.tsx`（资料研读 QA 区）均导入并使用这三个组件。
  - 引用交互采用 **NotebookLM 式**：
    - 引用来源为当前材料：scroll + 高亮目标分段
    - 引用来源为非当前材料：切换材料 → scroll + 高亮目标分段
  - **第一版不做**：modal、hover preview、drawer、deep link
- 局部资源：
  - LLM 失败时展示来源摘录卡。
  - 明确不展示为主学习包资源。

## 验收脚本

资料研读 1.0 至少保留 8 条回归脚本。PDF 场景只有在本阶段实现 PDF 纯文本抽取时进入必跑脚本；如果本阶段不实现 PDF，则用材料数量上限脚本替代第 2 条，PDF 脚本移入可选加分验收。

1. 文本材料上传成功：结构层同步完成归一化、截断、分段，`summaryStatus=not_generated`。
2. 材料数量上限：第 51 份材料上传返回 `MATERIAL_LIMIT_EXCEEDED`。
3. 激活材料：`material-session.status=active`，返回分段、最近 QA 窗口、`candidateSignalCount`。
4. QA answered（检索命中）：返回 `answerStatus=answered`、结构层 sourceRefs，写 QA 历史。
5. QA answered（弱检索兜底）：检索命中 0 段时降级取前 `topK` 段，仍返回 `answerStatus=answered`，`answerProvider=rule_fallback`。
6. 局部资源 LLM 失败：返回 `source_excerpt_card`，`localResourceProvider=rule_fallback`。
7. 回流信号确认幂等：重复 confirm 不重复写 `pending_signals` 或 Agent 痕迹。
8. 节点反馈消费弱信号：同一事务写画像、写画像更新痕迹、清空 `pending_signals`。

## 实施顺序

1. 后端模型和迁移。
2. 上传结构层和材料库 API。
3. `material-session` 激活、关闭、删除当前激活材料状态。
4. QA 检索门控和 sourceRefs。
5. 摘要、QA、局部资源内容层和规则兜底。
6. 回流候选、confirm 幂等、Agent 痕迹。
7. 节点反馈弱信号消费事务和 `signalDecisions`。
8. 前端第 1 天：资料研读入口、材料库面板、上传、列表、激活、关闭、删除当前激活材料后的选择态。
9. 前端第 2 天：摘要面板、QA 面板、局部资源面板、回流信号面板、候选列表按需刷新和串联状态。
10. 8 条验收脚本和 README 回归说明。

## 验证命令

后端变更完成后：

```bash
cd backend
uv run alembic upgrade head --sql
uv run alembic upgrade head
uv run pytest
```

前端变更完成后：

```bash
cd frontend
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

如果某项命令在当前环境不可用，应在交付说明中写明原因和剩余风险。

## 当前实现状态

### 已实现

- 学生维度材料库：上传 text、列表、详情元数据、删除、50 份上限
- 学习会话维度 material-session：激活、关闭、读取当前状态
- 结构层：文本输入校验、50000 字符上限、500 字符最小门槛、规则分段
- 内容层：摘要、QA（始终尝试回答，无拒绝态门禁）、局部资源
- LLM text seam：所有内容层调用，schema 校验 + 规则兜底
- 回流信号：规则计数、独立列表、幂等 confirm、写入 `pending_signals`
- 节点反馈消费弱信号：同一事务写入画像 + 痕迹 + 清空
- 前端资料研读页：材料库面板、工作区、中央区 QA（共享 ChatPanelShell/ChatBubble/ChatComposer）、NotebookLM 式引用交互
- 后端 + 前端测试均已通过

### 待验收 / 待补

- 材料数量上限跨学生激活拒绝等边界验证的回归覆盖率
- 节点反馈消费弱信号事务在端到端链路中的手工验收
- 剩余 8 条验收脚本的端到端回归执行
