# code_lab 门禁后的演示闭环计划

> **历史状态说明**：本计划描述的 code_lab 单节点演示闭环已全部实现。后续演进将节点推进升级为完整路径节点级闭环（参见 `path-page-node-workspace-impl-plan.md`）。
>
> 本计划保留作为"资源完成/资源反馈/节点反馈/画像更新/`nextAction` 派生"的最初设计契约追溯。其中关于"不新增独立资料研读页"的约定已被后续实现覆盖（当前项目有独立 `MaterialStudyPage`）。
>
> 本计划不做修改以保留最初契约上下文，但不应作为当前验收的唯一依据。

## 目标

在已完成 `code_lab` 最小实现和真实 PostgreSQL + Piston 验收的基础上，把 v0.1 第一条演示闭环推进到“错题卡点解析、节点反馈、画像更新、学习向导下一步”的完整闭环。

本阶段不扩展新的 code_lab 题型，不做完整动态路径规划，也不引入新的主流程状态。

## 当前基线

- 后端已经支持创建演示学习会话、返回固定首个学习包、提交 preorder `code_lab`、轮询任务、读取判题结果。
- 后端已经支持规范化提交快照、代码提交尝试记录、静态预筛选拒绝、Piston 判题、错误模式标签、风格提示标签和最小画像版本更新。
- 前端已经支持创建/查看学习会话、展示学习包、提交 code_lab、轮询判题结果和展示标签。
- `CONTEXT.md` 已确认本阶段边界：`mistake_analysis` 自动生成、`nextAction` 只读派生、资源完成信号、节点反馈门禁、节点完成和不新增主流程状态。

## 领域规则

- code_lab 判题失败且包含错误模式标签时，后端在当前学习包中生成或更新 `mistake_analysis`。
- 同一学习包中只保留一个当前 `mistake_analysis`，多次失败更新已有资源项，不追加多个同类资源项。
- 静态预筛选拒绝和判题基础设施失败不生成 `mistake_analysis`。
- code_lab 判题结果写入 `errorModeStats`、`styleHintStats` 和 `codeAbility`。
- 节点反馈后的画像更新不能重复累计已经由 code_lab 判题写入的错误模式标签或风格提示标签。
- 节点反馈提交成功即当前学习节点完成；重规划判定只影响后续路径。
- 演示闭环完成通过 `nextAction` 派生表达，不新增 `LearningSessionState.COMPLETED`。
- `nextAction` 是只读派生字段，前端不能写入。
- 普通资源完成信号只表达进度，不等同于资源反馈。
- code_lab 的完成事实来自有效判题结果，不能通过普通资源完成接口标记。
- v0.1 的资源反馈随节点反馈一起提交，不提供独立资源反馈入口。
- 提交节点反馈前必须至少存在一次有效 code_lab 判题结果；不要求判题通过、不要求已查看错题卡点解析、不要求所有普通资源完成。

## 推荐实现顺序

### 1. 自动生成或更新 `mistake_analysis`

后端在 code_lab 判题完成后，如果 `passed=false` 且 `errorModeTags` 非空，则在当前学习包中生成或更新 `mistake_analysis` 资源项。

实现要点：

- 在 `submit_code_lab` 的成功判题路径内完成，和判题结果持久化处于同一业务流程。
- 查找当前学习包内是否已有 `type="mistake_analysis"` 的资源项。
- 若不存在，创建新的 `ResourceItem`，位置放在当前学习包资源列表末尾。
- 若已存在，替换其 `content`、`source_refs`、`title` 和完成状态。
- 新生成或更新的 `mistake_analysis` 初始 `completion_status` 应为 `not_started`，确保 `nextAction` 能引导学生查看。
- `sourceRefs` 至少包含 `KB/tree/preorder_recursive` 和命中的错误模式说明节点。
- 内容先使用固定模板生成，不接真实模型调用。

测试重点：

- code_lab 失败后学习包新增 `mistake_analysis`。
- 第二次失败更新同一个 `mistake_analysis`，不新增第二条。
- code_lab 通过不生成 `mistake_analysis`。
- 静态预筛选拒绝不生成 `mistake_analysis`。
- Piston 基础设施失败不生成 `mistake_analysis`。

### 2. 增加 `nextAction` 学习会话投影

