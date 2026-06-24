# code_lab 练习样例与运行尝试实施计划

> **状态**: 待实施（2026-06-22 规划）。本计划承接 `CONTEXT.md` 中 **代码运行尝试**、**练习样例**、**练习样例输入表示** 和 **练习样例输出表示** 的最新边界：只服务深模块 `code_lab`，不扩展 `code_case` 判题语义，不参与节点练习分数、学习节点状态、学生画像或下一步动作。

## 目标

把当前 **节点练习页** 的代码类练习从“最小 textarea + 正式提交”推进到可读、可试运行的备考练习体验：

1. 在课程事实源 `practice.yaml` 中声明 code_lab 练习样例。
2. `GET /practice` 投影样例和题面字段，供前端展示。
3. 新增 `POST /practice-runs`，用于深模块 code_lab 非计分样例运行。
4. 前端 `PathNodePracticePage` 展示题面、样例、运行按钮和运行结果。

## 已确认边界

- **只做 code_lab 运行尝试**：`code_case` 只增强题面、自检和展示，不调用 Piston，不产生正式判题结果。
- **不做自定义输入**：第一版只运行课程事实源声明的内置样例。
- **不复用正式提交生命周期**：`practice-runs` 不写 `practice_submissions`，不返回 `running/completed/failed`，不触发轮询。
- **不产生学习副作用**：运行尝试不更新 `bestScore`、学习节点状态、下一步动作、学生画像、错题卡点解析或弱信号。
- **不提前定义全局 input schema**：`examples.input` 是 free-form string，由题型包装器解释。
- **输出也是展示字符串**：`examples.expected` 和运行结果 `actual` 都是 string；题型包装器负责规范化和比较。
- **运行级和样例级分层**：`stdout`、`stderr`、系统 `message` 属于运行级；`passed/actual/expected/explanation` 属于样例级。
- **题面增强不替代资源模板**：`prompt/description/constraints` 是 `practice.yaml` 对 code_lab 练习项的题面增强，服务 **节点练习页**；它不替代资源模板驱动的学习包内容（个性化讲义、知识卡片、练习资源）。`starter_code` 来自 `practice.yaml`，用于预填代码编辑器。
- **运行尝试适配器独立于正式提交**：`practice-runs` 不复用正式 code_lab 判题入口（如 `PistonJudgeAdapter.execute_preorder()`），而是新增无副作用的样例运行模块，从 `PracticeItem.examples` 动态构建 wrapper 并复用 Piston HTTP 调用模式。
- **运行尝试复用预筛选**：v1 对 `practice-runs` 复用现有 code_lab 预筛选能力，避免明显违规代码进入判题执行引擎，并向学生返回更明确的 `rejected` 结果。

## API 契约草案

### `GET /learning-sessions/{session_id}/path-nodes/{node_id}/practice`

扩展 `PracticeItemView`：

```json
{
  "itemId": "lab_01",
  "type": "code_lab",
  "maxScore": 70,
  "prompt": "实现二叉树前序遍历函数。",
  "description": "给定一棵二叉树，返回前序遍历序列。",
  "languageOptions": ["python"],
  "starterCode": "def preorder_traversal(root):\n    ...",
  "examples": [
    {
      "name": "standard_tree",
      "input": "[1, 2, 3]",
      "expected": "[1, 2, 3]",
      "explanation": "标准二叉树的前序遍历。"
    }
  ],
  "constraints": ["空树返回 []。"],
  "spec": {
    "language": "python",
    "functionName": "preorder_traversal"
  }
}
```

兼容规则：

- `prompt/description/languageOptions/starterCode/examples/constraints` 均为新增可选字段。
- 旧 `questions/stub/spec` 保留；前端不能假设所有字段都存在。
- `examples` 同时用于题面展示和运行结果解释。

### `POST /learning-sessions/{session_id}/path-nodes/{node_id}/practice-runs`

请求：

```json
{
  "practiceItemId": "lab_01",
  "code": "def preorder_traversal(root):\n    ..."
}
```

响应：

```json
{
  "runId": "uuid",
  "status": "passed",
  "durationMs": 342,
  "stdout": "",
  "stderr": null,
  "message": null,
  "caseResults": [
    {
      "name": "standard_tree",
      "passed": true,
      "actual": "[1, 2, 3]",
      "expected": "[1, 2, 3]",
      "explanation": "标准二叉树的前序遍历。"
    }
  ]
}
```

`status` 枚举：

- `passed`：所有样例通过。
- `failed`：至少一个样例未通过。
- `rejected`：代码未通过 code_lab 预筛选或无法作为该题函数运行。
- `judge_error`：判题执行引擎不可用、超时或返回无效结果。

错误规则：

- 学习会话或节点不存在：沿用现有 404 错误信封。
- 节点不可访问：沿用现有 409 错误信封。
- `practiceItemId` 不存在或不是 `code_lab`：422 请求语义校验错误。
- `code_case` 调用该端点：422，不降级为本地自检运行。

## 课程事实源变更

扩展 `practice.yaml` 中 code_lab item：

