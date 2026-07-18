# Critic/Council 资源治理闭环实施计划

> 状态：待实施
>
> 本计划承接 `CONTEXT.md`、ADR-0030 和 `multi-agent-visible-collaboration-impl-plan.md`。第一版先围绕已有 Agent Runtime 的 `concept_explanation` 资源跑通完整治理纵切，再扩展到其他资源类型。

## 1. 目标与范围

### 1.1 第一版目标

实现以下真实闭环：

```text
资源生成 Agent
  -> ResourceStudioVersion(draft)
  -> 两个 CriticTask 并行审阅
  -> Coordinator 聚合 GovernanceReview
  -> Owner 修订或局部重生成
  -> 必要时 CouncilTask 汇总
  -> 通过后 ResourceStudioVersion(active)
  -> AgentRun(completed)
```

第一版唯一资源类型是已有真实 Worker 支持的 `concept_explanation`。不以“五类资源子 Agent”作为第一阶段验收条件；其他资源类型在这条链路稳定后按相同协议接入。

### 1.2 用户侧名称

| 内部名称 | 用户侧名称 | 职责 |
|---|---|---|
| `critic_agent` | 质量审阅 Agent | 发现知识、结构、类型和备考适配问题 |
| `council_agent` | 方案协商组 | 汇总多个评议视角，处理冲突和高风险方案 |

### 1.3 非目标

- 不新增顶层专业 Agent。
- 不让 Critic/Council 直接写入学生画像、学习路径、学习包或回流信号确认。
- 不把治理流程改造成前台多角色群聊。
- 不保存完整 prompt、chain-of-thought、原始 Council 辩论或低层工具日志。
- 不在第一版接入路径、画像和学习效果评估的治理闭环。
- 不把前端 fixture 当作真实协作结果；演示场景必须经过后端真实任务和持久化链路。

## 2. 阶段 0：先修 AgentRun 生命周期

这是所有后续实现的前置条件。当前 `resource_generation` Worker 在资源生成成功后调用 `transition_run_to_completed()`，会直接把整个 `AgentRun` 置为终态；治理任务随后无法继续挂载到同一个 Run。

### 2.1 新增 AgentRun 状态

在现有 `AgentRunStatus` 增加：

- `waiting_for_governance`：资源初稿已生成，等待治理任务启动。
- `governing`：Critic、修订或 Council 正在运行，Run 仍可派发后续任务。

这两个状态不是终态，必须加入 active 状态集合；不能加入 terminal 状态集合。

### 2.2 合法状态转移

| 当前状态 | 目标状态 | 触发方 | 说明 |
|---|---|---|---|
| `running` | `waiting_for_governance` | 资源生成完成协调器 | 资源任务完成，但治理尚未完成 |
| `waiting_for_governance` | `governing` | 治理协调器 | CriticTask 已创建或准备创建 |
| `governing` | `governing` | 治理协调器 | 修订、重新审阅、Council 循环 |
| `governing` | `completed` | 治理协调器 | 资源版本已满足 `active` 前置条件 |
| `governing` | `partial_failed` | 治理协调器 | 命中 `governance_blocked` 且不再自动恢复 |
| `running` | `failed` | 资源生成执行面 | 初稿生成技术或校验失败 |
| 任意 active 状态 | `cancelled` | 取消动作 | 保留现有协作式取消语义 |

### 2.3 Worker 与 Coordinator 的职责

资源生成 Worker 不再调用会结束整个 Run 的通用 `transition_run_to_completed()`。应拆出类似以下职责边界：

- `transition_task_to_completed()`：只完成资源生成 `AgentTask` 和对应 `AsyncTask`。
- `mark_resource_generation_ready()`：创建初始资源版本并将 Run 转为 `waiting_for_governance`。
- `GovernanceCoordinator.start_review()`：创建 CriticTask，Run 转为 `governing`。
- `GovernanceCoordinator.finish_run()`：仅在治理成功或最终阻断时结束 Run。

所有后续治理 Worker 都必须先检查 Run 未处于终态；技术重试耗尽的 `critic_unavailable` 保持 Run 可恢复，不提前标记 `completed`。

### 2.4 阶段 0 验收

