# 路径页与节点学习工作区实施计划

> **状态**: 已完成（2026-06-22 评估）。前端路由收口（路径页拥有 pre-path 状态）、学习页由路径节点打开（`open_node` 懒生成学习包）、路径节点练习和达标门禁已实现。`PathPage`、`PathNodeLearningPage`、`PathNodePracticePage` 均已落地。资料研读视觉复用（`ChatPanelShell`/`ChatBubble`/`ChatComposer` 共享）已在学习页和资料研读页之间落地。
>
> 本计划仍作为节点推进模型和 API 契约的主要事实源。

## 背景

本计划用于收口 1.0 前后端联调后确认的页面职责和节点推进模型。

当前问题：

- 起始页被当成长期顶层页面展示，但它只应该在首次进入或无身份时出现。
- 学习页被当成顶层导航页展示，但学习页应该由路径页中某个节点打开。
- 建档向导和快速诊断被挂在 `routes.learn` 分支下，本质上把路径构建前置状态塞进了学习页。
- 路径页当前更像会话摘要和学习包摘要，不是个性化学习路径地图。
- 节点练习、分数门禁、节点解锁和重规划需要从旧的 code_lab 单节点演示闭环升级为路径节点级闭环。

本计划以 `CONTEXT.md`、`docs/adr/0018-account-user-shared-id-student.md`、`docs/adr/0019-path-page-owns-prepath-states.md` 为事实源，并取代 `docs/plan/learn-practice-route-and-feedback-modal-plan.md` 中关于 `#/learn` 顶层学习路由的部分。节点反馈弹窗作为可选能力保留，但不再是主 `nextAction`。

## 目标

1. 顶层长期页面只保留路径页、用户 Profile 页、资料研读页。
2. 起始页只作为无身份入口状态；用户创建或恢复后统一进入路径页。
3. 路径页内部根据学生状态渲染建档向导、快速诊断或路径地图。
4. 学习页和练习页成为路径页的节点子路由：

```text
#/path
#/path/{node_id}
#/path/{node_id}/practice
```

5. 后端以路径节点为中心提供打开节点、练习提交、练习轮询、节点状态投影和主线下一步动作。
6. 前端只消费后端投影：`nextAction`、`nextActionTargetNodeId`、`capabilities`、`pathNodes[].status`、`pathNodes[].accessible`、`pathNodes[].track`、`pathNodes[].bestScore`。
7. 路径页只展示地图和主推进入口，不展示成绩单细节；分数明细留在节点练习页。

## 非目标

- 不新增顶层学习页。
- 不新增顶层练习页。
- 不把资料研读并入路径页；资料研读仍是独立辅助入口。
- 不让前端计算 60 分门禁、节点解锁、推荐节点或重规划。
- 不把节点反馈作为主线推进动作。
- 不在前端持久化路径状态或自行重建业务状态机。
- 不把 `track` 单独持久化为数据库事实源；`track` 是 `completion_mode` 的 API 投影。

## 页面和身份边界

1.0 中用户和学生是 1:1 且共享同一对外 ID。

- 用户是账号层入口：`/users/{id}`，用于身份恢复、姓名和 PIN 管理。
- 学生是学习层容器：`/students/{id}`，用于画像、路径、学习会话、资料库。
- 创建用户时，同一事务创建同 ID 的学生。
- 身份创建或恢复后，前端落点统一为 `#/path`。
- 用户 Profile 页是设置页，不是身份流程结束后的默认落点。

顶层导航：

```text
路径页      #/path
用户页      #/user
资料研读页  #/material-study
```

起始入口：

- 无当前用户/学生身份时显示起始入口。
- 创建或恢复身份成功后跳转 `#/path`。
- 起始入口不作为主导航项展示。

## 路径页状态机

路径页根据学生和学习会话投影决定内部状态：

```text
没有学生画像  -> 渲染建档向导
有画像无诊断  -> 渲染快速诊断
画像诊断齐全  -> 渲染路径地图
```

前端改造口径：

- 删除 `App.tsx` 中 `routes.learn` 对 `submit_profiling` 和 `submit_diagnosis` 的分支。
- 将 `ProfilingWizard` 和 `DiagnosisPage` 作为 `PathPage` 内部状态渲染。
- `PathPage` 始终是身份流程落点。
- `PathPage` 不展示学习包成绩单式摘要，只展示路径地图、主按钮、当前推荐节点和必要的路径依据。

## 路由设计

```text
#/path
  路径页；内部承载建档、诊断、路径地图

#/path/{node_id}
  节点学习页；展示系统提供的学习包、对话学习区、练习入口和可选节点反馈入口

#/path/{node_id}/practice
  节点练习页；展示练习项、提交状态、轮询结果、分数明细和重试入口
```