```yaml
- id: lab_01
  type: code_lab
  max_score: 70
  prompt: "实现二叉树前序遍历函数。"
  description: "给定一棵二叉树，返回前序遍历序列。"
  language_options:
    - python
  starter_code: |
    def preorder_traversal(root):
        # TODO: 返回前序遍历结果
        pass
  examples:
    - name: standard_tree
      input: "[1, 2, 3]"
      expected: "[1, 2, 3]"
      explanation: "标准二叉树的前序遍历。"
  constraints:
    - "空树返回 []。"
  spec:
    language: python
    function_name: preorder_traversal
```

第一版只要求树与二叉树的 code_lab 节点补齐样例和题面；浅模块 `code_case` 可以后续补题面字段，但不接 `practice-runs`。

## 后端实施切片

### Phase 1：配置模型和投影

> 可直接开始。该阶段只新增可选字段，不改变现有 `practice.yaml` 加载语义。

- 扩展 `PracticeConfigItem`：
  - `prompt: str | None`
  - `description: str | None`
  - `language_options: list[str] | None`
  - `starter_code: str | None`
  - `examples: list[PracticeExample] | None`
  - `constraints: list[str] | None`
- 增加 `PracticeExample` 结构：
  - `name: str`
  - `input: str`
  - `expected: str`
  - `explanation: str | None`
- 扩展 `PracticeItemView` 和 `get_node_practice_view()` 投影。
- 更新 `tests/test_practice_submissions.py` 或新增配置加载测试，锁定 examples 投影。

### Phase 2：code_lab 运行尝试服务

- 新增 `backend/app/services/practice_runs.py`，集中承载无副作用的 **代码运行尝试**。
- 新增服务函数，例如 `run_node_practice_example_cases()`。
- 只接受当前学习会话、当前路径节点和 `code_lab` practice item。
- 第一版只支持 `spec.function_name == "preorder_traversal"`。
- 不复用 `backend/app/services/code_lab.py` 中正式提交专用的 `PistonJudgeAdapter.execute_preorder()`。
- 复用现有 Piston HTTP 调用模式，但 wrapper 由 `PracticeItem.examples` 动态构建。
- 复用现有 code_lab 预筛选能力（例如 `validate_code_lab_submission` 或等价现有入口）：
  - 语法/形态错误返回运行级 `status="rejected"`。
  - 函数名或提交形态不匹配返回 `status="rejected"`。
  - 危险导入或危险调用返回 `status="rejected"`。
- 题型包装器负责：
  - 解释 `examples.input` free-form string。
  - 执行学生函数。
  - 规范化实际输出为 string。
  - 与 `examples.expected` 比较。
- 运行级 `stdout/stderr/message` 不复制到每个 case。
- 不写 `PracticeSubmission`，不更新节点或画像。

### Phase 3：API 路由

> 可直接开始。新端点独立于现有提交路由，错误信封复用。

- 在 `backend/app/api/routes/practice.py` 增加：
  - `PracticeRunRequest`
  - `PracticeRunResponse`
  - `PracticeRunCaseResult`
  - `POST /learning-sessions/{session_id}/path-nodes/{node_id}/practice-runs`
- 复用现有错误响应信封和身份依赖。
- 补 route-level 测试：
  - code_lab 样例运行通过。
  - code_lab 样例运行失败。
  - code_case 调用被拒绝。
  - 运行尝试不创建 `PracticeSubmission`。
  - 判题执行引擎失败映射为 `judge_error` 响应。

## 前端实施切片

### Phase 4：类型和 API client

> 可直接开始。该阶段只扩展前端类型和新增 API client，不改变现有提交流。

- 扩展 `PracticeItemView` 类型。
- 新增 `postPracticeRun(sessionId, nodeId, payload)`。
- 新增运行结果类型：
  - `PracticeRunStatus`
  - `PracticeRunResponse`
  - `PracticeRunCaseResult`

### Phase 5：节点练习页 UI

- `PathNodePracticePage` 对 `code_lab` 展示：
  - 题干、描述、约束。
  - starter code 默认填充 textarea；如果已有本地输入则不覆盖。
  - 样例列表。
  - “运行样例”按钮。
  - 运行级错误区：`stderr/message`。
  - 样例结果区：`actual vs expected`、`passed`、`explanation`。
- `code_case` 不显示“运行样例”按钮。
- 运行成功或失败后不自动提交正式练习。

### Phase 6：前端测试

- 渲染 code_lab 题面和样例。
- 点击“运行样例”调用 `practice-runs`。
- 展示运行级 `stderr/message`。
- 展示样例级 `actual/expected/explanation`。
- code_case 不显示运行按钮。

## 验收标准

- `GET /practice` 返回 code_lab 题面、starter code、constraints 和 examples。
- `POST /practice-runs` 对 code_lab 返回运行级和样例级分层响应。
- `practice-runs` 不创建 `PracticeSubmission`，不改变节点状态、bestScore、画像或 nextAction。
- `code_case` 不能通过 `practice-runs` 运行。
- 前端节点练习页能展示题面、样例和运行结果。
- 后端 `uv run pytest` 通过。
- 前端 `pnpm lint`、`pnpm typecheck`、`pnpm test`、`pnpm build` 通过。

## 暂不做

- 不支持学生自定义输入。
- 不为 `code_case` 接 Piston 或运行尝试。
- 不把运行尝试计入分数或节点完成。
- 不生成错题卡点解析、错误模式标签、浅模块错题弱信号或画像证据。
- 不设计全局 input/output schema。
- 不引入新的判题执行引擎或后台队列。
