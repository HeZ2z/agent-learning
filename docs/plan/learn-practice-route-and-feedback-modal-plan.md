# 学习页练习子路由与节点反馈弹窗实施计划

> **状态**: 已完成（2026-06-22 评估）。本计划的设计意图（练习子路由分离、节点反馈居中模态框）已由路径节点练习页（`#/path/{nodeId}/practice` → `PathNodePracticePage`）和节点反馈弹窗承接落地，作为 code_lab 门禁闭环的一部分。历史 `#/learn/practice` 路由已被当前路径节点模型取代。

## 背景

当前学习页已经具备 NotebookLM-like 三栏工作区，但 code_lab 和节点反馈仍直接堆叠在学习页下方，导致两个问题：

- “完成学习，进入练习”没有形成明确的下一步视图，学生会看到练习、反馈和完成态同时出现在同一页。
- 节点反馈作为状态变更动作，没有以居中模态框表达“收尾确认”的语义。

本计划基于 `CONTEXT.md` 已锁定的领域边界：

- **代码实操步骤页** 是 **学习页** 的内部子视图，不是第四个核心页面。
- **节点反馈弹窗** 由学生显式打开，不由 code_lab 判题完成自动弹出。
- **节点反馈弹窗** 使用居中模态框，不使用侧边抽屉。
- **节点反馈摘要** 只包含当前学习节点名、当前 code lab 题目名、当前结果或提示语。
- **节点反馈** 提交成功后短暂提示，自动关闭弹窗、刷新会话并进入 `#/path`。
- `selfAssessedMastery` 是唯一必填判断性字段；`helpRequest`、`timeSpentSeconds`、`resourceCompletion`、`resourceFeedback` 可选。

## 目标

1. 把 code_lab 从学习页下方移到 `#/learn/practice` 子步骤视图。
2. 把节点反馈从页面内联表单改为学生点击触发的居中模态框。
3. 后端补齐学习页/反馈弹窗所需只读投影，并校验节点反馈非空判断。
4. 保持现有动作驱动 API：前端只消费 `nextAction`、`actionState` 和可用动作，不自建业务状态机。

## 非目标

- 不新增顶部导航项。
- 不新增顶层 `#/practice` 页面。
- 不新增独立反馈页。
- 不实现真实“资源生成”接口；右栏只保留 Studio 占位。
- 不改变 code_lab 判题 API、Piston 调用、判题轮询和画像更新链路。
- 不让 `quiz` 替代 code_lab 门禁。

## API 设计

### 1. 保持资源层级

前端路由：

```text
#/learn
#/learn/practice
```

`#/learn/practice` 是学习页内部子视图，对应当前学习会话当前节点的 code_lab 子步骤。它不是后端新增资源，也不是顶层页面。

后端资源仍保持：

```text
GET  /api/v1/learning-sessions/{sessionId}/workspace
POST /api/v1/learning-sessions/{sessionId}/learning-completions
POST /api/v1/learning-sessions/{sessionId}/code-lab-submissions
GET  /api/v1/tasks/{taskId}
GET  /api/v1/code-lab-submissions/{submissionId}
POST /api/v1/learning-sessions/{sessionId}/node-feedback
```

### 2. 扩展 workspace 只读投影

为避免前端从知识卡片标题或本地状态推断反馈摘要，扩展 `GET /workspace`：

```json
{
  "nodeSummary": {
    "learningPathNodeId": "uuid",
    "title": "二叉树前序遍历",
    "module": "tree_binary_tree",
    "status": "active"
  },
  "practicePanel": {
    "codeLabs": [
      {
        "resourceItemId": "uuid",
        "title": "二叉树前序遍历函数补全",
        "prompt": "...",
        "functionSignature": "...",
        "sourceRefs": ["KB/tree/preorder_recursive"],
        "latestResult": {
          "submissionId": "uuid",
          "passed": true,
          "judgeError": null
        }
      }
    ]
  },
  "feedbackState": {
    "canOpenFeedback": true,
    "summary": {
      "nodeTitle": "二叉树前序遍历",
      "codeLabTitle": "二叉树前序遍历函数补全",
      "resultText": "代码实操已通过，可以提交节点反馈。"
    }
  }
}
```

实现口径：

- `nodeSummary` 来自当前 `LearningPathNode`。
- `practicePanel.codeLabs` 列出当前学习包中所有 `code_lab` 资源项。v0.1 只有一个 `code_lab`，但数组形态为后续多个 `code_lab` 留空间。
- `latestResult` 按 submission 创建时间倒序取最新一条正式判题结果摘要，不含预筛选拒绝和判题基础设施失败；没有正式判题结果时为 `null`。它不返回完整失败用例列表。
- `feedbackState.canOpenFeedback` 与现有 `actionState.canSubmitNodeFeedback` 保持同源派生。
- `feedbackState.summary` 是弹窗摘要专用投影，前端不拼装业务文案。