`GET /api/v1/learning-sessions/{sessionId}` 和创建学习会话响应都返回只读派生字段 `nextAction`。

v0.1 枚举值：

- `submit_code_lab`
- `review_mistake_analysis`
- `submit_node_feedback`
- `demo_loop_completed`

判定优先级：

1. 当前学习节点已完成：`demo_loop_completed`
2. 当前学习包中存在未完成的 `mistake_analysis`：`review_mistake_analysis`
3. 当前 code_lab 尚无有效判题结果：`submit_code_lab`
4. 已有有效 code_lab 判题结果且节点未反馈：`submit_node_feedback`

实现要点：

- 判定逻辑放在服务层纯函数中，例如 `compute_next_action(db, learning_session)`。
- 不在 HTTP 层散落业务判断。
- 静态预筛选拒绝和判题基础设施失败都不算有效 code_lab 判题结果。
- `nextAction` 是推荐下一步，不等于唯一合法动作。

测试重点：

- 新会话返回 `submit_code_lab`。
- code_lab 失败并生成未完成 `mistake_analysis` 后返回 `review_mistake_analysis`。
- `mistake_analysis` 完成后返回 `submit_node_feedback`。
- code_lab 通过且节点未反馈时返回 `submit_node_feedback`。
- 节点反馈完成后返回 `demo_loop_completed`。

### 3. 增加资源完成动作 API

新增动作端点用于记录普通资源完成信号。

建议 API：

```text
POST /api/v1/learning-sessions/{sessionId}/resources/{resourceItemId}/complete
```

响应：

- 已从未完成变为完成：`200 OK`
- 已经完成时重复调用：`200 OK`
- 资源不属于当前学习包：`409 Conflict`
- 资源是 `code_lab`：`409 Conflict`
- session 不存在：`404 Not Found`

实现要点：

- 只更新 `ResourceItem.completion_status`。
- 不写 `ResourceFeedback`。
- 不更新 `StudentProfile`。
- 不允许通过该端点完成 `code_lab`。
- 完成 `mistake_analysis` 后，学习会话投影中的 `nextAction` 应能推进到 `submit_node_feedback`。

测试重点：

- 普通资源可标记完成。
- `mistake_analysis` 完成后 `nextAction` 改变。
- 重复完成幂等返回成功。
- `code_lab` 不能通过该端点完成。

### 4. 增加节点反馈 API，并打包资源反馈

新增动作端点提交当前学习节点的整体反馈。

建议 API：

```text
POST /api/v1/learning-sessions/{sessionId}/node-feedback
```

请求体建议：

```json
{
  "learningPathNodeId": "uuid",
  "selfAssessedMastery": "needs_more_practice",
  "helpRequest": "want_more_step_by_step",
  "timeSpentSeconds": 900,
  "resourceCompletion": {
    "completedResourceItemIds": ["uuid"]
  },
  "resourceFeedback": [
    {
      "resourceItemId": "uuid",
      "usefulness": "useful",
      "perceivedDifficulty": "just_right",
      "qualityIssues": [],
      "comment": ""
    }
  ]
}
```

实现要点：

- 同一个数据库事务中写入 `NodeFeedback` 和多条 `ResourceFeedback`。
- 校验 `learningPathNodeId` 必须是当前学习包所属节点。
- 校验当前学习包必须至少有一次有效 code_lab 判题结果。
- 有效 code_lab 判题结果指正式 `CodeLabSubmission` 已完成且代表学生代码被成功判题；静态拒绝和判题基础设施失败不满足门禁。
- 不要求 code_lab 通过。
- 不要求 `mistake_analysis` 已完成。
- 不要求所有普通资源完成。
- 提交成功后更新当前 `LearningPathNode.status="completed"`。
- 提交成功后更新当前 `LearningPack.status="completed"`。

测试重点：

- 未提交 code_lab 时提交节点反馈返回 `409`。
- 只有静态拒绝时返回 `409`。
- 只有判题基础设施失败时返回 `409`。
- code_lab 失败但有效判题后可以提交节点反馈。
- code_lab 通过后可以提交节点反馈。
- 节点反馈和多条资源反馈在同一事务中持久化。
- 提交成功后节点和学习包完成。

### 5. 节点反馈后的画像更新和重规划判定

