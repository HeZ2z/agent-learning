# 1.0 全量 11 节点路径与课程事实源建设计划

> **状态**: 已完成（2026-06-22 评估）。`CourseFactLoader.node_count == 11` 通过测试断言，`PathPlanningService` 生成全量 11 节点路径，后端 329 测试覆盖五模块完整性、节点唯一性、source refs 完整性。学习包结构生成的最新实现口径以 [课程事实源驱动学习包结构实施计划](./course-fact-driven-learning-pack-structure-plan.md) 为准：`resourceTemplateRefs` 先产出 typed `ResourceTemplateAnchor`，学习包生成消费 anchor，不再把 `resourceTemplateRefs` 或模块名直接传给 `generate_initial_pack()`。

## 目标

把 1.0 主路径从当前单节点 preorder stub 扩展为可验收的全量 11 节点学习路径。路径规划仍保持规则化：全量生成节点，学生画像和诊断结果只影响排序、推荐位、节点状态初始化和路径理由，不裁剪节点集合。

本计划自身包含以下已冻结决策，并由 ADR-0021 记录其理由：字符串退出 1.0 主路径模块，查找进入；1.0 主路径模块固定为线性表、栈与队列、树与二叉树、查找、排序。

## 当前事实

- `PathPlanResult.nodes` 已经是 list，架构上支持从 1 个节点扩展到 11 个节点。
- 当前 `RuleBasedPathPlanningService` 仍固定返回一个 `tree_binary_tree / 前序遍历` 节点。
- 当前主学习包资源生成只使用画像摘要、薄弱模块和卡点类型，`sourceRefs` 仍主要固定到 `KB/tree/preorder_recursive`。
- 当前课程事实源只覆盖很窄的 preorder 纵切，尚不足以支撑五个主路径模块的诊断、路径、资源模板和练习验收。
- 1.0 的路径节点样本集固定为 11 个节点：线性表 2 个、栈与队列 2 个、树与二叉树 3 个、查找 2 个、排序 2 个。
- 当前 `ResourceType` 还没有 `CODE_CASE`；浅模块的 `code_case` 在练习评分层已经存在，但资源展示层需要把它作为新的 `ResourceType` 贯通到 API、前端和资源生成。

## 节点样本集

| 模块 | 节点 | 覆盖深度 | 展示层资源类型 | 练习层 item 类型 |
| --- | --- | --- | --- | --- |
| 线性表 | 顺序表基础操作 | 浅模块覆盖 | `CODE_CASE` | `code_case` |
| 线性表 | 单链表基础操作 | 浅模块覆盖 | `CODE_CASE` | `code_case` |
| 栈与队列 | 栈与括号匹配 | 浅模块覆盖 | `CODE_CASE` | `code_case` |
| 栈与队列 | 队列与层次遍历 | 浅模块覆盖 | `CODE_CASE` | `code_case` |
| 树与二叉树 | 前序遍历 | 深模块纵切 | `CODE_LAB` | `code_lab` |
| 树与二叉树 | 中序/后序遍历 | 深模块纵切 | `CODE_LAB` | `code_lab` |
| 树与二叉树 | 线索二叉树 | 深模块纵切 | `CODE_LAB` | `code_lab` |
| 查找 | 顺序查找/折半查找 | 浅模块覆盖 | `CODE_CASE` | `code_case` |
| 查找 | 二叉排序树入门 | 浅模块覆盖 | `CODE_CASE` | `code_case` |
| 排序 | 快速排序 | 浅模块覆盖 | `CODE_CASE` | `code_case` |
| 排序 | 堆排序 | 浅模块覆盖 | `CODE_CASE` | `code_case` |

## 实施范围

### 必做

- 建立 11 个路径节点的课程事实源定义，包括模块、标题、前置依赖、知识节点引用、source refs、资源模板锚点和练习配置。
- 将诊断题库扩展到 18 道题，分配为线性表 4 道、栈与队列 3 道、查找 4 道、树与二叉树 4 道、排序 3 道。
- 将 `RuleBasedPathPlanningService` 从单节点 stub 改为全量 11 节点输出。
- 让路径规划根据学生画像和诊断结果生成稳定排序、首个推荐节点和可解释 rationale。
- 确保路径持久化能够创建 11 个 `LearningPathNode`，第一个可学节点为 `available`，其余节点按前置依赖和排序初始化为 `locked` 或后续可解锁状态。
- 为当前推荐节点生成学习包，深模块使用 `code_lab`，浅模块使用 `code_case`。
- 补充后端测试，锁定五模块覆盖、11 节点数量、节点顺序、状态初始化、source refs 完整性和诊断题覆盖。

### 暂不做

- 不做按学生裁剪节点集合。
- 不做 LLM 决定路径结构。
- 不做完整王道 8 章覆盖。
- 不把字符串、图、散列表、并查集加入 1.0 主路径。
- 不要求四个浅模块接入 Piston 判题链路。
- 不先引入向量库作为路径规划前置条件。

## 推荐实施顺序

### Phase 1: 课程事实源骨架

