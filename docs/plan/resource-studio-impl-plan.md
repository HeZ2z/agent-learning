# Resource Studio Implementation Plan

> **状态**: 待实施 / Phase 0 阻塞。本文档承接 `CONTEXT.md` 和 ADR-0025，目标是在学习页右栏实现 NotebookLM Studio 风格的 **资源生成工作台**，同时保持主学习包、资料研读和学习路径边界稳定。
>
> **执行门槛**: 当前代码库还没有可渲染的知识库正文、来源分段、`sourceId` / `segmentId`、认证资料加载器或 citation 候选构造管线。Phase 0 完成前，不能实施 LLM 辅助资源生成、typed citations 或来源阅读面板联动。
>
> **治理状态接管**: 资源版本的 Critic/Council 治理、版本血缘和学生可见性规则由 [Critic/Council 资源治理闭环实施计划](./critic-council-governance-impl-plan.md) 统一定义。本文档中已有的 `status=ready` 示例属于旧生成状态契约；迁移后必须拆分为 `generation_status=ready`，学生/学习页还必须同时满足 `governance_status=active`。管理审阅层使用 `generation_status != deleted`，不能复用学生侧过滤。

## 目标

在学习页为当前学习节点提供节点级资源生成工作台，支持：

- `mistake_analysis`：证据驱动的错题卡点解析。
- `knowledge_structure`：基于课程事实源节点关系的确定性知识结构视图。
- `review_outline`：复习提纲。
- `flash_cards`：速记卡片。
- `weakness_list`：薄弱点清单。
- `concept_explanation`：学习页或学习向导对话触发生成的补充讲解卡。

右栏辅助资源采用按需生成、完整版本历史、强类型 citation 和 snippet 高亮定位。它们不进入 `currentLearningPack.resources`，而通过学习节点级 `resourceStudio` 投影暴露。

`weakness_list` 额外提供到 **专项练习** 的转化能力：薄弱点条目通过受控标签匹配已审核的外部题源导入池题目，创建独立于学习包资源列表的 `code_lab` 型专项练习任务。没有匹配题时返回受控失败，不推荐外链、不运行时爬题、不临时生成测验题。

1.0 最小可执行范围先支持 **结构化知识库来源分段**。`certified_material` 仍是领域目标，但当前没有实现；除非 Phase 0 同步落认证资料加载器，否则本计划的实现阶段不得返回 `sourceType="certified_material"`。

## 辅助资源工作台体系核心清单

以下清单是资源生成工作台 6 个核心模块的规范命名、代码标识符、终端展现形态和核心业务定位。后续 API schema、前端组件和验收用例应以此表为准。

| 规范命名 | 代码标识符 | 终端展现形态 (UI/交互) | 核心业务定位 |
| --- | --- | --- | --- |
| **错题卡点解析** | **`mistake_analysis`** | **个性化诊断报告** | 强依赖用户真实代码练习记录的专属分析。 |
| **知识结构视图** | **`knowledge_structure`** | **思维导图** / **信息图** | 基于系统既定拓扑数据的可视化呈现，支持前端视图布局切换。 |
| **复习提纲** | **`review_outline`** | 骨架化**演示文稿**大纲 | 提供宏观视角的知识脉络，用于考前快速扫读与知识面盘点。 |
| **速记卡片** | **`flash_cards`** | 正反**闪卡**（内含**数据表格**） | 用于离散关键概念的快速记忆，在多对象对比时通过表格呈现。 |
| **薄弱点清单** | **`weakness_list`** | **结构化清单**（带**专项练习**转化入口） | 结合用户行为标签推演出的短板合集，提供一键生成专项练习的二次交互。 |
| **补充讲解卡** | **`concept_explanation`** | **深度讲解型补充卡** | 依托学习页或学习向导对话等独立入口触发，专攻复杂逻辑的定制化深度精讲。 |

## 非目标

- 不把右栏辅助资源塞进 `ResourceType.EXTRA`。
- 不把右栏辅助资源加入 `currentLearningPack.resources`。
- 不让学习页资源生成工作台读取资料研读上传材料或资料研读局部资源。
- 不为 `review_outline`、`flash_cards`、`weakness_list`、`concept_explanation` 做静态兜底。
- 不做 PDF 坐标、绝对字符偏移或源文档编辑后的实时 citation 重算。
- 不在 1.0 中删除辅助资源历史版本。
- 不把 `personalized_note` 复制到来源阅读面板 source segments；它继续是 `currentLearningPack.resources` 的核心资源和单一事实源。
- 不在 Phase 0 之前实现依赖 citation 的 LLM 辅助资源生成。
- 不在没有认证资料加载器和分段结构前返回 `certified_material` citation。
- 不把 `weakness_list` 的专项练习转化做成通用题库浏览器。
- 不从洛谷、力扣、AcWing 等平台实时抓题或推荐外站链接。
- 不把外部题源导入为 `practice_quiz` 或 `code_case`；第一阶段只支持本地 `code_lab` 化。

## 当前基线