### 3. 节点反馈请求校验

现有 endpoint 保持：

```text
POST /api/v1/learning-sessions/{sessionId}/node-feedback
```

请求体语义收紧：

```json
{
  "learningPathNodeId": "uuid",
  "selfAssessedMastery": "mostly_understood",
  "helpRequest": null,
  "timeSpentSeconds": null,
  "resourceCompletion": {},
  "resourceFeedback": []
}
```

后端必须 enforce：

- `learningPathNodeId` 由 workspace 投影中的 `nodeSummary.learningPathNodeId` 提供，前端不自行推断。
- `selfAssessedMastery` 必填，不能为 `null` 或空字符串。
- 若缺失，返回 `422 Unprocessable Entity`。
- `resourceCompletion` 和 `resourceFeedback` 不在弹窗主表单中收集；前端提交时分别发送 `{}` 和 `[]` 作为占位值。这是有意后置，不是遗漏。
- 错误建议：

```json
{
  "error": "NodeFeedbackRequired",
  "message": "请先选择自评掌握程度再提交节点反馈",
  "details": {
    "requiredFields": ["selfAssessedMastery"]
  }
}
```

保持既有门禁：

- 没有有效 code_lab 判题结果时仍返回 409/422 现有业务错误。
- `passed=false` 仍是有效 code_lab 判题结果。
- `validation_failed` 和判题基础设施失败不满足门禁。

## 后端实施计划

参考 `$python-backend`：

- 使用 Pydantic/FastAPI schema 明确请求响应类型。
- 在 service 层执行业务前置条件，route 层只做依赖注入和错误映射。
- 失败快速返回结构化 HTTPException。
- 不把数据库模型结构直接暴露给前端。

### 后端任务

1. 扩展 workspace schema
   - 文件候选：`backend/app/api/routes/workspace.py`
   - 如当前 workspace schema 是 dict 直出，计划中优先补 Pydantic response model。
   - 新增 `NodeSummaryView`、`PracticePanelView`、`CodeLabPracticeView`、`CodeLabLatestResultView`、`FeedbackStateView`。

2. 扩展 workspace service
   - 文件候选：`backend/app/services/workspace.py`
   - 新增 `_build_node_summary(...)`。
   - 新增 `_build_practice_panel(...)`。
   - 新增 `_build_feedback_state(...)`。
   - 复用 `_has_valid_code_lab_verdict(...)`，不要在 workspace service 里复制门禁规则。

3. 查询最新 code_lab 结果
   - 以当前 pack 内 code_lab resource ids 为范围。
   - 按提交创建时间或可用的排序字段取最新正式判题结果。
   - 只暴露摘要字段，完整结果仍由 `GET /code-lab-submissions/{id}` 提供。

4. 收紧节点反馈校验
   - 文件候选：`backend/app/api/routes/learning_sessions.py`
   - schema 层将 `selfAssessedMastery` 设为必填字符串或受控枚举。
   - service 层保留防御性校验，避免绕过 Pydantic 的调用写入空证据。
   - 返回稳定错误码 `NodeFeedbackRequired`。

5. 后端测试
   - workspace 返回 `nodeSummary`、`practicePanel`、`feedbackState`。
   - code_lab 判题前 `feedbackState.canOpenFeedback=false`。
   - 有效 code_lab 判题后 `feedbackState.canOpenFeedback=true`。
   - 节点反馈缺失 `selfAssessedMastery` 返回 422。
   - 节点反馈成功后仍完成当前节点并返回 `demo_loop_completed` 或下一步动作。

## 前端实施计划

参考 `$build-web-apps:react-best-practices`：

- 避免额外全局状态；从 workspace 投影和 hash route 派生视图。
- 避免不必要重渲染；复杂筛选可在组件边界局部派生，保持 props 小而稳定。
- 不新增依赖，不引入路由库；继续使用现有 hash route 机制。
- 事件逻辑放在事件 handler 中，不用 effect 推业务动作。

### 前端路由

扩展 hash route：

```ts
routes.learn = "/learn"
routes.learnPractice = "/learn/practice"
```

渲染规则：

- `#/learn`：显示学习工作台三栏视图。
- `#/learn/practice`：显示当前学习节点 code_lab 子步骤视图。
- 若用户直接进入 `#/learn/practice` 但当前没有学习会话或没有 pack，显示 EmptyState 并引导回 `#/learn`。
- 若 `nextAction` 不允许练习但已有有效 code_lab 结果，仍允许查看 practice 结果；不允许提交节点反馈按钮自动打开。

### 学习页视图调整

1. `LearningWorkspace`
   - 移除内联 `PracticePanel`。
   - `完成学习，进入练习` 成功后导航到 `#/learn/practice`。
   - `NodeFeedbackForm` 不再内联渲染。
   - 当 `feedbackState.canOpenFeedback=true` 时显示“提交节点反馈”按钮。
   - 点击按钮打开 `NodeFeedbackModal`。