- 设计 course fact schema 的最小可用字段：`module`、`nodeId`、`title`、`knowledgeNodeRefs`、`prerequisiteNodeIds`、`resourceTemplateRefs`、`practiceConfigRef`。
- 沿用 `backend/course_fact_source/` 目录，按 `nodes/{module}/{node_id}/` 布局，每个节点一个 YAML 定义文件，并保留现有 `practice.yaml` 风格的模块内资源定义。
- 补齐 11 个路径节点定义。
- 为每个节点提供至少一个稳定 source ref。
- 增加 integrity tests：节点 ID 唯一、模块合法、前置依赖存在、source refs 存在、练习配置存在。
- 同步把浅模块资源展示层的 `ResourceType` 扩成 `CODE_CASE`，并同步 API 投影、前端类型和 `resource_generation.py` 的资源规格。

### Phase 2: 诊断题库扩展

- 按 `4/3/4/4/3` 补齐半固定诊断题。
- 每个主路径模块至少有 1 道 easy 题。
- 树与二叉树保留 easy、medium、hard 覆盖，用于深模块补救/强化判断。
- 查找题优先覆盖顺序/折半查找和 BST，不把散列表放入 1.0 题库。
- 更新诊断选题测试，保证一次选 8 道时五模块保底加 3 道加权补题。

### Phase 3: 路径规划全量 11 节点

- 将 `RuleBasedPathPlanningService.plan()` 改为输出 11 个 `PlannedNodeSpec`。
- 1.0 的排序输入只看 `weak_modules` 和 `knowledge_point_mastery`，其中 `weak_modules` 是主排序信号，`knowledge_point_mastery` 用来打破同级节点的先后；`stuck_point_types` 和 `path_planning_hints` 只作为 rationale 文案和人工提示，不直接决定排序。
- 默认排序应满足基础依赖：线性表先于栈/队列，栈/队列先于树遍历，树遍历先于线索二叉树和 BST，查找与排序节点可按掌握度和前置关系微调，但不得删除节点。
- 学生画像和诊断结果只调整排序权重、推荐节点和 rationale，不删除节点。
- `PathPlanResult.rationale` 应解释推荐顺序和首个可学节点，而不是只说明单个 preorder 节点。

### Phase 4: 路径持久化和学习包生成

- 更新 `create_learning_path_and_pack()`，支持持久化 11 个节点。
- 当前学习包只为推荐节点生成，不为 11 个节点一次性生成全部学习包。
- 深模块节点生成 `CODE_LAB` / `code_lab`；浅模块节点生成 `CODE_CASE` / `code_case`。
- `LearningSession.current_learning_path_id` 指向完整路径，`current_learning_pack_id` 指向当前推荐节点的学习包。
- 更新投影和测试，确保路径页能看到完整 11 节点地图。
- 定义节点推进时机：学生完成当前节点后，在节点完成/推进动作中同步创建下一推荐节点的学习包，而不是等待后续人工定时任务或未定义的 nextAction。

### Phase 5: 资源生成上下文补强

- 先接结构化课程事实源和资源模板，不把 embedding/RAG 作为第一步。
- LLM 资源生成输入增加当前节点的知识节点、source refs、前置依赖摘要和资源模板约束。
- LLM 失败时仍按节点模板静态兜底，不能阻断路径生成。
- `sourceRefs` 由课程事实源提供，不能由 LLM 自由生成。
- `generate_initial_pack()` 需要新增明确的课程事实参数，至少包含当前节点的 `sourceRefs`、`knowledgeNodeRefs`、`resourceTemplateRefs` 和模块名，不能继续依赖硬编码 `PREORDER_SOURCE_REFS`。

### Phase 6: 验收与回归

- 后端单元测试覆盖 `RuleBasedPathPlanningService` 输出 11 节点。
- 集成测试覆盖建档、诊断、路径生成后五个模块都出现在路径中。
- 测试第一个节点 `available`，其余节点按规则初始化。
- 测试字符串不再作为合法主路径模块进入路径规划。
- 测试查找模块进入诊断题库、路径节点和浅模块资源模板。
- 保留 preorder code_lab 既有闭环回归。

## 验收标准

- 任意完成建档和快速诊断的学习会话，都生成 11 个路径节点。
- 路径节点覆盖五个主路径模块：线性表、栈与队列、树与二叉树、查找、排序。
- 树与二叉树有 3 个节点，其余四个浅模块各有 2 个节点。
- 字符串不会出现在主路径模块、诊断题分配或路径节点样本集中。
- 当前推荐节点有学习包；学习包资源类型符合深模块/浅模块边界。
- 路径规划 rationale 能说明排序和推荐依据。
- 后端测试和课程事实源 integrity tests 通过。

## 风险和取舍

- 主要成本在课程事实源内容建设，不在路径规划数据结构。
- 11 节点全量生成会让路径页信息密度上升，前端可能需要优化节点地图展示，但这不是路径规划阶段的前置条件。
- 查找模块 1.0 只覆盖顺序/折半查找和 BST，散列表进入后续迭代。
- 浅模块 `code_case` 只能承接基础练习和自检，不应伪装成 `code_lab` 判题结果。

## 建议先做的最小纵切

先完成 Phase 1 和 Phase 3 的最小版本：写出 11 个节点事实源，并让路径规划返回全量 11 节点。完成后再补诊断题库和资源模板，可以最快消除“路径不够”的结构性问题。
