# Implementation Plan: 课程事实源驱动学习包结构

> **状态**: 核心已完成 / 待收尾（2026-06-22 评估）。Phase 1-4（typed anchor、模块名移除、懒生成 open_node、code_case seam 回归保护）已落地并有测试覆盖。剩余缺口：代码练习题面、starter code、样例、语言选择、运行尝试这条纵切尚未实现。
>
> 本计划承接 `CONTEXT.md` 和 ADR-0022：学习包结构由课程事实源资源模板引用决定，先落 typed anchor 和静态校验，再移除模块名硬编码，最后实现学习节点打开时懒生成学习包。

## 目标

把当前“按 `node.module == "tree_binary_tree"` 判断 `CODE_LAB` / `CODE_CASE`”的隐性事实源，替换为课程事实源加载阶段产出的 typed `ResourceTemplateAnchor`。

1. `CourseFactLoader` 解析 `resourceTemplateRefs`，产出 `template_anchor: Optional[ResourceTemplateAnchor]`。
2. 11 个 `1.0 路径节点样本集` 启动时必须校验出非空 anchor。
3. 学习包生成和路径规划消费 typed anchor，不再解析原始字符串，也不按模块名推断资源类型。
4. 后续再把学习包生成时机从“路径生成/推进预生成”收敛为“当前推荐节点即时生成 + 其他节点打开时懒生成”。

## 当前事实

- `backend/app/services/course_fact_loader.py` 已加载 `node.yaml`，字段包括 `resource_template_refs` 和 `practice_config_ref`。
- 当前 loader 对 `resource_template_refs` 和 `practice_config_ref` 的校验仍是 deferred。
- `backend/app/services/path_planning.py#create_learning_pack_for_node()` 当前根据 `node.module == "tree_binary_tree"` 添加 `ResourceType.CODE_LAB`，否则添加 `ResourceType.CODE_CASE`。
- `backend/app/services/resource_generation.py#generate_initial_pack()` 负责生成 note/card/quiz，不应负责决定强结构化代码资源类型。
- ADR-0022 已确认：`resourceTemplateRefs` 1.0 只作为学习包结构锚点，不读取模板文件、不解析模板内容、不缓存模板。
- `code_case` 的节点完成事实来自节点练习提交和节点练习通过门禁，不来自学习包资源完成按钮。

## 非目标

- 不实现完整资源模板渲染系统。
- 不在 `CourseFactLoader` 中打开模板文件或解析模板内容。
- 不把 `practice_config_ref` 暴露成学生可见 `sourceRefs`。
- 不允许学习包生成器在 `template_anchor=None` 时兜底生成无强结构化代码资源的学习包。
- 不改变 11 个路径节点集合、排序规则或 `code_case` / `code_lab` 的练习评分语义。

## 阶段 1：Typed Anchor 契约与课程事实源静态校验

### 1.1 新增课程事实源层轻量类型

在 `backend/app/services/course_fact_loader.py` 中新增：

```python
class CourseResourceType(str, Enum):
    CODE_LAB = "code_lab"
    CODE_CASE = "code_case"

class ResourceTemplateAnchor(BaseModel):
    resource_type: CourseResourceType
    template_path: str
```

`CourseFactNode` 保留原始 `resource_template_refs: list[str]`，同时新增加载后字段：

```python
template_anchor: ResourceTemplateAnchor | None = None
```

约束：

- `static/code_lab/...` 映射为 `CourseResourceType.CODE_LAB`。
- `static/code_case/...` 映射为 `CourseResourceType.CODE_CASE`。
- 其他前缀不产生强结构化代码资源；如果出现在 1.0 路径节点里，应作为 schema 错误处理。
- `template_path` 保存原始模板路径字符串。

### 1.2 校验强结构化资源数量

Loader 在启动加载阶段校验：

- 每个节点最多一个强结构化代码资源引用。
- 进入 11 个 `1.0 路径节点样本集` 的节点必须恰好一个 `template_anchor`。
- 非路径节点或纯知识库节点允许 `template_anchor=None`。

已验证当前仓库 `backend/course_fact_source/nodes/**/node.yaml` 数量为 11，`CourseFactLoader.all_nodes()` 当前只返回 1.0 路径节点样本集。因此当前实现可先把所有已加载 `node.yaml` 视为路径节点并要求非空。