2. `PracticePage` 或 `LearnPracticeView`
   - 新增页面级/子视图组件。
   - 加载同一个 `fetchWorkspace(sessionId)`。
   - 渲染 code_lab 题面、编辑器、提交按钮、任务轮询和判题结果。
   - 判题完成后刷新 workspace。
   - 若 `feedbackState.canOpenFeedback=true`，显示“提交节点反馈”按钮，但不自动打开弹窗。

3. `NodeFeedbackModal`
   - 居中模态框。
   - 摘要区只显示：
     - 当前学习节点名
     - 当前 code lab 题目名
     - 当前结果或提示语
   - 表单字段：
     - `selfAssessedMastery` 必填，默认空占位“请选择”。
     - `helpRequest` 可选。
     - `timeSpentSeconds` 可选。
     - `resourceCompletion` 和 `resourceFeedback` 由前端默认发送 `{}` 和 `[]`，弹窗内不展示对应表单控件。
   - v0.1 不在弹窗主表单放 `resourceCompletion` 或 `resourceFeedback` 子表单。
   - 提交成功后显示短暂“已提交”，然后关闭并导航到 `#/learn`，刷新会话投影。
   - 提交失败保留弹窗，展示错误，允许修改后重试。

4. 右栏资源生成占位
   - 继续保留 NotebookLM Studio 风格资源生成预留区。
   - 不接真实生成接口。
   - 文案保持“资源生成即将上线”。

### 前端组件边界

建议组件：

```text
src/pages/LearnPracticePage.tsx
src/components/NodeFeedbackModal.tsx
src/components/FeedbackActionButton.tsx
src/components/PracticePanel.tsx         # 可改为 PracticePage 内部组件或删除旧内联用途
```

避免：

- 在 `App.tsx` 中写复杂业务判断。
- 在前端根据 code_lab result 自己推导门禁。
- 在 code_lab 判题完成后自动打开反馈弹窗。
- 在 `#/learn/practice` 中直接展示演示闭环完成态。

## 测试计划

### 后端

在 `backend/` 运行：

```text
uv run pytest -q
uv run alembic check
```

重点测试：

- workspace 投影字段完整。
- `feedbackState` 与 code_lab 门禁一致。
- 节点反馈必填字段校验。
- 现有 code_lab / mistake_analysis / node_feedback 闭环不回归。

### 前端

在 `frontend/` 运行：

```text
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

新增测试建议：

- `#/learn` 点击“完成学习，进入练习”后导航到 `#/learn/practice`。
- `#/learn/practice` 渲染 code_lab，不在学习页下方堆叠。
- code_lab 判题完成后只显示“提交节点反馈”按钮，不自动弹窗。
- 点击按钮打开居中模态框。
- 未选择 `selfAssessedMastery` 时前端阻止提交。
- 提交成功后短暂提示、关闭弹窗、导航回 `#/learn`。
- 提交失败时弹窗保持打开并展示错误。

### 手工视觉验收

浏览器打开：

```text
http://127.0.0.1:5173/#/learn
http://127.0.0.1:5173/#/learn/practice
```

检查：

- 学习页首屏只展示三栏工作区，不出现下方练习堆叠。
- 练习子视图专注 code_lab，布局不被三栏压缩。
- 节点反馈模态框居中，遮罩明确，键盘焦点不混乱。
- 提交成功后进入 `#/path`，由路径页展示节点完成状态和后续安排。

## 实施顺序

1. 后端 workspace 投影扩展与测试。
2. 后端节点反馈必填校验与测试。
3. 前端类型和 API client 更新。
4. 前端 hash route 扩展。
5. 新增 `LearnPracticePage`，迁移 code_lab 视图。
6. 新增 `NodeFeedbackModal`，移除内联反馈表单。
7. 更新前端测试。
8. 运行全量验证并做一次手工视觉验收。

## 风险与约束

- 当前 `CONTEXT.md` 写明核心页面只有三页，不能把练习做成顶层导航。
- `nextAction` 是推荐下一步，不是唯一合法动作；前端按钮展示要依赖 `actionState`/`feedbackState`，不要只看 `nextAction`。
- 反馈弹窗成功路径自动关闭，但失败路径必须留在弹窗内。
- `resourceFeedback` 和 `resourceCompletion` 本计划不放进弹窗主表单；如果后续要做资源质量反馈或资源完成确认，需要单独设计入口，避免污染节点反馈动作。

## 完成标准

- `#/learn` 不再在页面下方直接生成练习和反馈表单。
- `#/learn/practice` 可完成 code_lab 提交和结果查看。
- 有效 code_lab 判题结果后，学生可以显式打开节点反馈模态框。
- 节点反馈缺失 `selfAssessedMastery` 被前后端共同拦截。
- 节点反馈成功后进入 `#/path`，由路径页展示完成态、路径进展和后续安排。
- 后端测试、前端 lint/typecheck/test/build 全部通过。
