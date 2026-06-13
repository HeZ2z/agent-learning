# 演示闭环验收计划

> **历史状态说明**：本文档追溯 v0.1 早期演示闭环的端到端验收脚本。目前验收基线已扩展覆盖 identity seam、路径推进、资料研读等完整能力。
>
> 文中 `demo_student_*` 等测试学生 ID 是当时验收用固定标识，当前身份 seam 使用 `POST /identity` 动态创建。本文档保留供回归基线追溯，**不应作为当前验收的唯一依据**。

## 目标

对 v0.1 第一条演示闭环做最终收口验收，确认真实 PostgreSQL + Piston + 后端 API + 前端学习向导能够稳定跑通：

1. 创建演示学习会话
2. 完成 preorder code_lab 判题
3. 生成或跳过错题卡点解析
4. 提交节点反馈和资源反馈
5. 更新学生画像
6. 进入 `demo_loop_completed`

本计划是后续建档、快速诊断和动态路径规划开发前的回归基线。验收通过前，不扩展新功能。

## 验收前必须修正

当前实现需要先修正一个领域规则偏差：

- `mistake_analysis` 是推荐查看，不是节点反馈硬门禁。
- `nextAction=review_mistake_analysis` 是推荐下一步，不是 `requiredAction`。
- `submit_node_feedback()` 不得因为存在未完成的 `mistake_analysis` 返回 `409`。
- 学生跳过推荐解析直接提交节点反馈时，后端应派生记录跳过推荐解析信号。

实现要求：

- 删除 `submit_node_feedback()` 中“未完成 `mistake_analysis` 则拒绝”的逻辑。
- 修改对应测试：从“拒绝未完成解析”改为“允许提交，并记录跳过信号”。
- 在 `NodeFeedback.resource_completion` 或画像更新上下文中记录：

```json
{
  "skippedRecommendedMistakeAnalysis": true,
  "uncompletedMistakeAnalysisResourceId": "..."
}
```

该信号可以进入 `pathPlanningHints`，但不能重复累计 `errorModeStats`。

## 环境前置

### 后端依赖

- PostgreSQL 已启动并可连接。
- Piston 已启动，且只作为内部判题执行引擎使用。
- Piston Python runtime 已安装并与后端配置一致。
- 后端环境变量指向当前 PostgreSQL 和 Piston。

建议检查：

```bash
cd backend
docker ps
uv run python scripts/check_piston_runtime.py
uv run alembic upgrade head
```

### 前端依赖

- 前端依赖已安装。
- 前端 API base URL 指向本地后端。

建议检查：

```bash
cd frontend
pnpm install --frozen-lockfile
```

如果本地环境不支持 `--frozen-lockfile`，按项目现有依赖同步方式执行，但不要引入新依赖。

## 自动检查命令

后端：

```bash
cd backend
uv run pytest
uv run alembic upgrade head --sql
```

前端：

```bash
cd frontend
pnpm typecheck
pnpm lint
pnpm test
pnpm build
```

验收通过条件：

- 后端测试全绿。
- Alembic SQL 可渲染。
- 前端 typecheck/lint/test/build 全绿。
- 如果某项失败，必须记录失败原因、是否阻塞演示闭环、剩余风险。

## API 验收准备

启动后端：

```bash
cd backend
uv run uvicorn app.main:app --reload
```

以下命令以 PowerShell 为例。先设置 API 地址：

```powershell
$Api = "http://127.0.0.1:8000/api/v1"
```

创建学习会话：

```powershell
$session = Invoke-RestMethod `
  -Method Post `
  -Uri "$Api/learning-sessions" `
  -ContentType "application/json" `
  -Body '{"studentId":"demo_student_acceptance"}'

$sessionId = $session.sessionId
$pack = $session.currentLearningPack
$nodeId = $pack.learningPathNodeId
$codeLab = $pack.resources | Where-Object { $_.type -eq "code_lab" } | Select-Object -First 1
$codeLabId = $codeLab.resourceItemId
```

预期：