- 主学习包已经支持 `personalized_note`、`knowledge_card`、`practice_quiz`、`code_lab` / `code_case`。
- `mistake_analysis` 当前作为学习包资源项在 code_lab 失败后生成或更新。
- 前端 `ResourcePanel` 已有“错题分析 / 复习提纲 / 速记卡片 / 知识图谱 / 薄弱点清单”等禁用占位。
- `LearningSessionView.currentLearningPack.resources` 是核心学习包资源列表。
- `sourceRefs` 目前是字符串数组；新工作台应引入强类型 `citations`，但不迁移旧 `sourceRefs`。
- `CourseFactNode` 当前只有元数据和引用，没有知识库正文或分段。
- 代码库当前没有 `certified_material` 表、加载器或仓库数据目录。

## 领域决策摘要

- **归属**：辅助资源版本属于当前学生学习路径中的学习节点，不属于课程事实源节点模板、学生全局材料库或单个学习包版本。
- **投影**：右栏使用独立 `resourceStudio` 投影，`currentLearningPack.resources` 保持核心学习包资源列表。
- **生成**：除 `mistake_analysis` 外，LLM 辅助资源只能由学生手动触发生成；系统可推荐但不能自动生成。
- **错题解析**：`mistake_analysis` 迁入目标工作台模型，但保留真实错误证据门槛；迁移期可同时在旧资源列表和新投影中暴露。
- **版本**：重新生成创建新的辅助资源版本，完整保留历史；默认展示当前版本。
- **失败**：LLM 辅助资源生成失败不创建版本、不静态兜底，只返回错误并允许重试。
- **citation**：工作台投影使用强类型 `citations`，支持 snippet 高亮和 segment fallback；citation 候选必须由 Phase 0 的来源分段管线生成。
- **隔离**：学习页与资料研读页生成上下文隔离，只能通过确认后的回流信号穿越边界。
- **认证资料**：`certified_material` 是后续可接入来源；1.0 最小实现可以只返回 `knowledge_node` citation。
- **补充讲解卡**：`concept_explanation` 是资源生成工作台的一等辅助资源项，内容可由学习页显式生成或由学习向导对话保存/生成动作触发；现有 Agent runtime / Celery / SSE 异步链路保留。
- **专项练习**：`weakness_list` 的练习转化创建独立专项练习任务，不修改 `currentLearningPack.resources`，也不改变学习路径或下一步动作；入口放在学习页主体区独立 Tab 中。
- **外部题源**：洛谷、力扣、AcWing 等外部题只有经授权确认、人工改写或审核后进入外部题源导入池，且状态为 `active` 时，才能被 `weakness_list` 匹配。
- **标签体系**：专项练习匹配采用双空间标签。`knowledgeTags` 必须来自课程事实源 `knowledge_node_refs`；`patternTags` 使用 `PATTERN/...` 命名空间表达刷题模式。匹配先用 `knowledgeTags` 召回，再用 `patternTags` 排序。

## API 契约

资源工作台挂在学习会话和学习节点下：

```http
GET  /learning-sessions/{session_id}/path-nodes/{node_id}/resource-studio
GET  /learning-sessions/{session_id}/path-nodes/{node_id}/resource-studio/items/{resource_type}
POST /learning-sessions/{session_id}/path-nodes/{node_id}/resource-studio/items/{resource_type}/versions
GET  /learning-sessions/{session_id}/path-nodes/{node_id}/resource-studio/items/{resource_type}/versions
GET  /learning-sessions/{session_id}/path-nodes/{node_id}/resource-studio/items/{resource_type}/versions/{version_id}
```

`POST .../versions` 同步生成：

- 成功：`201 Created`，返回新版本内容。
- 失败：不创建版本，使用统一错误响应信封返回。
- 冲突：同一节点同一资源类型正在生成时返回 `409`，或由前端禁用按钮避免重复提交。
- 超时：LLM 调用设置服务端超时上限；超时按生成失败处理，不创建版本。

`GET .../versions` 必须分页：

- `limit`: 默认 20，最大 100。
- `offset`: 默认 0。
- 响应包含 `items`、`total`、`limit`、`offset`。

Workspace 集成策略：

- 独立 `resource-studio` endpoint 是权威读写 API。
- `GET /learning-sessions/{session_id}/workspace` 应增加 `resourceStudio` 摘要投影，供学习页首屏渲染右栏状态。
- 版本详情和历史列表仍通过独立 endpoint 拉取，避免 workspace 响应过大。

`knowledge_structure` 响应 schema：

`knowledge_structure` 是确定性视图，不是 LLM 生成文本。1.0 使用 nodes + edges 的轻量图结构，前端按思维导图或信息图渲染，不使用嵌套树作为 API 基础结构。

```json
{
  "type": "knowledge_structure",
  "status": "ready",
  "currentVersion": {
    "versionId": null,
    "type": "knowledge_structure",
    "version": null,
    "status": "ready",
    "title": "前序遍历知识结构",
    "generationSource": "deterministic",
    "content": {
      "focusNodeId": "tree_binary_tree/preorder_traversal",
      "nodes": [
        {
          "id": "tree_binary_tree/preorder_traversal",
          "label": "前序遍历",
          "kind": "current_node",
          "module": "tree_binary_tree",
          "knowledgeNodeRefs": ["KB/tree/preorder_recursive"],
          "summary": "按根、左、右顺序访问二叉树节点。"
        },
        {
          "id": "tree_binary_tree/inorder_postorder",
          "label": "中序/后序遍历",
          "kind": "related_node",
          "module": "tree_binary_tree",
          "knowledgeNodeRefs": ["KB/tree/inorder_postorder"],
          "summary": "与前序遍历构成遍历顺序对照。"
        }
      ],
      "edges": [
        {
          "id": "edge_1",
          "source": "tree_binary_tree/preorder_traversal",
          "target": "tree_binary_tree/inorder_postorder",
          "relation": "next_learning_node",
          "label": "后续学习"
        }
      ]
    },
    "citations": []
  },
  "versionCount": 0
}
```