路由语义：

- 浏览器后退从节点学习页或练习页回到路径页。
- 刷新 `#/path/{node_id}` 后仍定位到当前节点。
- `#/path/{node_id}` 导航时必须调用节点打开动作。
- `#/path/{node_id}/practice` 是节点学习页的子工作区，不是独立顶层页。

## API 契约

### 错误响应

所有新增接口继续使用统一三字段错误信封：

```json
{
  "error": "PATH_NODE_NOT_FOUND",
  "message": "学习节点不存在。",
  "details": {
    "nodeId": "node_unknown"
  }
}
```

新增或复用稳定错误码：

| HTTP | error | 触发条件 |
| --- | --- | --- |
| 404 | `LEARNING_SESSION_NOT_FOUND` | `session_id` 不存在 |
| 404 | `PATH_NODE_NOT_FOUND` | `node_id` 不存在，或不属于当前会话路径 |
| 404 | `PRACTICE_SUBMISSION_NOT_FOUND` | `submission_id` 不存在，或不属于当前节点 |
| 409 | `PATH_NODE_LOCKED` | 尝试打开 locked 节点 |
| 422 | `PRACTICE_SUBMISSION_VALIDATION_FAILED` | 练习提交结构不合法、缺失必答项或包含多余项 |
| 422 | `PRACTICE_ITEM_TYPE_MISMATCH` | 请求中的 `itemId` 与课程事实源中的 `type` 不一致 |

### 学习会话投影

扩展 `GET /api/v1/learning-sessions/{session_id}` 或等价会话投影：

```json
{
  "nextAction": "open_next_node",
  "nextActionTargetNodeId": "node_03_stack",
  "capabilities": {
    "node_feedback_available": true
  },
  "pathNodes": [
    {
      "id": "node_01_array",
      "title": "数组",
      "status": "completed",
      "accessible": true,
      "track": "mainline",
      "bestScore": 92
    },
    {
      "id": "node_02_linked_list",
      "title": "链表",
      "status": "completed",
      "accessible": true,
      "track": "review_backfill",
      "bestScore": 78
    },
    {
      "id": "node_03_stack",
      "title": "栈",
      "status": "in_progress",
      "accessible": true,
      "track": "mainline",
      "bestScore": 45
    },
    {
      "id": "node_04_queue",
      "title": "队列",
      "status": "locked",
      "accessible": false,
      "track": "mainline",
      "bestScore": null
    }
  ]
}
```

字段规则：

- `nextAction` 只表达主线学习推进。
- `nextActionTargetNodeId` 只在 `open_learning_node` 或 `open_next_node` 时有值，其他动作返回 `null`。
- `capabilities.node_feedback_available` 只控制学习页是否展示可选反馈入口。
- `pathNodes[].accessible` 由后端计算，前端不能从 `status` 推断。
- `pathNodes[].track` 从 `completion_mode` 映射得到，前端不能读取或模拟内部字段。
- `pathNodes[].bestScore` 是后端维护的节点最佳有效练习分；未开始、未提交有效练习或 locked 节点返回 `null`。

### 主 nextAction 枚举

```text
submit_profiling
submit_diagnosis
open_learning_node
continue_node_practice
review_practice_feedback
open_next_node
path_completed
```

清理项：

- 移除主流程中的 `submit_node_feedback`。
- 旧演示闭环中的 `submit_code_lab`、`review_mistake_analysis`、`demo_loop_completed` 需要迁移到节点练习语义。
- 错题解析或练习反馈不再控制会话顶层页面，只作为节点练习页内部状态展示。

### 节点状态

稳定状态枚举：

```text
locked
available
in_progress
completed
skipped
```

访问规则：

| status | accessible | 点击行为 |
| --- | --- | --- |
| locked | false | 不可点击 |
| available | true | 正常进入学习 |
| in_progress | true | 继续学习 |
| completed | true | 回顾 |
| skipped | true | 自愿回顾补完 |

不变式：

- `completed` 不可逆，重练低分不降级，重规划不改写已完成节点。
- 重规划只能把未完成节点改为 `skipped`。
- `skipped` 节点仍可打开、练习和达标完成，但不成为主线推荐目标。
- 回顾补完不改变路径排序，不连锁改变其他节点的 `locked` 或 `available` 状态。

### 打开节点

```http
POST /api/v1/learning-sessions/{session_id}/path-nodes/{node_id}/open
```

行为：