- `$session.state` 为 `AWAITING_FEEDBACK`
- `$session.nextAction` 为 `submit_code_lab`
- `$pack.resources` 包含 `personalized_note`、`knowledge_card`、`practice_quiz`、`code_lab`
- `$pack.learningPathNodeId` 非空

## 场景 A1：失败代码，完成解析后提交节点反馈

### 目的

验证失败 code_lab 会生成错题卡点解析，并且完成解析后可以提交节点反馈。

### 步骤

创建新的学习会话，避免与其他场景互相污染：

```powershell
$session = Invoke-RestMethod -Method Post -Uri "$Api/learning-sessions" -ContentType "application/json" -Body '{"studentId":"demo_student_a1"}'
$sessionId = $session.sessionId
$pack = $session.currentLearningPack
$nodeId = $pack.learningPathNodeId
$codeLabId = ($pack.resources | Where-Object { $_.type -eq "code_lab" } | Select-Object -First 1).resourceItemId
```

提交会产生空树错误的代码：

```powershell
$badCode = @'
def preorder_traversal(root):
    return [root.val]
'@

$submitBody = @{
  resourceItemId = $codeLabId
  rawCode = $badCode
} | ConvertTo-Json

$accepted = Invoke-RestMethod `
  -Method Post `
  -Uri "$Api/learning-sessions/$sessionId/code-lab-submissions" `
  -ContentType "application/json" `
  -Body $submitBody
```

读取判题结果：

```powershell
$submission = Invoke-RestMethod -Method Get -Uri "$Api/code-lab-submissions/$($accepted.submissionId)"
```

预期：

- `$submission.status` 为 `completed`
- `$submission.passed` 为 `False`
- `$submission.failedCases` 非空
- `$submission.errorModeTags` 至少包含一个错误模式标签
- `$submission.sourceRefs` 包含 `KB/tree/preorder_recursive` 和错误模式说明节点

读取学习会话：

```powershell
$session = Invoke-RestMethod -Method Get -Uri "$Api/learning-sessions/$sessionId"
$analysis = $session.currentLearningPack.resources | Where-Object { $_.type -eq "mistake_analysis" } | Select-Object -First 1
```

预期：

- `$analysis` 存在
- `$analysis.completionStatus` 为 `not_started`
- `$analysis.errorModes` 非空
- `$analysis.suggestions` 非空
- `$session.nextAction` 为 `review_mistake_analysis`

标记错题卡点解析完成：

```powershell
$complete = Invoke-RestMethod `
  -Method Post `
  -Uri "$Api/learning-sessions/$sessionId/resources/$($analysis.resourceItemId)/complete"
```

读取学习会话：

```powershell
$session = Invoke-RestMethod -Method Get -Uri "$Api/learning-sessions/$sessionId"
```

预期：

- `$complete.status` 为 `completed` 或 `already_completed`
- `$session.nextAction` 为 `submit_node_feedback`

提交节点反馈：

```powershell
$feedbackBody = @{
  learningPathNodeId = $nodeId
  selfAssessedMastery = "needs_more_practice"
  helpRequest = "want_more_step_by_step"
  timeSpentSeconds = 900
  resourceCompletion = @{}
  resourceFeedback = @(
    @{
      resourceItemId = $analysis.resourceItemId
      usefulness = "useful"
      perceivedDifficulty = "just_right"
      qualityIssues = @()
      comment = "错因能对应到空树处理。"
    }
  )
} | ConvertTo-Json -Depth 5

$feedback = Invoke-RestMethod `
  -Method Post `
  -Uri "$Api/learning-sessions/$sessionId/node-feedback" `
  -ContentType "application/json" `
  -Body $feedbackBody
```

预期：

- `$feedback.status` 为 `created`
- `$feedback.nodeFeedbackId` 非空
- `$feedback.newProfileId` 非空
- `$feedback.nextAction` 为 `demo_loop_completed`

最终读取学习会话：

```powershell
$session = Invoke-RestMethod -Method Get -Uri "$Api/learning-sessions/$sessionId"
```