数据来源：

- `focusNodeId` 来自当前 `LearningPathNode.course_fact_node_id` 或可回溯的课程事实节点 ID。
- `nodes` 至少包含当前学习节点；可包含前置节点、后续相邻节点和同模块相关节点。
- `edges` 只由以下确定性规则生成，新增节点时应优先改课程事实源 YAML，而不是改代码：
  - `CourseFactNode.prerequisite_node_ids` 中的每个前置节点到当前节点生成 `relation="prerequisite"`。
  - 当前学习路径中前后相邻且 `module` 相同的节点生成 `relation="next_learning_node"`。
  - 同 `module` 的其余节点可生成 `relation="related"`，但数量应受上限控制，避免视图过载。
- `knowledgeNodeRefs` 只引用课程事实源中的知识节点 ID。
- `knowledge_structure` 不走版本历史 endpoint，不允许 `POST .../versions`。

建议投影形态：

```json
{
  "nodeId": "uuid",
  "items": [
    {
      "type": "review_outline",
      "status": "not_generated",
      "recommended": true,
      "recommendationReason": "当前节点前置概念较多，建议先生成复习提纲。",
      "currentVersion": null,
      "versionCount": 0
    }
  ]
}
```

生成成功版本示例：

```json
{
  "versionId": "uuid",
  "type": "review_outline",
  "version": 1,
  "status": "ready",
  "title": "前序遍历复习提纲",
  "content": {
    "sections": [
      {
        "heading": "递归基例",
        "body": "先判断空节点，再访问根节点。"
      }
    ]
  },
  "citations": [
    {
      "citationId": "cit_1",
      "sourceType": "knowledge_node",
      "sourceRef": "KB/tree/preorder_recursive",
      "label": "前序遍历递归定义",
      "snippet": "前序遍历按照根、左子树、右子树的顺序访问节点。",
      "locator": {
        "kind": "segment",
        "sourceId": "KB/tree/preorder_recursive",
        "segmentId": "KB/tree/preorder_recursive#segment:definition"
      }
    }
  ],
  "createdAt": "2026-06-27T00:00:00Z"
}
```

字段语义：

- `sourceRef`: 逻辑来源引用，表达内容来自哪个知识节点或认证资料。
- `locator.sourceId`: 前端可定位的渲染源 ID。多数知识节点场景可等于 `sourceRef`；当一个逻辑来源拆成多个可渲染文档或章节时二者可以不同。
- `locator.segmentId`: 来源阅读面板 DOM 锚点对应的稳定分段 ID。

错误码建议：

- `RESOURCE_STUDIO_ITEM_TYPE_INVALID`
- `RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE`
- `RESOURCE_STUDIO_GENERATION_IN_PROGRESS`
- `RESOURCE_STUDIO_GENERATION_FAILED`
- `RESOURCE_STUDIO_VERSION_NOT_FOUND`
- `RESOURCE_STUDIO_SOURCE_NOT_AVAILABLE`

## 后端实施计划

### 0. 引用基础设施与来源内容层（阻塞前置）

Phase 0 先补齐可引用、可渲染、可定位的来源内容。没有它，Phase 2 的 LLM 生成无法合法引用 citation，Phase 3 的来源阅读面板也没有 DOM 锚点。

#### 0.1 知识库内容分段模型

在课程事实源中为知识节点提供可渲染正文和稳定分段。建议新增仓库结构，例如：

```text
backend/course_fact_source/knowledge_nodes/**/*.yaml
```

最小 schema：

```yaml
knowledgeNodeId: KB/tree/preorder_recursive
title: 前序遍历递归定义
sourceKind: knowledge_node
segments:
  - segmentId: KB/tree/preorder_recursive#segment:definition
    label: 定义
    text: 前序遍历按照根、左子树、右子树的顺序访问节点。
  - segmentId: KB/tree/preorder_recursive#segment:pitfall
    label: 常见误区
    text: 递归实现时应先处理空节点基例。
```

要求：

- `knowledgeNodeId` 必须和 `CourseFactNode.knowledge_node_refs` 可解析。
- `segmentId` 在全局稳定唯一。
- `text` 是 snippet 匹配的来源文本。
- 不允许把用户上传资料或资料研读材料写入此目录。

#### 0.2 加载器与校验

新增 `KnowledgeSourceLoader` 或扩展课程事实源加载器：

- 加载知识节点正文和 segments。
- 校验所有 path node 的 `knowledge_node_refs` 至少能解析到一个知识节点来源。
- 校验 `segmentId` 唯一。
- 校验 `text` 非空且长度受控。
- 提供按 `knowledgeNodeId` 和 `segmentId` 查询的只读接口。

#### 0.3 Citation 候选构造

新增 citation 候选构造函数：