如果后续把纯知识库节点也纳入同一个 loader，需要增加 `is_path_node` 或 node category 字段后再放宽。

### 1.3 校验与 practice 配置类型一致

需要读取或复用 `practice_config_ref` 对应的练习配置，校验正式练习项中强结构化类型与 `template_anchor.resource_type` 一致。

实现方式先保持低耦合：

- 在 `PracticeConfigLoader` 已存在的情况下，由 `CourseFactLoader` 调用它的只读解析接口或抽出共享解析函数。
- 如果当前 practice 配置加载器还不能按 ref 查配置，先新增最小 `load_practice_config_by_ref(ref)`。
- 校验目标只覆盖 `code_lab` / `code_case` 类型一致，不校验题目内容。

错误示例：

- `resourceTemplateRefs: ["static/code_case/..."]` 但 practice item 类型是 `code_lab`。
- `resourceTemplateRefs: ["static/code_lab/..."]` 但 practice item 类型是 `code_case`。
- practice 配置没有任何 `code_lab` 或 `code_case` 正式练习项。
- practice 配置有多个 `code_lab` / `code_case` 正式练习项。

### 1.4 可机械校验的显式错配

1.0 先做可机械校验，不做复杂语义推断：

- `node_id` 与目录路径一致。
- `knowledge_node_refs` 非空且以 `KB/` 开头。
- `resourceTemplateRefs` 的白名单前缀合法。
- `practice_config_ref` 指向可解析配置。
- `template_anchor.resource_type` 与 practice 配置强结构化练习项类型一致。

如果需要检查“快速排序节点不能挂 heap_sort 模板”，优先使用可机械验证的显式映射，而不是只靠测试守住已知 11 个节点：

- 若当前命名规律稳定，先用 `node_id` 最后一段和 `template_path` 最后一段的显式映射表校验。
- 若命名规律不稳定，应要求课程事实源补充显式主题键或模板映射字段，再启动校验。
- 不能把“无法验证语义一致性”的节点当作通过，否则未来新增节点时会重新引入双事实源风险。

### 1.5 阶段 1 测试

新增或更新后端测试：

- 合法 11 节点加载成功，并且每个节点 `template_anchor` 非空。
- `static/code_lab/...` 映射为 `code_lab`。
- `static/code_case/...` 映射为 `code_case`。
- 缺失强结构化模板引用时启动校验失败。
- 多个 `static/code_lab/...` / `static/code_case/...` 引用时启动校验失败。
- 未知强结构化模板前缀失败。
- `resourceTemplateRefs` 与 `practice_config_ref` 类型冲突失败。
- `template_anchor=None` 只允许非路径节点；当前 loader 的路径节点不允许。

## 阶段 2：移除模块名硬编码

### 2.1 PathPlanning 输出携带节点 ID 或 CourseFactNode 引用

当前 `PlannedNodeSpec` 不包含 `node_id`，持久化后的 `LearningPathNode` 也只保留 module/title/knowledge refs。要从 typed anchor 生成学习包，需要有稳定方式回到课程事实源节点。

推荐最小改动：

```python
@dataclass(frozen=True)
class PlannedNodeSpec:
    node_id: str
    position: int
    ...
```

同时确认 `LearningPathNode` 是否已有可存放 `node_id` 的字段：

- 如果已有字段，直接写入。
- 如果没有字段，优先新增 `course_fact_node_id` 或 `node_id` 字段，并补 Alembic 迁移。
- 如果短期不想迁移，可在 `planning_context` 中存储 `courseFactNodeId`，但这只是过渡方案，不建议长期使用。

计划建议：新增显式 `course_fact_node_id` 字段，因为学习包懒生成需要稳定查回课程事实源，不能依赖 title/module 反查。

### 2.2 学习包生成器接收 typed anchor

`create_learning_pack_for_node()` 当前只有 `LearningPathNode`，需要查回对应 `CourseFactNode`：

```python
fact_node = course_fact_loader.get_node(node.course_fact_node_id)
anchor = fact_node.template_anchor
if anchor is None:
    raise RuntimeError("learning pack generation requires template_anchor")
```

然后由学习包生成层显式映射：

```python
COURSE_TO_RUNTIME_RESOURCE_TYPE = {
    CourseResourceType.CODE_LAB: ResourceType.CODE_LAB,
    CourseResourceType.CODE_CASE: ResourceType.CODE_CASE,
}
```