预期：

- `$session.nextAction` 为 `demo_loop_completed`
- `$session.currentLearningPack.status` 为 `completed`
- `$session.currentProfileId` 等于或可对应 `$feedback.newProfileId`

## 场景 A2：失败代码，跳过解析直接提交节点反馈

### 目的

验证 `nextAction=review_mistake_analysis` 是推荐，不是硬门禁；学生跳过解析直接提交节点反馈仍应成功，并记录跳过推荐解析信号。

### 步骤

创建新的学习会话：

```powershell
$session = Invoke-RestMethod -Method Post -Uri "$Api/learning-sessions" -ContentType "application/json" -Body '{"studentId":"demo_student_a2"}'
$sessionId = $session.sessionId
$pack = $session.currentLearningPack
$nodeId = $pack.learningPathNodeId
$codeLabId = ($pack.resources | Where-Object { $_.type -eq "code_lab" } | Select-Object -First 1).resourceItemId
```

提交失败代码：

```powershell
$badCode = @'
def preorder_traversal(root):
    return [root.val]
'@

$accepted = Invoke-RestMethod `
  -Method Post `
  -Uri "$Api/learning-sessions/$sessionId/code-lab-submissions" `
  -ContentType "application/json" `
  -Body (@{ resourceItemId = $codeLabId; rawCode = $badCode } | ConvertTo-Json)

$session = Invoke-RestMethod -Method Get -Uri "$Api/learning-sessions/$sessionId"
$analysis = $session.currentLearningPack.resources | Where-Object { $_.type -eq "mistake_analysis" } | Select-Object -First 1
```

预期：

- `$analysis` 存在
- `$analysis.completionStatus` 为 `not_started`
- `$session.nextAction` 为 `review_mistake_analysis`

不调用 `resources/{id}/complete`，直接提交节点反馈：

```powershell
$feedbackBody = @{
  learningPathNodeId = $nodeId
  selfAssessedMastery = "needs_more_practice"
  helpRequest = "none"
  timeSpentSeconds = 600
  resourceCompletion = @{}
  resourceFeedback = @()
} | ConvertTo-Json -Depth 5

$feedback = Invoke-RestMethod `
  -Method Post `
  -Uri "$Api/learning-sessions/$sessionId/node-feedback" `
  -ContentType "application/json" `
  -Body $feedbackBody
```

预期：

- 请求成功，不返回 `409`
- `$feedback.status` 为 `created`
- `$feedback.nextAction` 为 `demo_loop_completed`

最终读取学习会话：

```powershell
$session = Invoke-RestMethod -Method Get -Uri "$Api/learning-sessions/$sessionId"
```

预期：

- `$session.nextAction` 为 `demo_loop_completed`
- 当前学习包状态为 `completed`
- 当前画像已更新为新版本
- 后端持久化的节点反馈上下文包含：

```json
{
  "skippedRecommendedMistakeAnalysis": true
}
```

如果没有公开节点反馈读取 API，则通过后端测试或数据库查询验证该字段。

## 场景 B：通过代码，直接提交节点反馈

### 目的

验证 code_lab 通过时不生成错题卡点解析，`nextAction` 直接进入节点反馈。

### 步骤

创建新的学习会话：

```powershell
$session = Invoke-RestMethod -Method Post -Uri "$Api/learning-sessions" -ContentType "application/json" -Body '{"studentId":"demo_student_b"}'
$sessionId = $session.sessionId
$pack = $session.currentLearningPack
$nodeId = $pack.learningPathNodeId
$codeLabId = ($pack.resources | Where-Object { $_.type -eq "code_lab" } | Select-Object -First 1).resourceItemId
```

提交递归通过代码：