- 输入：学习节点、知识节点 refs、可选错误模式标签。
- 输出：允许 LLM 引用的 citation 候选集合。
- 候选只包含结构层确认过的 `citationId`、`sourceType`、`sourceRef`、`label`、`snippet`、`locator`。
- LLM 输出只能引用候选中的 `citationId`，不能自由生成 citation。

1.0 最小 `sourceType`：

- `knowledge_node`

后置 `sourceType`：

- `certified_material`。只有实现认证资料加载器、仓库目录、分段 schema 和校验后才能启用。

#### 0.4 认证资料实现门槛（可选分支）

如果本阶段要启用 `certified_material`，必须新增：

- 认证资料仓库目录和 schema。
- 加载器。
- source segment 校验。
- citation 候选构造。
- 测试覆盖。

否则本计划中所有 citation 示例和测试先只使用 `knowledge_node`。

#### 0.5 Phase 0 测试

- 每个 1.0 path node 的 `knowledge_node_refs` 能解析到来源内容。
- 每个来源至少一个 segment。
- `segmentId` 全局唯一。
- citation 候选只来自已加载来源分段。
- 未实现认证资料加载器时，服务不返回 `certified_material` citation。

#### 0.6 Phase 0 完成标准

Phase 0 只有同时满足以下条件才算完成，之后才能进入依赖 citation 的 Phase 1/2/3：

- 11 个 `1.0 路径节点样本集` 中每个 path node 的全部 `knowledge_node_refs` 都能解析到知识库正文 YAML。
- 每个知识节点来源至少有 1 个 segment；用于 LLM 引用候选的知识节点建议至少有 2-3 个语义分段。
- 所有 segment 都有全局唯一且稳定的 `segmentId`。
- `KnowledgeSourceLoader` 在后端启动或测试阶段校验上述条件，失败时阻止进入 resource studio 依赖路径。
- citation 候选构造能为每个可学习节点返回非空候选集。
- 前端来源阅读面板能用 `sourceId + segmentId` 渲染并定位至少一个节点的来源分段。
- 若认证资料加载器未实现，所有 API、测试和示例都只使用 `sourceType="knowledge_node"`。
- Phase 0 后端测试覆盖通过。

#### 0.7 Phase 0 内容创作工作量

Phase 0 不是纯代码任务，还包含课程事实源内容创作：

- 需要为 11 个 path node 涉及的全部 `knowledge_node_refs` 编写知识库正文 YAML。
- 每个知识节点至少 1 个 segment；建议按“定义 / 操作步骤 / 边界条件 / 常见误区 / 复杂度”拆 2-5 个 segment。
- 内容应短小、可引用、适合 snippet 匹配；避免整章长文或高度改写文本。
- 该工作应作为单独可验收子任务进入排期，不能隐藏在后端加载器实现里。
- 如果短期时间不足，可以先为 1.0 演示最小路径节点集创建完整 segments，再扩大到全部 11 节点；但在这种降级下，resource studio 只能对已覆盖节点开放。

### 1. 数据模型、枚举与迁移

新增节点级辅助资源版本表，避免复用 `resource_items` 的学习包归属：

- `resource_studio_versions`
  - `id`
  - `learning_session_id`
  - `learning_path_node_id`
  - `resource_type`
  - `version`
  - `status`
  - `title`
  - `content`
  - `citations`
  - `generation_source`
  - `generation_input`
  - `created_at`

约束建议：

- 新增 `ResourceStudioItemType`，不要复用 `ResourceType`。
- 新增 `ResourceStudioGenerationSource`，合法值：
  - `deterministic`：结构层确定性生成，例如 `knowledge_structure`。
  - `llm`：LLM 成功生成，例如 `review_outline`、`flash_cards`、`weakness_list`。
  - `agent_runtime`：异步 Agent runtime 成功生成，例如 `concept_explanation`；若继续复用 `llm`，必须在 `generation_input` 中保留 Agent run 摘要。
  - `code_evidence`：由 code_lab 判题证据生成，例如 `mistake_analysis`。
- DB 优先使用 `String(32)` + `CHECK (resource_type IN (...))`，避免扩展现有 PG enum 的迁移复杂度；若使用 PG enum，必须补确定性 Alembic 迁移。
- `resource_type IN ('mistake_analysis', 'knowledge_structure', 'review_outline', 'flash_cards', 'weakness_list', 'concept_explanation')`
- `(learning_session_id, learning_path_node_id, resource_type, version)` 唯一。
- 同一节点同一类型通过最大 `version` 决定当前版本。
- 不做删除接口。
- 版本行创建后不可变；不需要 `updated_at`。重新生成必须创建新版本。
- `generation_input` 只保存结构化摘要和引用候选 ID，不保存完整 prompt、模型原始响应、API key、token 明细或大段调试文本；字段大小必须受控。

迁移要求：

- 新增 Alembic revision，例如 `<new>_create_resource_studio_versions.py`。
- 更新对应 `backend/sql/alembic_head_<date>_<rev>.sql`。
- 用 `uv run alembic upgrade head --sql` 验证 SQL 可渲染。

`knowledge_structure` 如果完全确定性且无需版本历史，可不落版本表；但为了投影统一，可以先作为 `resourceStudio` 的即时 `currentVersion` 形态返回，不走 `POST .../versions`。
`knowledge_structure.generationSource` 应为 `deterministic`。