强结构化资源的 `source_refs`：

- 至少包含 `anchor.template_path`。
- 同时包含 `fact_node.knowledge_node_refs`。
- 不包含 `practice_config_ref`。

### 2.3 移除 `node.module == "tree_binary_tree"`

删除 `create_learning_pack_for_node()` 中按模块选择资源类型的分支。

保留差异只来自 `anchor.resource_type`：

- `code_lab`：标题可为 `{node.title}函数补全`，content 保留当前最小字段或后续从模板实例化。
- `code_case`：标题可为 `{node.title}代码案例`，content 保留当前最小字段或后续从模板实例化。

注意：本阶段不实现模板文件内容读取，content 仍可以使用静态最小结构，但资源类型和 source refs 必须来自 anchor。

### 2.4 resource_generation.py 参数收口

`generate_initial_pack()` 只生成 note/card/quiz，不决定强结构化代码资源。

建议收口：

- 保留 `learning_node_title`、`module`、`knowledge_node_refs`。
- `source_refs` 对普通展示资源应来自 `knowledge_node_refs`。
- 移除或避免新增 `resourceTemplateRefs` 参数。
- 不再使用默认 `"二叉树前序遍历"` / `"tree_binary_tree"`，测试应覆盖显式传参。

### 2.5 阶段 2 测试

新增或更新后端测试：

- tree 节点的 code resource 类型来自 `template_anchor=code_lab`。
- shallow 节点的 code resource 类型来自 `template_anchor=code_case`。
- 改变 module 不改变资源类型，改变 anchor 才改变资源类型。
- 强结构化资源 `source_refs` 包含 `template_path` 和知识节点引用。
- `practice_config_ref` 不出现在资源项 `source_refs`。
- `template_anchor=None` 传入学习包生成时抛前置条件错误。
- `rg "module == \"tree_binary_tree\"|ResourceType.CODE_LAB.*tree_binary_tree"` 不再命中资源类型决策逻辑。

## 阶段 3：初始学习包生成范围收紧

### 3.1 路径生成只生成当前推荐节点学习包

当前 `create_learning_path_and_pack()` 已经只给第一个节点生成学习包。需要把文档和实现语义改成：

- 第一个节点必须对应 `nextActionTargetNodeId`。
- 只为这个节点生成学习包。
- 后续节点只持久化路径节点，不生成 pack。

已验证当前 `backend/app/services/practice_submissions.py` 在节点练习达标后会 `_unlock_next_mainline_node()`，并立即调用 `create_learning_pack_for_node()` 预生成下一节点 pack，同时更新 `session.current_learning_pack_id`。阶段 3 必须删除这段预生成行为，改为只解锁下一节点、更新节点状态和 nextAction；下一节点 pack 只能在打开该节点时生成。

### 3.2 学习包生成失败归因

路径生成阶段如果首推节点学习包失败：

- 诊断提交 / 路径生成动作失败。
- 不写入半成品 pack。
- 不把节点标成 `in_progress`。

后续懒生成阶段失败归因到节点打开动作。

### 3.3 阶段 3 测试

- 路径生成后只有首推节点有 learning pack。
- 其他 locked/available 节点没有 pack。
- 完成节点不会预生成下一节点 pack，`practice_submissions.py` 中达标后调用 `create_learning_pack_for_node()` 的逻辑被移除。
- 下一步动作仍正确指向第一个未完成主线节点。

## 阶段 4：学习节点打开时懒生成

### 4.1 后端 open-node 动作原子化

已验证当前端点存在：`POST /learning-sessions/{session_id}/path-nodes/{node_id}/open`，实现入口为 `backend/app/api/routes/learning_sessions.py#open_learning_path_node()`，服务层入口为 `open_path_node()`。

行为改为：

1. 校验节点属于当前学习会话。
2. 校验节点可进入。
3. 查询当前节点是否已有 ready learning pack。
4. 如果没有，调用 `create_learning_pack_for_node()` 同步生成。
5. 生成成功后，才允许节点状态从 `available` 或 `skipped` 变为 `in_progress`。
6. 生成失败时，动作失败，节点保持原状态，前端仍停留路径页。

不创建 `AsyncTask`，不返回轮询状态。

### 4.2 错误模型

建议新增或复用稳定错误码：