| 当前状态 | 结果 |
| --- | --- |
| available | 200，状态改为 `in_progress`，`completion_mode` 保持 `mainline` |
| in_progress | 200，幂等返回当前状态，不改变 `completion_mode` |
| completed | 200，允许回顾，不改变状态或 `completion_mode` |
| skipped | 200，状态改为 `in_progress`，无条件写 `completion_mode="review_backfill"` |
| locked | 409 `PATH_NODE_LOCKED` |

错误场景：

- `session_id` 不存在：404 `LEARNING_SESSION_NOT_FOUND`。
- `node_id` 不存在，或节点不属于当前会话路径：404 `PATH_NODE_NOT_FOUND`。

成功响应：

```json
{
  "node": {
    "id": "node_03_stack",
    "title": "栈",
    "module": "stack_queue",
    "status": "in_progress",
    "accessible": true,
    "track": "mainline",
    "bestScore": 45
  },
  "session": {
    "sessionId": "session_01",
    "nextAction": "continue_node_practice",
    "nextActionTargetNodeId": "node_03_stack",
    "capabilities": {
      "node_feedback_available": false
    },
    "pathNodes": []
  }
}
```

说明：

- 打开节点是显式 POST，不把写副作用放进 GET。
- 前端导航到 `#/path/{node_id}` 时调用。
- `skipped -> in_progress` 是进入回顾补完模式的唯一入口。
- open 响应必须包含最新会话投影，前端不需要为了刷新 `nextAction` 再额外调用一次会话 GET。

### 节点学习页投影

建议新增或扩展：

```http
GET /api/v1/learning-sessions/{session_id}/path-nodes/{node_id}/workspace
```

响应内容：

- 节点摘要。
- 当前节点学习包资源。
- 对话学习区上下文。
- 练习入口状态。
- 可选节点反馈能力。

学习页和资料研读页可以复用同一套工作区视觉样式，但数据来源不同：

- 学习页资料由系统学习包提供。
- 资料研读页资料由学生上传材料库提供。

### 节点练习配置

课程事实源路径：

```text
nodes/{node_id}/practice.yaml
```

示例：

```yaml
knowledge_node_id: stack_queue.stack_basic
practice_items:
  - id: quiz_01
    type: practice_quiz
    max_score: 30
    questions: []
  - id: code_01
    type: code_case
    max_score: 30
    stub: ""
  - id: lab_01
    type: code_lab
    max_score: 40
    spec: {}
```

加载规则：

- 后端启动时静态加载课程事实源。
- `knowledge_node_id` 是课程事实源知识节点 ID，不是运行时 `learning_path_nodes.id`。
- 学习路径节点通过 `learning_path_nodes.knowledge_node_refs` 匹配 `knowledge_node_id`，从而找到对应 practice 配置。
- 不只依赖文件路径约定；文件路径用于组织，`knowledge_node_id` 用于显式绑定和启动期校验。
- 每个节点的 `practice_items[].max_score` 总和必须为 100。
- 缺失、重复 ID、未知类型或权重不等于 100 时启动失败。
- 前端不写死权重或门禁分数。

### 节点练习提交

```http
POST /api/v1/learning-sessions/{session_id}/path-nodes/{node_id}/practice-submissions
GET  /api/v1/learning-sessions/{session_id}/path-nodes/{node_id}/practice-submissions
GET  /api/v1/learning-sessions/{session_id}/path-nodes/{node_id}/practice-submissions/{submission_id}
```

POST 请求体：

```json
{
  "items": [
    {
      "itemId": "quiz_01",
      "type": "practice_quiz",
      "answers": [
        { "questionId": "q1", "answer": "B" }
      ]
    },
    {
      "itemId": "code_01",
      "type": "code_case",
      "code": "def push(stack, value):\n    stack.append(value)\n    return stack"
    },
    {
      "itemId": "lab_01",
      "type": "code_lab",
      "code": "def is_valid_parentheses(s):\n    ..."
    }
  ]
}
```

提交校验：

- `items[].itemId` 必须存在于当前节点 practice 配置中。
- `items[].type` 必须与课程事实源中该 `itemId` 的 `type` 一致。
- 多余 `itemId` 返回 422 `PRACTICE_SUBMISSION_VALIDATION_FAILED`。
- 缺失必交 `itemId` 返回 422 `PRACTICE_SUBMISSION_VALIDATION_FAILED`，`details.missingItemIds` 给出缺失项。
- `itemId` 与 `type` 不匹配返回 422 `PRACTICE_ITEM_TYPE_MISMATCH`。
- quiz 的 `answers`、code_case/code_lab 的 `code` 必须使用 Pydantic schema 在 route 层完成结构校验，service 层再做课程事实源一致性校验。