### 2. 服务边界

新增 `backend/app/services/resource_studio.py`：

- `get_resource_studio_view(db, session_id, node_id)`
- `get_resource_studio_item(db, session_id, node_id, resource_type)`
- `create_resource_studio_version(db, session_id, node_id, resource_type)`
- `list_resource_studio_versions(db, session_id, node_id, resource_type)`
- `get_resource_studio_version(db, session_id, node_id, resource_type, version_id)`

校验职责：

- 学习会话存在。
- 学习节点属于该学习会话当前学习路径。
- 节点可访问或已打开。
- `resource_type` 合法。
- `review_outline`、`flash_cards`、`weakness_list` 需要学生显式请求。
- `concept_explanation` 通过 Agent runtime 异步生成，生成请求应返回 async task / agent run 投影；成功后创建 `resource_studio_versions` 版本。
- `concept_explanation` 回写路径固定为：Agent runtime worker 完成检索和内容生成后，调用 resource studio 服务层的 `create_concept_explanation_version()` 写入 `resource_studio_versions`；ResourceStudio 查询只读取版本表和 async task / agent run 投影，不在 GET 时临时生成或回放 worker 结果。
- 前端生成中状态通过 async task / agent run 事件流或查询投影获取；版本创建成功后再刷新 ResourceStudio 当前版本。
- `mistake_analysis` 手动生成默认拒绝，除非未来提供“基于已有证据重新生成”的专门规则。
- `knowledge_structure` 不调用 LLM。
- `GET .../versions` 分页，默认 `limit=20`、最大 `limit=100`。
- 同一学习节点、同一资源类型同步生成期间，拒绝第二个生成请求并返回 409。
- 所有 API 错误使用三字段错误响应信封。

### 3. LLM 辅助资源生成

新增 `ResourceStudioGenerationService` 或扩展现有 `resource_generation.py` 的边界，但不要混入主学习包整包 fallback 逻辑。

输入：

- 当前学习节点标题、模块、知识节点引用。
- 当前学生画像摘要、卡点类型、练习结果摘要。
- 当前学习包核心资源摘要，但 `personalized_note` 不作为 citation source。
- Phase 0 提供的结构化知识库来源分段。
- 认证资料片段只在认证资料加载器完成后允许加入。
- 允许引用的 citation 候选集合。

输出：

- 资源类型对应的结构化 content。
- 只引用结构层给出的 citation IDs。
- 不能自由生成 source refs。
- 输出不合法则失败，不创建版本。
- 同步调用需要设置超时上限；超时视为 `RESOURCE_STUDIO_GENERATION_FAILED`。
- `weakness_list.content.weaknessPoints[]` 必须通过结构层校验并注入 `weaknessPointId`，LLM 不能自行生成 ID。
- `weakness_list.content.weaknessPoints[]` 必须包含 `knowledgeTags` 和可选 `patternTags`，作为专项练习转化输入。
- `concept_explanation.content` 必须保持补充讲解卡形态，不得包含测验、判题规格、专项练习任务或资料研读报告字段。

### 4. Citation 构造

结构层负责构造 citation 候选：

- `knowledge_node`
- `certified_material`（后置，除非 Phase 0 可选分支完成）

每个 citation 包含：

- `citationId`
- `sourceType`
- `sourceRef`
- `label`
- `snippet`
- `locator.kind`
- `locator.sourceId`
- `locator.segmentId`

前端用 `sourceId + segmentId` 定位左栏 DOM；snippet 命中则高亮 snippet，未命中则高亮整个 segment。

Snippet 匹配策略：

- 先做精确子串匹配。
- 匹配前允许归一化连续空白。
- 不做模糊阈值匹配，避免误高亮。
- 匹配失败时降级高亮 `segmentId` 对应整个分段。

Citation ID 唯一性：

- `citationId` 在单个辅助资源版本内唯一即可。
- 版本之间不要求稳定复用同一个 `citationId`。

### 5. 迁移 mistake_analysis

目标模型：

- code_lab 失败且有错误模式标签时，创建新的 `mistake_analysis` 辅助资源版本。
- 当前版本指向最新解析。
- 历史版本保留。
- `nextAction=review_mistake_analysis` 继续可推荐查看当前解析，但不是门禁。

迁移兼容：

- 短期仍可在 `currentLearningPack.resources` 中暴露旧 `mistake_analysis`，避免现有前端和测试回归。
- 新 `resourceStudio` 投影也暴露 `mistake_analysis` 当前版本。
- 前端迁移完成后，再规划移除旧位置。

### 6. weakness_list 到专项练习

`weakness_list` 不直接生成题目，而是把已生成薄弱点条目转化为专项练习任务。

#### 6.1 weakness_list content 契约

每条薄弱点必须包含：

```json
{
  "weaknessPointId": "wp_01",
  "point": "单调栈左右边界扩展不熟",
  "severity": "high",
  "suggestion": "先从暴力枚举到单调栈优化对照练起。",
  "knowledgeTags": ["KB/stack_queue/stack_bracket_match"],
  "patternTags": ["PATTERN/monotonic_stack"]
}
```

规则：