```powershell
$passCode = @'
def preorder_traversal(root):
    result = []

    def dfs(node):
        if node is None:
            return
        result.append(node.val)
        dfs(node.left)
        dfs(node.right)

    dfs(root)
    return result
'@

$accepted = Invoke-RestMethod `
  -Method Post `
  -Uri "$Api/learning-sessions/$sessionId/code-lab-submissions" `
  -ContentType "application/json" `
  -Body (@{ resourceItemId = $codeLabId; rawCode = $passCode } | ConvertTo-Json)

$submission = Invoke-RestMethod -Method Get -Uri "$Api/code-lab-submissions/$($accepted.submissionId)"
$session = Invoke-RestMethod -Method Get -Uri "$Api/learning-sessions/$sessionId"
```

预期：

- `$submission.status` 为 `completed`
- `$submission.passed` 为 `True`
- `$submission.errorModeTags` 为空
- `$session.currentLearningPack.resources` 不包含 `mistake_analysis`
- `$session.nextAction` 为 `submit_node_feedback`

提交节点反馈：

```powershell
$feedbackBody = @{
  learningPathNodeId = $nodeId
  selfAssessedMastery = "mostly_understood"
  helpRequest = "none"
  timeSpentSeconds = 480
  resourceCompletion = @{}
  resourceFeedback = @()
} | ConvertTo-Json -Depth 5

$feedback = Invoke-RestMethod `
  -Method Post `
  -Uri "$Api/learning-sessions/$sessionId/node-feedback" `
  -ContentType "application/json" `
  -Body $feedbackBody
```

预期：

- `$feedback.status` 为 `created`
- `$feedback.nextAction` 为 `demo_loop_completed`

## 场景 C：无有效判题结果时不能提交节点反馈

### C1 静态预筛选拒绝

创建学习会话并提交会被静态拒绝的代码：

```powershell
$session = Invoke-RestMethod -Method Post -Uri "$Api/learning-sessions" -ContentType "application/json" -Body '{"studentId":"demo_student_c1"}'
$sessionId = $session.sessionId
$pack = $session.currentLearningPack
$nodeId = $pack.learningPathNodeId
$codeLabId = ($pack.resources | Where-Object { $_.type -eq "code_lab" } | Select-Object -First 1).resourceItemId

$rejectCode = @'
import os
def preorder_traversal(root):
    return []
'@

try {
  Invoke-RestMethod `
    -Method Post `
    -Uri "$Api/learning-sessions/$sessionId/code-lab-submissions" `
    -ContentType "application/json" `
    -Body (@{ resourceItemId = $codeLabId; rawCode = $rejectCode } | ConvertTo-Json)
} catch {
  $staticReject = $_
}
```

预期：

- 返回 HTTP `422`
- error 字段为 `CODE_LAB_SUBMISSION_VALIDATION_FAILED`
- 不创建正式 code_lab submission
- 不生成 `mistake_analysis`

尝试提交节点反馈：

```powershell
$feedbackBody = @{
  learningPathNodeId = $nodeId
  selfAssessedMastery = "mostly_understood"
  helpRequest = "none"
  timeSpentSeconds = 300
  resourceCompletion = @{}
  resourceFeedback = @()
} | ConvertTo-Json -Depth 5

try {
  Invoke-RestMethod `
    -Method Post `
    -Uri "$Api/learning-sessions/$sessionId/node-feedback" `
    -ContentType "application/json" `
    -Body $feedbackBody
} catch {
  $feedbackReject = $_
}
```

预期：

- 返回 HTTP `409`
- 拒绝原因表达 code_lab 门禁未满足
- `GET /learning-sessions/{id}` 的 `nextAction` 仍为 `submit_code_lab`

### C2 判题基础设施失败

用测试环境或临时错误配置模拟 Piston 不可用，例如将后端 `PISTON_BASE_URL` 指向不可达地址后重启后端。

步骤：

1. 创建学习会话。
2. 提交本来应通过或失败的合法 code_lab。
3. 判题任务应失败为基础设施错误。
4. 查询学习会话。

预期：

- 生成正式 code_lab submission，但状态为 `failed`
- `judgeError` 非空
- 不生成 `mistake_analysis`
- `nextAction` 仍为 `submit_code_lab`
- 提交节点反馈返回 `409`