- 资源生成 Task 完成后，Run 为 `waiting_for_governance`，而不是 `completed`。
- CriticTask、Owner 修订 Task 和 CouncilTask 可以继续挂载到同一个 Run。
- 治理成功后 Run 才为 `completed`。
- 治理阻断后 Run 进入 `partial_failed`，并保留治理记录。
- 取消、资源生成失败和已有非治理流程回归测试保持通过。

## 3. 数据模型边界

### 3.1 现有模型继续承担的职责

| 模型 | 职责 |
|---|---|
| `AgentRun` | 一次资源生成及其治理闭环的总运行 |
| `AgentTask` | 资源生成、Critic、Owner 修订和 Council 的执行投影 |
| `AgentTaskDependency` | 只表达 AgentTask 到 AgentTask 的 DAG 依赖 |
| `AsyncTask` | Celery/worker 技术执行状态和技术重试次数 |
| `ResourceStudioVersion` | 资源内容、版本血缘和治理状态 |
| `AgentTrace` | 前端协作摘要和时间线，不作为治理业务事实源 |

`GovernanceReview` 是业务聚合，不是 DAG 节点，不能被放进 `AgentTaskDependency`。

### 3.2 新增 GovernanceReview

新增独立 `GovernanceReview` 业务实体，表示某个资源版本的一次治理审阅轮次。

建议字段：

| 字段 | 说明 |
|---|---|
| `id` | 审阅轮次 ID |
| `resource_version_id` | 被审阅的资源版本 |
| `agent_run_id` | 所属 AgentRun |
| `council_task_id` | CouncilTask，可为空 |
| `attempt` | 治理修订轮次，从 1 开始 |
| `status` | `pending`、`evaluating`、`revision_required`、`council_pending`、`passed`、`blocked`、`unavailable` |
| `failure_level` | `null`、`minor`、`moderate`、`critical` |
| `findings` | 两个 Critic 的结构化结果、问题列表、证据和置信度 |
| `revision_decision` | `pass`、`owner_revision`、`partial_regenerate`、`needs_council`、`block` |
| `reviewed_content_hash` | 审阅时资源快照的 SHA-256 哈希 |
| `created_at` | 审阅记录创建时间 |
| `completed_at` | 审阅轮次完成时间 |

不使用 `critic_task_ids JSONB` 作为关联。

新增 `GovernanceReviewTask` 关联表：

| 字段 | 说明 |
|---|---|
| `review_id` | `GovernanceReview` 外键 |
| `task_id` | `AgentTask` 外键 |
| `role` | 第一版为 `critic` |
| `perspective` | `fact_consistency` 或 `resource_usability` |
| `created_at` | 关联时间 |

约束：

- `(review_id, task_id)` 唯一。
- `(review_id, perspective)` 唯一，保证每个视角最多一个 CriticTask。
- 创建关联时校验 Task、Review、ResourceVersion、AgentRun 属于同一学习会话。
- 删除或取消任务不能留下无法解析的治理关联。

### 3.2.1 CouncilTask 的唯一关联

`GovernanceReview.council_task_id` 是 CouncilTask 的唯一直接关联方式：

- `council_task_id` nullable，未触发 Council 时必须为 `NULL`。
- 触发 Council 后只能写入一个 `AgentTask`，且该 Task 必须满足 `agent_type=council_agent`、属于同一 `agent_run_id`、目标 `resource_version_id` 和 `attempt`。
- `GovernanceReviewTask` 只关联两个 CriticTask，不为 CouncilTask 创建关联行。
- 在 `GovernanceReview.council_task_id` 上增加唯一约束；一个 CouncilTask 不能被多个 Review 复用。
- Coordinator 创建 CouncilTask、写入 `council_task_id` 必须在同一事务中完成，并使用 ResourceVersion 行锁防止重复触发。
- 查询完整协作链时，通过 `GovernanceReviewTask` 读取 CriticTask，再通过 `council_task_id` 读取 CouncilTask，不使用 JSON 数组或隐式字符串关联。

### 3.3 ResourceStudioVersion 拆分状态与版本血缘

现有资源版本的 `status` 同时承载 `generating`、`ready`、`failed`、`deleted`，且查询、重命名和删除接口都依赖它。第一版必须拆成两个字段：