- `weaknessPointId` 由结构层在内容校验后注入，格式可先使用 `wp_01`、`wp_02`，只保证在当前 `weaknessListVersionId` 内稳定。
- `knowledgeTags` 必须非空，并全部来自课程事实源合法 `knowledge_node_refs`。
- `patternTags` 可为空，但如果存在必须使用 `PATTERN/...` 命名空间。
- LLM 不得自行生成或修改 `weaknessPointId`。

#### 6.2 外部题源导入池

新增外部题源导入池，第一阶段只支持本地 `code_lab` 化。

最小字段：

- `id`
- `sourcePlatform`: `luogu | leetcode | acwing`
- `sourceProblemId`
- `sourceUrl`：仅供后台审核追溯，学生侧不推荐外链。
- `canonicalHash`：用于跨平台或重复导入检测的规范化内容哈希。
- `licenseStatus`: `authorized | rewritten | metadata_only | rejected`
- `reviewStatus`: `draft | reviewed | active | retired`
- `title`
- `statement`
- `inputSpec`
- `outputSpec`
- `examples`
- `constraints`
- `judgeSpec`
- `starterCode`
- `solutionOutline`
- `knowledgeTags`
- `patternTags`
- `attribution`
- `createdAt`
- `updatedAt`

规则：

- 只有 `reviewStatus="active"` 且 `licenseStatus` 允许本地展示/改写的题目可进入学生侧专项练习匹配。
- `knowledgeTags` 必须至少包含一个合法课程事实源知识节点引用。
- 平台原始标签只能保存为审核参考字段，不能直接参与产品匹配。
- 不做运行时抓题，不做外站链接推荐，不做 LLM 现场出题。
- `canonicalHash` 由规范化后的 `statement + starterCode + judgeSpec` 计算 SHA-256；导入时如果命中已有哈希，应进入审核冲突处理，不能直接创建另一条 `active` 题。
- 跨平台近似重复但哈希不同的题目可先保留为 `draft`，由人工审核决定合并、退役或改写后激活。

#### 6.3 专项练习任务模型

新增专项练习任务表，表达一次薄弱点到已导入题源的转化关系。

建议字段：

- `id`
- `learning_session_id`
- `learning_path_node_id`：任务归属展示分组；不作为匹配硬阀门。
- `weakness_list_version_id`
- `weakness_point_id`
- `imported_problem_id`
- `status`: `not_started | in_progress | passed | failed`
- `match_reason`
- `match_score`
- `created_at`
- `updated_at`

约束：

- `(weakness_list_version_id, weakness_point_id, imported_problem_id)` 唯一。
- 同一版本、同一薄弱点、同一题源重复转化时返回已有任务的当前状态，不修改任务状态、不清空提交记录、不重新排序。
- 不同 `weakness_list` 版本命中同一道题时允许创建新任务。
- 重做同一任务应创建新的 code_lab submission / judge record，不新建专项练习任务。
- 专项练习任务不进入 `currentLearningPack.resources`，不影响学习包版本、学习节点状态或 `nextAction`。

#### 6.4 匹配服务

新增专项练习匹配/转化服务：

```text
POST /learning-sessions/{session_id}/path-nodes/{node_id}/resource-studio/items/weakness_list/versions/{version_id}/weakness-points/{weakness_point_id}/practice-tasks
```

匹配流程：

1. 校验 `weakness_list` 版本属于该学习会话和学习节点。
2. 校验 `weakness_point_id` 存在且包含 `knowledgeTags`。
3. 从外部题源导入池召回 `active` 且 `knowledgeTags` 有交集的 code_lab 化题目。
4. 使用确定性标签分数排序，Phase 5 不引入学生水平难度适配：
   - `knowledgeScore = |weakness.knowledgeTags ∩ problem.knowledgeTags|`
   - `patternScore = |weakness.patternTags ∩ problem.patternTags|`
   - `nodeScore = 1` 当题源显式标注当前 `learning_path_node_id` 或当前节点 `course_fact_node_id`，否则为 `0`
   - `matchScore = knowledgeScore * 10 + patternScore * 3 + nodeScore`
   - 同分时按 `updatedAt DESC, importedProblemId ASC` 稳定排序。
5. 如果没有匹配题，返回 **薄弱点练习转化失败**，不创建任务。
6. 对前 N 个匹配题创建或返回专项练习任务。

错误码建议：

- `RESOURCE_STUDIO_PRACTICE_WEAKNESS_POINT_NOT_FOUND`
- `RESOURCE_STUDIO_PRACTICE_NO_ACTIVE_PROBLEM_MATCH`
- `RESOURCE_STUDIO_PRACTICE_IMPORTED_PROBLEM_NOT_ACTIVE`
- `RESOURCE_STUDIO_PRACTICE_IMPORTED_PROBLEM_NOT_CODE_LAB`

#### 6.5 专项练习提交与判题

专项练习任务复用 code_lab 判题能力，但要和学习包 `ResourceItem` 解耦。第一阶段采用最小侵入方案 A：