- `LEARNING_PACK_GENERATION_FAILED`：学习包内容生成或实例化失败。
- `COURSE_FACT_INVALID` 不应在运行期正常出现；静态 schema 错误应启动失败。

节点打开失败应是同步业务错误。HTTP 状态可按现有 API 错误映射规则选择：

- 409：节点状态不允许打开。
- 503：资源生成能力不可用。
- 500：课程事实源不变量被破坏或调用方错误。

具体状态码以现有 `app/api/error_codes.py` 分层为准，计划不强行新增不一致的错误族。

### 4.3 前端路径页处理

已验证当前前端行为：

- `PathPage.tsx` 里的推荐 CTA 和节点按钮都是 `<a href="#/path/{nodeId}">`，会先跳转到学习页。
- `PathNodeLearningPage.tsx` 在 `useEffect` 中调用 `openPathNode()`，失败时在学习页展示错误和“返回路径页”按钮。

阶段 4 需要把 open 调用前移到路径页：

- `PathPage.tsx` 的推荐 CTA 和节点按钮改为 button/action handler，调用 `openPathNode(sessionId, node.id)`。
- open 成功后调用 `onSessionUpdated(result.data.session)`，再设置 `window.location.hash = "#/path/{nodeId}"`。
- open 失败时留在路径页，在路径页展示可重试错误；不进入 `PathNodeLearningPage`。
- 不进入学习页空状态。
- 不显示“学习包加载中轮询”状态。
- `PathNodeLearningPage.tsx` 不再承担首次 open 的失败状态；它可以保留幂等防御或改为只读取已打开节点的学习工作区，但不能成为打开失败后的承载页面。

### 4.4 阶段 4 测试

后端：

- 打开 available 节点且无 pack 时同步创建 pack，并标记 `in_progress`。
- 打开 available 节点但生成失败时节点仍为 `available`。
- 打开已有 pack 的节点幂等成功。
- 打开 locked 节点仍失败，不生成 pack。
- 不创建 async task。

前端：

- open 成功后进入学习页。
- open 失败留在路径页并可重试。
- 学习页不渲染空 learning pack。

## 阶段 5：`code_case` 完成 seam 回归保护

已验证当前后端存在 `code_case` practice submission 链路：`backend/app/services/practice_submissions.py` 支持同步评分 `code_case`，`backend/app/api/routes/practice.py` 已暴露 `practice-submissions` 端点，测试中已有 `code_case` 作答覆盖。

本计划不重做 `code_case` 练习页，但要补保护，避免资源完成按钮绕过节点练习门禁。

### 5.1 后端约束

- `ResourceType.CODE_CASE` 的资源完成信号只表达资源进度。
- 浅模块节点完成仍只看节点练习提交和节点练习通过门禁。
- `code_case` 练习评分可以产生浅模块错题弱信号，但不能写入错误模式统计，也不能生成错题卡点解析。

### 5.2 测试

- 标记 `code_case` resource completed 不会完成节点。
- code_case practice submission 达标才完成节点。
- code_case 错误只产生待消费弱信号，不产生 mistake_analysis。

## 阶段 6：文档和计划收口

### 6.1 更新旧计划引用

`docs/plan/full-11-node-path-and-course-facts-plan.md` 中仍有过时描述：

- `generate_initial_pack()` 需要传 `resourceTemplateRefs`。
- 可能暗示用 module 决定 code resource。

处理方式：

- 不重写旧计划历史。
- 在顶部加“已被本计划和 ADR-0022 修正”的说明，链接到本计划。

### 6.2 README 索引

更新 `docs/plan/README.md`，把本计划加入当前阶段文档列表。

## 后续缺口：代码练习题面与运行尝试

当前 `GET /learning-sessions/{session_id}/path-nodes/{node_id}/practice` 已让 **节点练习页** 从后端读取 **练习项分值配置**，避免前端硬编码 `quiz_01/code_01/lab_01`。但代码类练习仍只有最小字段：

- `practice.yaml` 的 `code_lab` 当前主要包含 `spec.language` 和 `spec.function_name`。
- `PracticeItemView` 当前只投影 `questions`、`stub` 和 `spec`。
- 前端只能渲染“代码实现”textarea，缺少题目描述、输入输出示例、约束、starter code、语言选择和运行尝试。

这不是前端单点渲染问题，而是 **练习项分值配置** 的题面模型尚未完整定义。后续应补一条独立纵切：