```text
generation_status:
  generating | ready | failed | deleted

governance_status:
  draft | review_pending | revision_required |
  council_pending | active | critic_unavailable |
  governance_blocked
```

字段变化：

- 将现有 `status` 重命名为 `generation_status`，同步修改所有查询和 API schema。
- 新增 `governance_status`。
- 新增 `parent_version_id`，自引用上一版资源。
- 新增 `content_hash`，对规范化的 `resource_type + content + citations` 计算 SHA-256；标题不参与哈希。
- 新增 `review_input_snapshot`，保存生成时的完整审阅输入快照。
- 新增 `review_input_snapshot_hash`，用于确认审阅输入未被替换。
- 新增 `governance_review_id`，指向最新完成或当前关联的 GovernanceReview；真正的审阅历史以 GovernanceReview 为准。
- 新增 `revision_number`，表示治理修订次数。

资源版本语义：

- `content`、`citations`、`generation_input`、`review_input_snapshot`、`content_hash`、`parent_version_id`、`version` 创建后不可变。
- 现有标题重命名接口可以继续修改展示字段 `title`，但不能修改内容哈希，也不能改变审阅结论。
- 删除只更新 `generation_status=deleted`，不物理删除治理记录和版本血缘。
- 新版本永远追加，不覆盖旧版本。

并发版本号规则：

1. 在同一事务内以 `(learning_session_id, learning_path_node_id, resource_type)` 作为 PostgreSQL transaction advisory lock key。
2. 锁内读取最大版本号并分配 `version=max+1`。
3. 保留现有唯一约束作为最终保护，唯一冲突时回滚并有限重试。

迁移兼容规则：

- 已有 `generation_status=ready` 且面向学生可见的版本迁移为 `governance_status=active`，不改变历史行为。
- 新 Agent Runtime 的 `concept_explanation` 从 `generation_status=generating`、`governance_status=draft` 开始。
- 现有手动资源接口先保持行为，但不得把未经过新治理链路的版本标记为“已完成质量审阅”；后续再逐步纳入治理门禁。

### 3.4 迁移和可见性规则

迁移完成后，所有 Resource Studio 查询必须明确区分学生侧和管理审阅侧：

| 使用场景 | 查询门禁 |
|---|---|
| 学生侧/学习页资源列表 | `generation_status=ready AND governance_status=active` |
| 学生侧当前版本选择 | 只在上述集合中按 `version DESC` 选择最新版本 |
| 教师/管理审阅层 | `generation_status != deleted`，允许查看 draft、review_pending、revision_required、council_pending、critic_unavailable 和 governance_blocked |
| 历史/删除审计 | 允许读取治理记录，但资源正文按既有删除脱敏规则处理 |

现有代码中所有 `status=ready` 查询都必须同步迁移：

- 学生侧列表、详情、反馈和当前版本选择统一改为 `generation_status=ready AND governance_status=active`。
- 管理审阅 API 使用 `generation_status != deleted`，不能复用学生侧 active 过滤。
- `status=ready` 不能继续作为唯一发布条件，否则 draft 或 review_pending 会提前对学生可见。
- 迁移脚本、服务层、API schema、前端类型和测试必须同时切换，禁止只改数据库字段。

## 4. 任务拓扑与依赖

所有治理任务属于同一个 AgentRun。依赖只指向 `AgentTask`，不指向 GovernanceReview。

```text
resource_generation_agent
  -> critic_agent: fact_consistency
  -> critic_agent: resource_usability
       \
        -> GovernanceReview（业务聚合，不是 DAG 节点）
             -> council_agent（仅触发时创建）
             -> owner_revision_task（依赖 CriticTask 或 CouncilTask）
                  -> new ResourceStudioVersion
                       -> new CriticTask pair
```

具体依赖：

1. 两个 CriticTask 都依赖生成或修订它们所审阅的资源 Task，策略为 `ALL_SUCCESS`。
2. Coordinator 在两个 CriticTask 完成后，使用事务锁聚合 GovernanceReview。
3. 不需要 Council 时，Owner 修订 Task 依赖两个 CriticTask；治理 Review 只记录决策，不作为依赖节点。
4. 需要 Council 时，CouncilTask 依赖两个 CriticTask；Owner 修订 Task 依赖 CouncilTask。
5. Owner 修订 Task 生成新版本后，由 Coordinator 创建下一轮 CriticTask；不复用旧 CriticTask。