集合查询：

```http
GET /api/v1/learning-sessions/{session_id}/path-nodes/{node_id}/practice-submissions?page=1&page_size=10
```

分页规则：

- `page` 默认 1，最小 1。
- `page_size` 默认 10，范围 1-50。
- 按 `createdAt` 倒序返回。

集合响应：

```json
{
  "items": [
    {
      "submissionId": "sub_42",
      "status": "completed",
      "totalScore": 85,
      "createdAt": "2026-06-09T10:00:00Z"
    }
  ],
  "total": 23,
  "page": 1,
  "pageSize": 10,
  "pages": 3
}
```

状态机：

```text
running
completed
failed
```

提交行为：

- 只包含 quiz 和 code_case 的提交可以同步返回 `completed`。
- 包含 code_lab 的提交返回 `running`，前端轮询 submission 状态。
- `completed` 返回 `total_score` 和 `breakdown`。
- `failed` 表示判题基础设施失败，不含分数。

响应示例：

```json
{
  "submissionId": "sub_42",
  "status": "completed",
  "totalScore": 85,
  "breakdown": [
    { "itemId": "quiz_01", "type": "practice_quiz", "score": 25, "maxScore": 30 },
    { "itemId": "code_01", "type": "code_case", "score": 30, "maxScore": 30 },
    { "itemId": "lab_01", "type": "code_lab", "score": 30, "maxScore": 40 }
  ],
  "nextAction": "open_next_node",
  "nextActionTargetNodeId": "node_04_queue",
  "session": {
    "sessionId": "session_01",
    "nextAction": "open_next_node",
    "nextActionTargetNodeId": "node_04_queue",
    "pathNodes": []
  }
}
```

门禁规则：

- 总分达到后端配置的门禁分数时，节点进入 `completed`。
- 当前 1.0 门禁为 60 分，但前端不能写死这个数。
- 已完成节点后续低分重练不降级。
- 后端保存每次 attempt，并维护有效最佳成绩。

## completion_mode 与 track

持久字段：

```text
learning_path_nodes.completion_mode
```

取值：

```text
mainline
review_backfill
```

生命周期：

```text
节点创建                          -> completion_mode = mainline
available -> in_progress          -> 不改变 completion_mode
in_progress -> skipped            -> 重规划只改 status，不碰 completion_mode
skipped -> in_progress            -> open 覆盖 completion_mode = review_backfill
in_progress -> completed          -> 按 completion_mode 决定达标副作用
completed 回顾                    -> 不改变 completion_mode
```

API 展示字段：

```text
pathNodes[].track
```

映射：

```text
completion_mode=mainline         -> track=mainline
completion_mode=review_backfill  -> track=review_backfill
```

实现约束：

- `track` 不能作为独立数据库列。
- 当前代码若已有 `learning_path_nodes.track`，实施时应通过迁移和模型调整移除，或至少停止作为事实源读取；最终契约以 `completion_mode` 为唯一持久事实源。
- 运行时若读到空 `completion_mode`，按 `mainline` 处理并记录数据修复 warning。
- 迁移新增或修正 `completion_mode` 时回填历史 `pending`、`available`、`in_progress` 为 `mainline`。
- 数据库约束和代码枚举必须保持一致。

## 达标副作用

练习提交达标后，后端读取 `completion_mode` 分支处理：

| 副作用 | mainline 达标 | review_backfill 达标 |
| --- | --- | --- |
| 写入画像证据 | 是 | 是 |
| 消费待消费弱信号 | 是 | 否 |
| 触发重规划 | 是 | 否 |
| 更新节点状态 | completed | completed |
| 更新主线推荐 | 是 | 否 |

原则：

- 回顾补完只写证据，不改变方向。
- 主线节奏由 `nextActionTargetNodeId` 推进。
- 回顾补完低分时，重试和解析留在当前节点练习页；会话级 `nextAction` 仍指向主线第一个未完成节点。

## 后端实施计划

### 阶段 1：模型和迁移

1. 收口 `LearningPathNodeStatus` 枚举为 `locked | available | in_progress | completed | skipped`。
2. 保留或新增 `LearningPathNodeCompletionMode` 枚举。
3. 移除 `LearningPathNodeTrack` 的持久列使用，改为序列化派生字段。
4. 新增或修正 Alembic 迁移：
   - `completion_mode` 非空，默认 `mainline`。
   - check constraint 只允许 `mainline` 和 `review_backfill`。
   - 新增 `best_score` nullable integer，用于缓存节点最佳有效练习分，避免路径页每次读取都扫提交表。
   - 历史 `pending` 状态不能一刀切。迁移脚本需要 JOIN `learning_packs`：已有学习包或当前会话指向该节点学习包的 `pending` 节点映射为 `in_progress`；没有进入证据的 `pending` 节点映射为 `available`；已有完成证据的节点保持或映射为 `completed`。
   - 历史 `pending`、`available`、`in_progress` 节点回填 `completion_mode=mainline`。
   - `best_score` 可从历史有效 code_lab/code practice 结果尽力回填；无法可靠回填时保持 `null`。