节点反馈提交后创建新的 `StudentProfile` 版本，但只消费节点反馈画像证据，不重复累计 code_lab 标签。

实现要点：

- 从当前最新画像复制基础字段。
- 保持 `errorModeStats` 和 `styleHintStats` 不变。
- 保持或温和调整 `codeAbility`，但不重复增加 code_lab evidenceCount。
- 根据 `selfAssessedMastery`、`helpRequest`、`resourceCompletion` 更新 `pathPlanningHints`。
- v0.1 可先实现固定重规划判定：
  - 学生表示仍需练习或需要帮助时，`needsReplan=true`
  - 否则 `needsReplan=false`
- v0.1 如果没有后续节点，不生成伪造学习包；通过 `nextAction="demo_loop_completed"` 表达演示闭环完成。

测试重点：

- 节点反馈后创建新画像版本。
- 新画像版本不重复累计 code_lab 错误模式标签。
- 新画像版本可记录自评和求助意图相关的 `pathPlanningHints`。
- 提交节点反馈后 `nextAction` 为 `demo_loop_completed`。

## 前端改造

前端应继续围绕学习向导展示后端投影，不在浏览器里另造业务状态机。

### 学习页

- 展示 `nextAction` 对应的主按钮或提示。
- 当 `nextAction="submit_code_lab"` 时，引导提交 code_lab。
- 当 `nextAction="review_mistake_analysis"` 时，突出展示 `mistake_analysis` 并提供“已查看”动作。
- 当 `nextAction="submit_node_feedback"` 时，展示节点反馈表单。
- 当 `nextAction="demo_loop_completed"` 时，展示本轮演示闭环完成和最新画像摘要。

### 资源展示

- 普通资源显示“标记完成”动作。
- `mistake_analysis` 显示错因、建议和来源引用。
- `code_lab` 不显示普通资源完成动作。

### 节点反馈表单

- 收集自评掌握度、是否需要更多帮助、耗时和资源反馈。
- 资源反馈随节点反馈提交，不单独调用资源反馈端点。
- 提交成功后重新拉取学习会话投影。

## API 契约变化

需要更新或补充后端响应与前端类型：

- `LearningSessionView.nextAction`
- `LearningResourceItem.type="mistake_analysis"` 的展示字段
- 资源完成动作响应
- 节点反馈请求/响应
- 资源反馈嵌套请求结构

如果 OpenAPI schema 作为契约源头，后端 Pydantic 模型应先表达清楚，再同步前端类型。

## 验证清单

后端：

```text
uv run pytest
uv run alembic upgrade head --sql
```

前端：

```text
pnpm typecheck
pnpm lint
pnpm test
pnpm build
```

真实链路验收：

1. 创建演示学习会话，`nextAction=submit_code_lab`。
2. 提交错误 code_lab，得到失败判题结果。
3. 当前学习包出现 `mistake_analysis`，`nextAction=review_mistake_analysis`。
4. 标记 `mistake_analysis` 完成，`nextAction=submit_node_feedback`。
5. 提交节点反馈和资源反馈。
6. 当前节点和学习包完成，画像创建新版本，`nextAction=demo_loop_completed`。
7. 确认错误模式统计未因节点反馈重复累计。
8. 再跑一次 code_lab 通过路径，确认不生成 `mistake_analysis`，可直接进入节点反馈。

## 暂不做

- 不接真实 LLM 生成错题卡点解析。
- 不新增 `LearningSessionState.COMPLETED`。
- 不做多节点完整路径推进。
- 不做独立资源反馈端点。
- 不做资料研读页面。（**已在后续迭代中实现**——当前项目有独立资料研读页，用于上传材料、QA 和局部资源生成。）
- 不新增后台 worker 或队列。
- 不新增新的 code_lab 题型。

## 完成标准

- 第一个学习节点可以从 code_lab 提交推进到错题卡点解析、节点反馈和画像更新。
- `nextAction` 能稳定表达学习向导下一步。
- 资源完成、资源反馈、节点反馈和画像更新职责不交叉。
- 节点反馈不能绕过 code_lab 门禁。
- 演示闭环完成不扩大主流程状态集合。
- 后端、前端检查通过，并完成真实 PostgreSQL + Piston 链路验收。