## 5. Review Input Snapshot

Critic 不在审阅时动态读取当前课程事实、当前画像或当前资源引用。生成资源版本时必须同事务保存 `review_input_snapshot`，Critic 只读取：

```json
{
  "resourceVersionId": "...",
  "resourceType": "concept_explanation",
  "resourceContractVersion": "concept_explanation.v1",
  "learningNode": {
    "id": "...",
    "title": "...",
    "module": "...",
    "prerequisites": []
  },
  "courseFacts": [],
  "studentProfileSummary": {
    "currentStage": "...",
    "relatedWeaknesses": [],
    "learningPreferences": []
  },
  "citations": [],
  "generationMetadata": {
    "agentRunId": "...",
    "agentTaskId": "...",
    "provider": "...",
    "generationSource": "agent_runtime"
  }
}
```

约束：

- 只保存与当前资源有关的最小画像摘要，不保存完整画像。
- 只保存来源引用和必要生成元数据，不保存完整 prompt 或原始模型响应。
- 快照缺失、哈希不匹配或资源内容哈希不匹配时，禁止进入 `active`。
- Critic 的规则层和 LLM 层都必须使用同一份快照。

## 6. Critic 审阅契约

### 6.1 第一版两个视角

第一版只实现两个独立 CriticTask：

1. `fact_consistency`：事实与知识节点一致性。
2. `resource_usability`：资源类型与备考可用性。

不实现五类资源的专属审阅器，直到 `concept_explanation` 闭环验收完成。

### 6.2 审阅层级

两个视角共同使用以下五层输入：

1. 硬约束与资源契约。
2. 知识节点与课程事实。
3. `concept_explanation` 类型专属规则。
4. 学生画像最小摘要。
5. 生成证据和过程元数据。

### 6.3 Critic 输出

统一输出 `CriticReviewResult`：

```json
{
  "perspective": "fact_consistency",
  "hardConstraintResult": "passed",
  "factAccuracy": "passed",
  "resourceQuality": "warning",
  "studentFit": "passed",
  "confidence": 0.91,
  "findings": [],
  "failureLevel": null,
  "revisionDecision": "pass",
  "needsCouncil": false,
  "evidenceRefs": []
}
```

语义规则：

- 硬约束失败不可被 Council 推翻。
- 课程事实与标准答案明确矛盾属于硬阻断；事实证据不足或两个视角意见冲突才进入 Council。
- `resourceQuality=warning` 表示非阻断建议，在没有必需修订项时允许 `revisionDecision=pass`。
- `critical` 若来自硬约束或明确知识错误，直接进入 `governance_blocked`。
- Critic 只输出发现和建议，不直接修改资源或派发后续任务。
- LLM 输出必须通过 schema 校验，规则层结论不能被 LLM 风格评分覆盖。

## 7. 治理状态机

### 7.1 ResourceStudioVersion

| 当前状态 | 目标状态 | 条件 |
|---|---|---|
| `draft` | `review_pending` | 资源版本和 Review Input Snapshot 已提交，CriticTask 已创建 |
| `review_pending` | `active` | 两个 Critic 都通过，且无 Council 触发 |
| `review_pending` | `revision_required` | 存在轻微或中等治理问题 |
| `review_pending` | `council_pending` | 关键结论冲突或置信度不足 |
| `review_pending` | `critic_unavailable` | Critic 技术重试耗尽 |
| `review_pending` | `governance_blocked` | 硬约束失败或严重问题 |
| `council_pending` | `active` | Council 完成且裁决允许发布 |
| `council_pending` | `revision_required` | Council 要求修订 |
| `council_pending` | `governance_blocked` | Council 确认阻断 |
| `revision_required` | 不回退 | 旧版本保留，修订任务创建新版本 |

### 7.2 GovernanceReview