5. `track` 数据库列分两步处理：
   - 第一步改代码：任何 route/service/schema/test 都停止读取持久 `track`，统一从 `completion_mode` 派生 API 字段。
   - 第二步迁移：确认无生产查询和测试断言依赖后删除 `learning_path_nodes.track` 列及对应 check constraint。
6. 增加枚举一致性测试，确保数据库约束和代码枚举一致。

### 阶段 2：路径节点投影

1. 扩展学习会话 view schema：
   - `nextActionTargetNodeId`
   - `capabilities`
   - `pathNodes`
2. `pathNodes` 每项包含：
   - `id`
   - `title`
   - `module`
   - `status`
   - `accessible`
   - `track`
   - `bestScore`
   - 可选 `position`、`rationale`
3. `bestScore` 优先读取 `learning_path_nodes.best_score` 缓存列；提交完成时同步维护该列。
4. 后端集中计算 `accessible`，前端不推断。
5. 后端集中计算主线目标节点，跳过 `review_backfill` 节点和 `skipped` 推荐。
6. schema 使用 Pydantic response model 明确类型；不要从 SQLAlchemy 模型直接 dict 透传。

### 阶段 3：nextAction 重写

1. 将主 `nextAction` 改为学习推进枚举。
2. `submit_profiling`：无画像。
3. `submit_diagnosis`：有画像无诊断。
4. `open_learning_node`：路径就绪且有可进入的主线节点。
5. `continue_node_practice`：当前主线节点练习未达标，可重试。
6. `review_practice_feedback`：当前主线节点未达标且推荐解析已生成。
7. `open_next_node`：当前主线节点已达标且存在下一主线节点。
8. `path_completed`：主线节点全部达标。
9. 节点反馈只通过 `capabilities.node_feedback_available` 暴露。

### 阶段 4：节点打开动作

1. 新增 route：

```http
POST /api/v1/learning-sessions/{session_id}/path-nodes/{node_id}/open
```

2. service 层实现状态表：
   - `available -> in_progress`
   - `skipped -> in_progress + completion_mode=review_backfill`
   - `in_progress` 幂等
   - `completed` 回顾
   - `locked` 返回 409
3. `session_id` 不存在返回 404 `LEARNING_SESSION_NOT_FOUND`。
4. `node_id` 不存在或不属于当前会话路径返回 404 `PATH_NODE_NOT_FOUND`。
5. 返回 `{ node, session }`，其中 `session` 是打开动作后的完整会话投影。
6. route 层只做依赖注入和 Pydantic schema，状态转换放 service 层，错误由 API 层统一映射到错误信封。
7. 增加并发幂等测试。

### 阶段 5：课程事实源 practice.yaml

1. 定义 `PracticeItem` schema。
2. practice 配置顶层必须包含 `knowledge_node_id`，该 ID 来自课程事实源知识节点，不是运行时学习路径节点 ID。
3. 在课程事实源加载器中加载 `nodes/{knowledge_node_id}/practice.yaml`，并校验文件路径和顶层 `knowledge_node_id` 一致。
4. 学习路径节点通过 `knowledge_node_refs` 解析到 practice 配置；多引用时按路径规划规则选择主知识节点，无法唯一匹配时后端返回配置错误，不让前端兜底。
5. 启动期校验权重总和、ID 唯一、类型合法。
6. 为现有 demo 节点补齐最小 practice 配置。
7. 单元测试覆盖合法配置和失败配置。

### 阶段 6：practice-submissions

1. 新增练习提交模型，建议字段：
   - `learning_session_id`
   - `learning_path_node_id`
   - `status`
   - `total_score`
   - `breakdown`
   - `submitted_payload`
   - `task_id`
   - `created_at / updated_at`
2. `breakdown` 和 `submitted_payload` 均使用 JSONB，不为 1.0 建子表；它们是一次提交的评分快照和审计快照。
3. POST 使用 Pydantic discriminated union 或等价受控 schema 校验 `practice_quiz`、`code_case`、`code_lab` 三类 item。
4. service 层校验 `itemId` 存在、`type` 匹配、缺失/多余 item 的 422 错误细节。
5. 同步评分 quiz/code_case。
6. code_lab 走现有异步判题基础设施。
7. GET 集合端点支持 `page` 和 `page_size`，返回分页 envelope。
8. GET 单条 submission 统一返回 `running/completed/failed`。
9. 达标后更新节点状态和 `best_score`，派生新的会话投影。