## 前端手工验收

启动前端：

```bash
cd frontend
pnpm dev
```

打开本地前端页面。

### 手工路径 A1

1. 在起始页创建演示学习会话。
2. 进入学习页，确认学习包包含四类初始资源。
3. 提交失败 code_lab。
4. 确认页面出现错题卡点解析。
5. 确认页面引导为查看错题卡点解析。
6. 点击错题卡点解析的标记完成。
7. 确认页面引导变为提交节点反馈。
8. 提交节点反馈。
9. 确认页面显示本轮演示闭环完成。

### 手工路径 A2

1. 创建新的演示学习会话。
2. 提交失败 code_lab。
3. 确认页面出现错题卡点解析，且引导为查看解析。
4. 不点击标记完成，直接提交节点反馈。
5. 确认提交成功。
6. 确认页面显示本轮演示闭环完成。

### 手工路径 B

1. 创建新的演示学习会话。
2. 提交通过 code_lab。
3. 确认不出现错题卡点解析。
4. 确认页面引导为提交节点反馈。
5. 提交节点反馈。
6. 确认页面显示本轮演示闭环完成。

### 手工路径 C

1. 创建新的演示学习会话。
2. 提交静态预筛选拒绝代码。
3. 确认页面展示校验失败，不出现错题卡点解析。
4. 确认页面仍引导提交 code_lab。
5. 不应允许或不应成功进入节点反馈完成态。

## 数据库和画像验收

至少用后端测试或数据库查询确认：

- code_lab 失败路径会创建新的 `StudentProfile` 版本，并累计错误模式统计。
- code_lab 通过但迭代实现只累计 `styleHintStats`，不写入 `errorModeStats`。
- 节点反馈后会再创建新的 `StudentProfile` 版本。
- 节点反馈后的画像版本不重复累计 code_lab 错误模式标签。
- A2 路径会记录跳过推荐解析信号。
- 当前学习节点和当前学习包在节点反馈后为 completed。

## 常见失败定位

### `nextAction` 不符合预期

优先检查：

- 当前学习节点是否已 completed。
- 当前学习包是否存在未完成 `mistake_analysis`。
- 是否存在 `CodeLabSubmission.status=completed` 且 `passed IS NOT NULL` 的有效判题结果。
- code_lab 是否只有静态预筛选拒绝或基础设施失败。

### A2 返回 409

这是阻塞问题。检查 `submit_node_feedback()` 是否仍存在“未完成 `mistake_analysis` 就拒绝”的逻辑。

正确行为：

- 未完成 `mistake_analysis` 时，`nextAction` 推荐 `review_mistake_analysis`。
- 但节点反馈提交仍成功。
- 后端派生记录跳过推荐解析信号。

### 不生成 `mistake_analysis`

检查：

- 判题结果是否 `passed=false`。
- `errorModeTags` 是否非空。
- 是否是静态预筛选拒绝或判题基础设施失败。
- 当前学习包是否已有 `mistake_analysis` 被更新而非新增。

### 节点反馈后错误模式重复累计

检查：

- 节点反馈画像更新是否复制当前画像的 `errorModeStats`。
- 节点反馈画像更新是否错误地再次读取 `CodeLabSubmission.errorModeTags` 并累加。

### Piston 相关失败

检查：

```bash
cd backend
docker ps
uv run python scripts/check_piston_runtime.py
```

判题基础设施失败不能被当作学生代码失败，也不能生成错题卡点解析。

## 验收完成标准

必须同时满足：

- 自动检查命令通过。
- API 场景 A1/A2/B/C 全部符合预期。
- 前端手工路径 A1/A2/B/C 可演示。
- A2 不返回 409，且记录跳过推荐解析信号。
- 静态拒绝和判题基础设施失败不能绕过 code_lab 门禁。
- 节点反馈后不重复累计 code_lab 错误模式标签。
- `CONTEXT.md`、计划文档和代码行为一致。

以上全部满足后，才进入下一阶段：真实建档、快速诊断或动态路径规划。