| 当前状态 | 目标状态 | 条件 |
|---|---|---|
| `pending` | `evaluating` | CriticTask 已全部完成且开始聚合 |
| `evaluating` | `passed` | 两个 Critic 通过，无 Council |
| `evaluating` | `revision_required` | 需要 Owner 修订或局部重生成 |
| `evaluating` | `council_pending` | 需要 Council 汇总 |
| `evaluating` | `blocked` | 硬阻断或严重问题 |
| `evaluating` | `unavailable` | 必需 Critic 技术重试耗尽 |
| `council_pending` | `passed` | Council 裁决通过 |
| `council_pending` | `revision_required` | Council 裁决修订 |
| `council_pending` | `blocked` | Council 裁决阻断 |

一次 Review 完成后不回到 `pending`；新资源版本必须创建新的 Review 记录。

### 7.3 AgentTask

`AgentTask.status` 继续使用现有执行状态：`pending_dependencies`、`queued`、`running`、`completed`、`failed`、`skipped`、`cancelled`。它表示执行面，不表示治理结论。

`AgentTask.failure_type` 只记录技术执行失败；Critic 的语义失败只能写入 `CriticReviewResult` 和 `GovernanceReview`。

## 8. GovernanceCoordinator 与幂等

新增治理编排服务，负责：

- 读取任务完成状态。
- 在事务锁内创建或更新 GovernanceReview。
- 判断是否触发 Council。
- 创建 Owner 修订 Task 或 CouncilTask。
- 创建新资源版本并启动下一轮 Critic。
- 在最终通过或阻断时结束 AgentRun。

### 8.1 幂等键

为治理 AgentTask 增加唯一 `idempotency_key`，格式类似：

```text
{run_id}:{resource_version_id}:{stage}:{attempt}:{perspective}
```

示例：

- `...:critic:1:fact_consistency`
- `...:critic:1:resource_usability`
- `...:council:1:summary`
- `...:revision:1:owner`

重复回调或重复派发只能命中同一个 Task，不能创建第二个执行单元。

### 8.2 聚合并发控制

- 聚合前对 `ResourceStudioVersion` 或当前 `GovernanceReview` 执行 `SELECT ... FOR UPDATE`。
- 两个 Critic 同时完成时，只有持锁事务可以从 `pending` 转换 Review；另一个事务重新读取后直接返回已有结果。
- `GovernanceReview` 增加唯一约束 `(resource_version_id, attempt)`。
- `GovernanceReviewTask` 增加唯一约束 `(review_id, perspective)`。
- Review 状态变更使用条件更新，已完成的 Review 不重复触发 Council 或修订。

### 8.3 版本并发控制

- 新版本分配使用 PostgreSQL transaction advisory lock，锁键为 `(session, node, resource_type)`。
- 保留 `(learning_session_id, learning_path_node_id, resource_type, version)` 唯一约束。
- 唯一冲突时回滚并有限重试，不允许两个修订任务共享同一版本号。
- 同一个资源版本只能有一个当前治理闭环；Coordinator 在创建修订任务前锁定版本并检查是否已存在未完成修订。

## 9. Council 触发与结论

### 9.1 第一版触发条件

第一版只实现两个资源治理触发码：

| 触发码 | 条件 |
|---|---|
| `critic_conclusion_conflict` | 两个 Critic 对同一关键结论给出互斥判断 |
| `critic_low_confidence` | 任一 Critic 置信度低于门槛，且结果会影响是否发布 |

`critic_repeated_failure`、`owner_agent_disagreement` 和 `generation_cost_tradeoff` 保留为后续扩展，不进入第一条验收路径。

### 9.2 CouncilTask

CouncilTask 依赖两个 CriticTask，输入只包含：

- 同一资源版本的 `content_hash`。
- 两个 Critic 的结构化 findings、置信度、证据引用和候选方案。
- 触发码和治理修订次数。

Council 可以使用一次 LLM 汇总调用，但它代表“汇总/裁决步骤”，不能重新自由审阅全文，也不能覆盖硬约束失败。

输出统一 `GovernanceDecision`：

```json
{
  "decision": "partial_regenerate",
  "triggerCode": "critic_conclusion_conflict",
  "reasonSummary": "事实审阅通过，但资源可用性审阅认为当前讲解不适合学生阶段",
  "confidence": 0.84,
  "nextAction": "revise_owner"
}
```

治理编排服务根据这个结论创建修订、阻断或激活动作；Council 不直接写长期学习事实。

## 10. 重试、修订和异常状态

### 10.1 两个独立计数器