### 阶段 7：达标副作用和重规划边界

1. 主线达标：
   - 写练习证据。
   - 消费待消费弱信号。
   - 可触发重规划。
   - 解锁或推荐下一个主线节点。
2. 回顾补完达标：
   - 写练习证据。
   - 不消费弱信号。
   - 不触发重规划。
   - 不改变主线推荐目标。
3. 已完成节点重练：
   - 保存 attempt。
   - 可更新最佳分。
   - 不降级、不重锁。
4. 重规划时弱信号废弃：
   - 在同一事务中把被当前重规划消费但未采用的弱信号标记为 `discarded=true`。
   - 写入 `discarded_reason`，例如 `replanned_mainline_after_practice`。
   - 被废弃弱信号不进入后续主线节点的待消费集合。
   - 学生从 `skipped` 节点回顾补完时，不恢复已废弃弱信号。
   - 废弃行为写入 Agent 协作痕迹，便于路径页解释重规划依据。

## 前端实施计划

### 阶段 1：路由收口

1. 移除顶层 `routes.learn` 和 `routes.learnPractice` 的长期入口。
2. 新增动态 hash 解析：

```ts
type Route =
  | { name: 'start' }
  | { name: 'path' }
  | { name: 'pathNode'; nodeId: string }
  | { name: 'pathNodePractice'; nodeId: string }
  | { name: 'user' }
  | { name: 'materialStudy' };
```

3. `normalizeHashRoute` 支持 `/path/:nodeId` 和 `/path/:nodeId/practice`，匹配优先级必须是：
   - 精确匹配 `/path`
   - 正则匹配 `^/path/([^/]+)/practice$`
   - 正则匹配 `^/path/([^/]+)$`
   - 其他静态路由
   - 未匹配回退起始入口或路径页
4. `nodeId` 只允许单段 URL path segment；前端使用 `decodeURIComponent` 后传给 API，生成链接时使用 `encodeURIComponent`。
5. 本阶段采用 App 级平级路由实现，保持现有 `renderRoute` 模式简单稳定；进入节点页时 `PathPage` 会卸载，1.0 暂不做滚动位置恢复或地图展开状态保留。
6. 顶部导航只显示路径、用户、资料研读。
7. 无身份时显示起始入口；身份成功后跳转 `/path`。
8. 学习会话投影是 App 层 `useState` 的单事实源；子页面只通过 `onSessionUpdated(session)` 回传后端最新投影。1.0 不处理多 tab 或多窗口同步。

### 阶段 2：PathPage 内部状态

1. `PathPage` 接收学习会话投影和更新回调。
2. `nextAction=submit_profiling` 时渲染 `ProfilingWizard`。
3. `nextAction=submit_diagnosis` 时渲染 `DiagnosisPage`。
4. 其他主线动作渲染路径地图。
5. 主按钮根据 `nextActionTargetNodeId` 导航到 `/path/{nodeId}`。
6. 地图遍历 `pathNodes`，只让 `accessible=true` 的节点可点击。

### 阶段 3：路径地图视觉

1. 按状态区分：
   - locked：不可点击。
   - available：可开始。
   - in_progress：当前学习中。
   - completed：绿色完成态。
   - skipped：灰显但可点。
2. `track=review_backfill` 时展示小标签“回顾补完”。
3. `track=review_backfill` 不渲染推荐箭头，不计入主线进度。
4. 路径页不展示练习成绩明细。
5. 1.0 地图形态采用垂直节点列表 + 连接线：
   - 每个节点是一个独立行，左侧为状态圆点和连接线，右侧为标题、模块、状态标签、`bestScore` 摘要。
   - 7 个以内节点不做虚拟列表。
   - completed 显示完成标识和最佳分摘要；available/in_progress 显示进入按钮；locked 显示锁定原因占位；skipped 显示灰色“已跳过，可回顾”语义。
6. `bestScore` 只展示简短摘要，例如“最佳 85”；不展示 breakdown。

### 阶段 4：节点学习页

1. `PathNodeLearningPage` 进入时调用 open endpoint。
2. open 调用放在 `useEffect` 中；由于 React 18 StrictMode 开发环境可能执行两次 effect，后端 open 必须幂等。前端可用 `useRef` 对同一个 `sessionId + nodeId` 做本地入口守卫，减少开发环境重复请求。
3. open 成功后用响应中的 `session` 调用 `onSessionUpdated`。
4. 读取节点 workspace 投影。
5. 复用现有 `LearningWorkspace` 的三栏结构：
   - 学习包资源区。
   - 对话学习区。
   - 练习入口和可选反馈入口。