1. 扩展 `practice.yaml` 的代码练习字段：`prompt`、`description`、`language_options`、`starter_code`、`examples`、`constraints`。
2. 扩展 `NodePracticeView / PracticeItemView`，把代码题题面投影给 **节点练习页**。
3. 前端按后端返回的题面渲染类 LeetCode 的布局：左侧题面，右侧语言选择和代码编辑区。
4. 新增运行尝试动作，例如 `POST /learning-sessions/{session_id}/path-nodes/{node_id}/practice-runs`。
5. `practice-runs` 只服务练习页交互：可运行样例或自定义输入，不计分、不推进节点、不写画像。
6. 正式节点完成仍只由 `POST /practice-submissions` 和 **节点练习通过门禁** 决定。

该缺口不阻塞 typed anchor 和懒生成学习包落地，但会影响 1.0 演示中代码题的可理解性和可操作性。

## 推荐提交切片

### Commit 1：typed anchor + loader validation

包含：

- `CourseResourceType`
- `ResourceTemplateAnchor`
- `CourseFactNode.template_anchor`
- 白名单前缀/数量/非空校验
- practice config 类型一致校验
- loader 单元测试

验收：

```powershell
cd backend
uv run pytest tests/test_course_fact_loader.py
```

### Commit 2：path node stores course fact node id

包含：

- `PlannedNodeSpec.node_id`
- `LearningPathNode.course_fact_node_id` 或等价显式字段
- Alembic 迁移
- 路径规划和投影测试

验收：

```powershell
cd backend
uv run pytest tests/test_path_planning.py
uv run alembic upgrade head --sql
```

### Commit 3：pack generation consumes anchor

包含：

- `create_learning_pack_for_node()` 查 fact node
- 课程轻量类型到运行时 `ResourceType` 显式映射
- 删除 module 硬编码
- 强结构化资源 source refs 修正
- resource generation 默认参数收口

验收：

```powershell
cd backend
uv run pytest tests/test_resource_generation.py tests/test_learning_session_api.py tests/test_path_planning.py
```

### Commit 4：lazy open-node pack generation

包含：

- open-node 动作原子化
- 失败保持 available
- 成功后标记 in_progress
- 不创建 async task
- 前端打开节点等待成功再跳转

验收：

```powershell
cd backend
uv run pytest
cd ..\frontend
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

### Commit 5：code_case completion seam regression

包含：

- 资源完成不完成浅模块节点的回归测试
- code_case practice 达标完成节点测试
- 浅模块弱信号边界测试

验收：

```powershell
cd backend
uv run pytest
```

## 风险和处理

- **风险：practice config loader 现在不是独立可复用接口。** 先抽最小只读解析函数，不引入新服务层。
- **风险：LearningPathNode 缺少 course fact node id 需要迁移。** 推荐加显式字段，不用 title/module 反查，避免懒生成时不稳定。
- **风险：旧测试依赖 tree module 自动生成 CODE_LAB。** 更新测试为依赖 `template_anchor`，不要继续断言模块名。
- **风险：source refs 变化影响前端展示。** 前端应只展示来源引用，不解析其语义；若有硬编码 `KB/` 假设，需要同步去掉。
- **风险：打开节点失败 UI 没有现成错误位。** 路径页使用现有 toast/banner 错误展示，先不设计学习页半状态。
- **风险：Phase 5 依赖 `code_case` practice submission 链路。** 当前已验证后端链路存在；如果执行时发现前端练习页未完整渲染 `code_case`，Phase 5 需要拆成“前端 code_case 提交补齐”和“completion seam 回归保护”两个提交。

## 最终验收标准

- 后端启动时会校验 11 个路径节点都有非空 typed `template_anchor`。
- 课程事实源中的强结构化资源类型只由 `static/code_lab/...` / `static/code_case/...` 白名单前缀产生。
- `resourceTemplateRefs` 与 `practice_config_ref` 类型冲突会在启动/CI 阶段失败。
- 学习包生成器不接受 `template_anchor=None`。
- 学习包中的 `CODE_LAB` / `CODE_CASE` 不再由模块名决定。
- 路径生成后只为 `nextActionTargetNodeId` 节点生成学习包。
- 其他节点打开成功后才生成学习包并进入学习页；失败留在路径页，节点保持 `available`。
- 完整后端 pytest、前端 lint/typecheck/test/build、Alembic SQL 渲染通过。