- 判题输入从 `imported_problem.judgeSpec` 和 `starterCode` 构造。
- 在 `CodeLabSubmissionAttempt` 和 `CodeLabSubmission` 上新增 nullable `special_practice_task_id`。
- `resource_item_id` 与 `special_practice_task_id` 必须二选一：学习包 code_lab 使用 `resource_item_id`，专项练习 code_lab 使用 `special_practice_task_id`。
- 既有 code_lab judge pipeline 复用 normalization、attempt、submission、async task 和 judge result 写入逻辑；服务入口负责根据父实体类型加载 `ResourceItem` 或 `SpecialPracticeTask`。
- 通过/失败结果更新专项练习任务状态。
- 结果可以作为弱信号或后续画像分析证据，但不直接改学习路径。

## 前端实施计划

### 1. 类型契约

新增 TypeScript 类型：

- `ResourceStudioView`
- `ResourceStudioItem`
- `ResourceStudioVersion`
- `ResourceStudioResourceType`
- `StudioCitation`
- 每类 content 的辨识联合类型。

不要把这些类型合并进 `LearningResourceItem`。

### 2. ResourcePanel 改造

将右栏从禁用按钮网格改为资源生成工作台：

- 显示六类 item：错题卡点解析、知识结构视图、复习提纲、速记卡片、薄弱点清单、补充讲解卡。
- `knowledge_structure` 直接可打开。
- LLM 类未生成时显示“生成”按钮。
- 已生成时点击打开当前版本。
- 提供显式“重新生成”按钮，创建新版本。
- 展示推荐状态和推荐理由。
- 生成失败显示错误与重试入口。
- `concept_explanation` 展示为补充讲解卡，支持 Agent run 生成中、已完成、失败、取消状态。
- `weakness_list` 每条薄弱点展示 `knowledgeTags`、`patternTags`、转化状态和“生成专项练习”入口。

### 3. 来源阅读面板

学习页左栏成为 citation 可定位的来源阅读面板：

- 参考原文视图展示 Phase 0 加载的结构化知识库分段。
- 认证资料分段只在认证资料加载器完成后展示。
- 每个分段 DOM 带稳定 `data-source-id` 和 `data-segment-id`。
- 引用点击时自动切换到参考原文视图。
- 使用 DOM Range 或安全文本节点重建实现 snippet `<mark>` 高亮。
- snippet 不命中时高亮整个分段。
- 不显示资料研读上传材料。
- 不复制 `personalized_note` 到 source segments。

### 4. 版本历史 UI

1.0 最小 UI：

- 当前版本默认展示。
- 资源菜单提供“历史版本”入口。
- 历史列表显示版本号、创建时间、生成来源。
- 点击历史版本只读查看。
- 1.0 不提供删除历史版本。

### 5. 学习页主体区专项练习 Tab

学习页主体区新增 **专项练习** Tab，用于展示由 `weakness_list` 转化产生的专项练习任务。

规则：

- 专项练习 Tab 与资料研读、Code Lab 等主体工作区入口并列。
- 专项练习 Tab 只展示由 `weakness_list` 转化产生的专项练习任务，不主动推荐题源。
- 专项练习 Tab 不是通用题库浏览器，不提供自由筛题、选难度或搜索外部题源入口。
- ResourceStudio 面板中的 `weakness_list` 条目仍负责触发转化动作；转化后的任务进入专项练习 Tab。

专项练习列表形态：

- 按学习节点分组。
- 当前学习节点分组默认展开。
- 其他节点分组折叠展示未完成数量。
- 同一道已导入题源如果被多个薄弱点命中，可在不同节点分组下各自展示任务引用。
- 转化失败的薄弱点显示失败原因和重试入口，但不展示外部链接。

## 测试计划

### 后端

- `GET resource-studio` 返回六类 item。
- 未生成 LLM 类 item 时 `currentVersion=null`。
- `knowledge_structure` 可直接返回确定性视图。
- `POST review_outline versions` 成功创建 version 1。
- 再次 `POST review_outline versions` 创建 version 2，version 1 保留。
- `concept_explanation` 通过 Agent runtime 创建 ready version，失败或取消时不创建版本。
- `weakness_list` 生成后结构层注入 `weaknessPointId`。
- `weakness_list` 缺少 `knowledgeTags` 时校验失败且不创建版本。
- 生成失败不创建版本。
- 同一节点同一类型并发生成冲突返回 409 或被服务层拒绝。
- 学习页 resource studio 不能读取资料研读材料。
- Phase 0 未启用认证资料时，citation 只包含结构化知识库来源。
- 若启用认证资料，citation 可包含认证资料来源且必须通过认证资料加载器校验。
- code_lab 失败创建新的 `mistake_analysis` studio version。
- code_lab 多次失败保留多个 `mistake_analysis` 历史版本，当前版本为最新。
- 旧 `currentLearningPack.resources` 兼容不回归。
- `GET .../versions` 默认分页，超过最大 limit 时被截断或校验失败。
- node_id 不属于 session 当前 path 时返回 404/409 的稳定错误码。
- LLM 超时不创建版本。
- 外部题源导入池只允许 `active` 题参与专项练习匹配。
- 外部题源题目缺少合法 `knowledgeTags` 时不能进入 `active`。
- `weakness_list` 转化专项练习时，`knowledgeTags` 召回、`patternTags` 排序生效。
- 无匹配 `active` 题时返回薄弱点练习转化失败，不创建任务。
- 同一 `weaknessListVersionId + weaknessPointId + importedProblemId` 重复转化返回已有任务当前状态，不修改任务或提交记录。
- 不同 `weaknessListVersionId` 命中同一题源允许创建新专项练习任务。
- 专项练习提交复用 code_lab 判题，`special_practice_task_id` 与 `resource_item_id` 互斥且必须二选一。