6. 移动端 `<768px` 时三栏降级为单列；优先使用 tabs 或 accordion 在学习包、对话、练习入口之间切换，避免横向滚动。
7. “进入练习”按钮导航到 `/path/{nodeId}/practice`。
8. `capabilities.node_feedback_available=true` 时显示反馈弹窗入口。
9. open 返回 404 `PATH_NODE_NOT_FOUND` 时展示错误状态和“返回路径页”按钮。
10. open 返回 409 `PATH_NODE_LOCKED` 时展示“此节点当前不可访问”错误状态和“返回路径页”按钮；正常路径地图点击不应触发此分支，但旧书签或手动 URL 需要兜底。

### 阶段 5：节点练习页

1. 根据后端 practice workspace 渲染练习项。
2. 提交后根据 submission `status` 决定：
   - `running`：轮询。
   - `completed`：展示总分和 breakdown。
   - `failed`：展示基础设施失败提示和重试。
3. 不在前端判断是否解锁下一节点。
4. 提交完成后刷新学习会话投影。
5. 主按钮继续使用后端 `nextAction` 和 `nextActionTargetNodeId`。
6. 轮询策略：
   - 默认间隔 2 秒。
   - 最多 30 次，总时长约 60 秒。
   - 单次网络错误不立即失败，最多连续 3 次错误后展示网络异常状态。
   - 不做动态退避；1.0 使用前端常量集中定义。
   - 组件卸载时清理 timer，避免离开页面后继续更新状态。
7. practice submission 返回 `session` 时直接调用 `onSessionUpdated`；如果只返回 submission 详情，则练习页调用会话 GET 刷新一次，再回传 App 层。
8. 手动 URL 进入不存在节点练习页时展示 404 错误状态；locked 节点触发 409 时展示不可访问状态。

### 阶段 6：资料研读视觉复用

1. 学习页和资料研读页可以共享工作区布局组件。
2. 数据边界保持分离：
   - 学习页使用系统学习包和节点 workspace。
   - 资料研读页使用学生上传材料和 material-session。
3. 不把资料研读材料混入主学习包 RAG。

## 测试计划

### 后端测试

- 创建用户时同事务创建同 ID 学生。
- 用户创建后返回路径落点所需投影。
- 无画像会话 `nextAction=submit_profiling`。
- 建档后 `nextAction=submit_diagnosis`。
- 诊断后返回 `pathNodes`、`bestScore`、`track`、`accessible` 和目标节点。
- `available -> open -> in_progress`。
- `skipped -> open -> in_progress + completion_mode=review_backfill`。
- `completed -> open` 幂等回顾。
- 不存在的 `session_id` 打开节点返回 404 `LEARNING_SESSION_NOT_FOUND`。
- 不存在或不属于当前会话路径的 `node_id` 返回 404 `PATH_NODE_NOT_FOUND`。
- `locked -> open` 返回 409 `PATH_NODE_LOCKED`。
- open 成功响应包含 `{ node, session }`，且 `session.nextAction` 已刷新。
- practice 配置权重总和不为 100 时启动期校验失败。
- practice 配置文件路径和顶层 `knowledge_node_id` 不一致时启动期校验失败。
- 练习提交缺失必交 item 返回 422 `PRACTICE_SUBMISSION_VALIDATION_FAILED`。
- 练习提交包含多余 item 返回 422 `PRACTICE_SUBMISSION_VALIDATION_FAILED`。
- 练习提交 item type 不匹配返回 422 `PRACTICE_ITEM_TYPE_MISMATCH`。
- practice-submissions 集合端点按 `page/page_size` 返回分页 envelope。
- 同步练习提交返回 `completed + total_score + breakdown`。
- 异步 code_lab 练习提交返回 `running` 并可轮询到 `completed`。
- 达标分数完成节点并推荐下一节点。
- 达标后更新 `learning_path_nodes.best_score`。
- 已 completed 节点低分重练不降级。
- review_backfill 达标只写画像证据，不消费弱信号，不触发重规划。
- 主线重规划时废弃未采用弱信号，并且回顾补完不会恢复已废弃弱信号。
- `track` 从 `completion_mode` 派生，不读取数据库 `track` 列。
- 迁移枚举一致性测试覆盖 `status` 和 `completion_mode` 的数据库约束。

### 前端测试