**技术重试次数**：

- 适用于超时、429/5xx、网络故障、worker 崩溃和不可解析响应。
- 使用 `AsyncTask.attempts` 或等价执行计数。
- `max_attempts=3` 的语义固定为“总共最多 3 次执行”：初始执行 1 次，失败后重试 2 次；不能解释成初始执行外再允许 3 次重试。
- 当 `attempts` 在每次真正开始执行时递增时，终止条件为 `attempts >= max_attempts` 且本次执行失败。
- Critic/Council 技术重试最多 2 次，即配置 `max_attempts=3`。
- 不消耗治理修订次数。
- Critic 技术重试耗尽：ResourceVersion=`critic_unavailable`，AgentRun 保持 `governing`，允许人工或系统重新调度。

**治理修订次数**：

- 适用于 Critic 判定内容需要 Owner 修订或局部重生成。
- 第一版最多 2 次。
- 每次修订创建新 ResourceStudioVersion，旧版本保留。
- 超过上限：最新版本=`governance_blocked`，AgentRun=`partial_failed`。

### 10.2 场景注入

允许场景白名单：

- `none`
- `moderate_failure`
- `critic_conflict`

约束：

- 仅 `test` 或 `demo` 环境允许。
- 生产环境拒绝或忽略场景参数。
- 场景注入必须创建真实 AgentTask、GovernanceReview、版本和协作痕迹。
- 技术失败使用测试替身或异常注入，不通过前端伪造。

## 11. API 与前端分阶段实现

### 11.1 后端先行

阶段 0-4 只要求后端、迁移和运行时测试，不把前端刷新恢复列为前置验收。

后端完成后再提供：

- `GET /agent-team/governance/resource-versions/{version_id}`：当前治理状态和最新审阅摘要。
- `GET /agent-team/governance-reviews/{review_id}`：结构化审阅记录。
- `GET /agent-team/governance-reviews/{review_id}/timeline`：去除内部推理的协作时间线。
- 扩展现有协作计划接口，真实投影 `critic` 和 `council` 工作单元。

现有 `GET /agent-team/governance/{work_unit_id}` 不能继续根据单次 `AgentTask.failure_type` 推导治理事实，应改为读取 ResourceVersion 和 GovernanceReview。

### 11.2 前端后置

前端阶段只在治理读取 API 和协作投影稳定后开始：

- 学生默认层：质量审阅进度文案。
- Agent 摘要层：质量审阅 Agent、方案协商组、问题数量、修订动作和结论摘要。
- 管理层：审阅轮次、失败等级、版本链、触发码和重试次数。

如果前端工具链、读取 API 或协作投影尚未完成，不把“刷新恢复”和“完整管理审阅页”计入后端阶段验收；这些属于前端集成阶段单独验收。

## 12. 实施阶段与验收

### 阶段 0：Run 生命周期和任务契约

- 增加 `waiting_for_governance`、`governing`。
- 拆分资源 Task 完成和 Run 完成。
- 修改 Worker 不提前结束 Run。
- 增加治理任务的 `idempotency_key`。

验收：资源生成完成后 Run 可继续创建 CriticTask；治理完成后才进入终态。

### 阶段 1：资源版本状态和 GovernanceReview

- 拆分 `generation_status`/`governance_status`。
- 增加版本血缘、内容哈希、审阅快照和修订次数。
- 新增 `GovernanceReview` 和 `GovernanceReviewTask`。
- 实现迁移兼容和并发版本号分配。

验收：旧版本可读；新 `concept_explanation` 版本从 `draft` 创建；审阅关联可通过真实外键查询。

### 阶段 2：concept_explanation 双 Critic

- 创建事实一致性和资源可用性两个 CriticTask。
- 保存 Review Input Snapshot。
- 实现结构规则、LLM 结果 schema 和 Review 聚合。

验收：两个 Critic 使用同一快照；无重复 Review；硬阻断不可被覆盖。

### 阶段 3：Owner 修订和版本链

- 实现轻微自动修订、中等局部重生成、严重阻断。
- 修订创建新版本并重新创建两个 CriticTask。
- 实现技术重试和治理修订次数隔离。

验收：原版本不覆盖；最多两次治理修订；超限进入 `governance_blocked`。