### 前端

- ResourcePanel 展示六类资源工作台 item。
- LLM item 未生成时显示生成按钮。
- 生成成功后打开当前版本。
- 重新生成后历史版本数量增加。
- 生成失败显示重试入口。
- 补充讲解卡展示异步生成中、完成、失败和取消状态。
- 薄弱点清单条目展示匹配标签和专项练习转化入口。
- 薄弱点转化失败时展示受控失败提示，不展示外部题源链接。
- 点击 citation 自动切换到参考原文视图。
- snippet 命中时高亮片段并滚动。
- snippet 不命中时高亮 segment。
- 不展示资料研读上传材料。
- 历史版本列表分页加载。
- 学习页主体区展示专项练习 Tab。
- 专项练习列表按节点分组，当前节点默认展开，其他节点折叠。
- 专项练习 Tab 不提供自由筛题、外部题源搜索或通用题库浏览入口。

### API 契约

- 新增 Pydantic response model 并导出 OpenAPI。
- 前端类型与 OpenAPI 字段命名一致。
- 错误响应继续使用 `error`、`message`、`details` 三字段信封。

## 分阶段落地

### Phase 0：引用基础设施与来源内容层

- 新增知识库正文和 segment schema。
- 新增来源内容加载器。
- 校验 `knowledge_node_refs` 可解析到 source segments。
- 构造 citation 候选集合。
- 明确认证资料是否进入本阶段；若不进入，禁用 `certified_material` citation。

### Phase 1：契约与只读投影

- 后端新增 `resourceStudio` schemas 和路由。
- 实现 `GET resource-studio`，返回六类 item 占位。
- 实现 `knowledge_structure` 确定性视图。
- `GET /workspace` 增加 `resourceStudio` 摘要投影。
- 前端右栏接入只读投影。

### Phase 2：版本模型与手动生成

- 新增辅助资源版本表和迁移。
- 实现 `POST .../versions`、版本列表、版本详情。
- 接入 `review_outline`、`flash_cards`、`weakness_list` LLM 生成。
- `weakness_list` 内容校验后注入 `weaknessPointId`，并保留 `knowledgeTags` / `patternTags`。
- 实现失败不落库、不兜底。
- 实现超时失败、生成中冲突、分页版本列表。
- `concept_explanation` 继续走 Agent runtime 异步生成链路，但结果统一落到 resource studio 版本表。

### Phase 3：Citation 与来源阅读面板

- 后端返回 typed citations。
- 左栏实现参考原文视图、source segment anchors、snippet 高亮和 segment fallback。
- 右栏 citation 点击联动左栏。

### Phase 4：mistake_analysis 迁移兼容

- code_lab 失败创建 `mistake_analysis` studio version。
- `resourceStudio` 暴露当前错题解析和历史版本。
- 保留旧 `currentLearningPack.resources` 兼容。
- 更新 nextAction 推荐读取新模型，确认旧测试不回归。

### Phase 5：专项练习任务

- 新增外部题源导入池、审核状态流转和标签体系。
- 实现 `weakness_list` 到专项练习任务的匹配服务。
- 任务唯一性使用 `weaknessListVersionId + weaknessPointId + importedProblemId`。
- 专项练习任务通过 `special_practice_task_id` 复用 code_lab 判题，但独立于学习包资源列表。
- 学习页主体区增加专项练习 Tab 和节点分组列表；ResourceStudio 面板中的 `weakness_list` 条目保留专项练习转化入口。

### Phase 6：验收收口

- 补后端、前端、OpenAPI、端到端测试。
- 更新 `backend/README.md` 和 `frontend/README.md` 的 API/页面说明。
- 评估是否移除旧 `currentLearningPack.resources` 中的 `mistake_analysis` 兼容暴露；若仍有前端依赖，则保留到下一阶段。

## 风险与控制

- **数据模型扩散**：辅助资源版本不要复用学习包版本，避免归属混乱。
- **LLM 输出污染 citation**：LLM 只能引用结构层提供的 citation IDs。
- **Phase 0 缺失导致后续阻塞**：未完成来源分段加载器和 citation 候选构造前，不得实施依赖 citations 的 LLM 生成。
- **认证资料概念悬空**：未实现认证资料加载器前，禁止返回 `certified_material` citation。
- **同步生成超时**：设置 LLM 调用超时；超时不创建版本，前端展示重试。
- **前端高亮脆弱**：snippet 匹配失败必须降级 segment 高亮。
- **资料研读边界泄漏**：API 层和服务层都不得把用户上传资料作为生成输入。
- **旧闭环回归**：`mistake_analysis` 迁移必须保留现有 code_lab → nextAction → 节点反馈路径。
- **专项练习泛化**：`专项练习` 必须保持“诊断后补强”的产品心智，不能演变成通用题库浏览器或外站题目推荐器。
- **题源治理**：只有 `active` 且合法授权的外部题源题目可以被学生侧匹配，`draft`/`reviewed`/`retired` 均不得进入转化链路。
- **标签漂移**：`knowledgeTags` 必须对齐课程事实源，`patternTags` 只能扩展不能替代 KB 标签。