- 顶部导航不出现起始页和学习页。
- 创建或恢复身份后跳转 `#/path`。
- 动态路由优先匹配 `/path/:nodeId/practice`，再匹配 `/path/:nodeId`。
- `#/path` 在 `submit_profiling` 渲染建档向导。
- `#/path` 在 `submit_diagnosis` 渲染快速诊断。
- 路径就绪后渲染路径地图。
- 主按钮使用 `nextActionTargetNodeId` 导航。
- `accessible=false` 节点不可点击。
- `skipped + accessible=true` 节点可点击且灰显。
- 路径地图以垂直节点列表展示状态、track 标签和 bestScore 摘要。
- `/path/{nodeId}` 进入时调用 open endpoint。
- StrictMode 下 open 双 effect 不导致前端状态错误。
- open 返回 404/409 时展示错误状态和返回路径页按钮。
- `/path/{nodeId}/practice` 提交后展示分数明细。
- submission `running` 时轮询，`failed` 时不展示分数。
- 轮询超过 30 次或连续 3 次网络错误时展示对应提示，并在组件卸载时停止轮询。
- `track=review_backfill` 展示“回顾补完”标签。
- 移动端节点学习页三栏降级为单列 tabs 或 accordion。

### 端到端验收

1. 新用户创建后自动进入 `#/path`，看到建档向导。
2. 提交建档后仍在 `#/path`，看到快速诊断。
3. 提交诊断后仍在 `#/path`，看到路径地图和推荐节点。
4. 点击推荐节点进入 `#/path/{node_id}`，节点从 `available` 变 `in_progress`。
5. 进入练习页提交低分，节点保持 `in_progress`，路径页主线推荐仍指向该节点。
6. 再次提交达到门禁，节点变 `completed`，路径页推荐下一主线节点。
7. 打开一个 `skipped` 节点，节点变 `in_progress` 且 `track=review_backfill`。
8. 回顾补完达标后节点变 `completed + track=review_backfill`，主线推荐不被改写。
9. 已完成节点再次低分重练，不降级。
10. 资料研读页仍可独立上传材料、激活材料和问答，不影响路径页主线状态。

## 实施顺序

1. 后端模型和迁移收口，先解决 `completion_mode` 与 `track` 的事实源问题。
2. 学习会话投影扩展 `pathNodes`、`nextActionTargetNodeId`、`capabilities`。
3. 实现节点打开动作。
4. 前端路由收口，把建档和诊断迁入 `PathPage`。
5. 路径地图消费真实 `pathNodes` 投影。
6. 课程事实源补 practice 配置。
7. 实现 practice-submissions 状态机。
8. 节点学习页和练习页接入新 API。
9. 回归资料研读和用户 Profile 边界。

## 风险和注意事项

- 当前代码中如果已经存在 `learning_path_nodes.track` 持久列，需要先用 `rg "track"` 检查 route、service、schema 和测试消费点；代码停止读取后再删列，否则会出现 `completion_mode` 和 `track` 双事实源。
- 旧 demo 闭环测试大量断言 `submit_code_lab`、`review_mistake_analysis`、`submit_node_feedback`、`demo_loop_completed`，需要分阶段迁移，避免一次性破坏回归基线。
- 动态 hash route 会改变现有测试选择器和导航断言，需要同步更新 `App.test.tsx`。
- App 级平级路由会让 `PathPage` 在进入节点页时卸载；1.0 接受地图滚动位置丢失，后续如影响体验再改为 PathPage 内部子路由。
- practice-submissions 引入异步/同步统一状态机后，要复用现有 code_lab 判题轮询基础设施，避免两套轮询 API。
- `best_score` 缓存列需要和 submission 达标/重练事务保持一致；如果提交事务失败，不能只更新 attempt 或只更新缓存。
- 弱信号废弃要在重规划事务内完成，不能在前端或异步补偿任务里延迟处理。
- 路径页是地图，不是成绩单；任何分数明细展示都应留在节点练习页。

## 完成标准

- 顶层导航只展示路径页、用户页、资料研读页。
- 无身份显示起始入口；身份完成后进入路径页。
- 建档、诊断、路径地图都由路径页承载。
- 节点学习页和练习页只能通过路径节点进入。
- 后端返回完整 `pathNodes`、`accessible`、`track`、`bestScore`、`nextActionTargetNodeId`。
- 前端不写死 60 分、不自行解锁节点、不推断 accessible。
- `completion_mode` 是唯一持久事实源，`track` 只做 API 投影。
- `practice-submissions` 请求、响应、分页和错误码都有稳定 Pydantic/OpenAPI 契约。
- skipped 节点可回顾补完，完成后不改变主线推荐。