### 阶段 4：Council 汇总

- 实现 `critic_conclusion_conflict` 和 `critic_low_confidence`。
- 创建 CouncilTask，依赖两个 CriticTask。
- 保存 Council 触发和 `GovernanceDecision`。

验收：没有触发码不创建 Council；Council 未完成不能 active；硬约束失败不能被 Council 推翻。

### 阶段 5：治理读取 API 和前端

- 完成治理读取接口和协作投影。
- 增加学生摘要层和管理审阅层。
- 增加刷新、轮询和恢复测试。

验收：以前端实际工具链为准，状态可恢复且不泄露内部推理。

### 阶段 6：答辩演示

- `concept_explanation` 正常通过路径。
- `moderate_failure` 修订闭环路径。
- `critic_conflict` Council 路径。
- 生产环境场景注入拒绝测试。

## 13. 测试矩阵

### 后端基础测试

- Run 状态合法转移和终态保护。
- 资源 Worker 完成 Task 不结束 Run。
- Task 依赖只引用 AgentTask，不引用 GovernanceReview。
- GovernanceReviewTask 外键、唯一约束和同 Run 校验。
- `generation_status` 与 `governance_status` 不互相污染。
- 内容哈希、Review Input Snapshot 哈希和版本血缘。
- 并发聚合幂等、幂等键和版本号分配。

### 治理集成测试

- 两个 Critic 共享同一资源快照。
- 两个 Critic 并发完成只创建一次 Review。
- 硬约束失败直接阻断，Council 不可推翻。
- advisory warning 可以在无必需修订项时通过。
- 轻微、中等、严重失败状态流转。
- 技术重试不消耗治理修订次数。
- 修订创建新版本并重新进入 Critic。
- Council 依赖、触发、裁决和幂等。
- `critic_unavailable` 保持 Run 可恢复。
- 只有治理完成后 Run 才 `completed`。

### API/前端测试

在对应阶段完成 API 和前端实现后再执行：

- 治理读取接口权限、状态和错误响应。
- 协作计划真实投影 Critic/Council Task。
- 学生、摘要、管理三层可见性。
- 刷新和轮询恢复。

## 14. 完成标准

第一版完成必须满足：

1. `concept_explanation` 资源生成完成后，AgentRun 仍处于治理生命周期。
2. 一次资源生成可以创建两个 CriticTask、一个 GovernanceReview 和按条件创建的 CouncilTask。
3. GovernanceReview 与 CriticTask 通过关联表关联，不使用 JSON 假外键。
4. 资源版本的生成状态、治理状态和版本血缘可独立查询。
5. Critic 失败可以触发 Owner 修订，并创建新的资源版本。
6. 技术重试和治理修订次数互不污染。
7. Council 只在触发码命中时创建，且不能推翻硬约束失败。
8. 未完成治理的版本不能进入 `active`，治理完成后 Run 才能 `completed`。
9. 并发回调、重复重试和版本号竞争不会产生重复 Review、重复 Council 或重复版本。
10. 后端纵切先于前端展示完成，所有后续前端验收都有真实 API 作为依据。

## 15. 推荐开发顺序

1. 阶段 0：修复 AgentRun 生命周期和 AgentTask 幂等键。
2. 阶段 1：完成资源版本状态拆分、版本血缘、快照和治理表。
3. 阶段 2：只跑 `concept_explanation` 的两个 Critic。
4. 阶段 3：完成 Owner 修订、版本链和治理上限。
5. 阶段 4：接入 `critic_conflict` 的 Council 汇总。
6. 阶段 5：治理读取 API 和前端摘要展示。
7. 阶段 6：答辩演示和全量回归。

最小可验收路径：

```text
generate concept_explanation
  -> Run.waiting_for_governance
  -> Run.governing
  -> two CriticTask pass
  -> GovernanceReview.passed
  -> ResourceStudioVersion.active
  -> AgentRun.completed
```

修订路径：

```text
moderate_failure
  -> revision_required
  -> new ResourceStudioVersion(parent_version_id=v1)
  -> new CriticTask pair
  -> pass
  -> active
```

Council 路径：

```text
critic_conflict
  -> council_pending
  -> CouncilTask completed
  -> GovernanceDecision
  -> revision or active
```
