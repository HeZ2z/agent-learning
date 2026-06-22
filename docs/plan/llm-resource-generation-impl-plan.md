# LLM 资源生成 Agent 接入实施计划

> **状态**: 已完成（2026-06-22 评估）。LLM 资源生成 Agent 已接入：包级结构化输出、schema 校验、整包 static 回退、五模块支持。后端测试覆盖生成成功/失败/回退路径。

## 目标

在已完成真实建档和 LLM 画像分析接入的基础上，把第一个学习包的非 code_lab 资源从固定模板替换为 LLM 个性化生成内容。

本阶段追求“尽快看到新能力”，但保持 API 契约和学习闭环结构稳定：

- 只生成 `personalized_note`、`knowledge_card`、`practice_quiz` 的内容。
- 不新增资源类型。
- 不改变资源顺序。
- 不改变 `nextAction`。
- 不生成或修改 `code_lab`。
- LLM 失败或输出不合法时整包回退静态兜底资源。

## 当前基线

- `POST /learning-sessions` 创建 `IDLE` 学习会话，`nextAction=submit_profiling`。
- `POST /learning-sessions/{sessionId}/profiling-submissions` 生成初始学生画像、学习路径、学习节点和第一个学习包。
- 初始学习包当前由 `backend/app/services/learning_sessions.py` 中的 `STARTER_RESOURCES` 固定生成。
- `StudentProfile.analysis_provider` 已持久化并通过 `profilingProvider` 投影到学习会话视图。
- `OpenAILLMClient` 已用于画像分析 Agent，后端已有 LLM 调用、JSON 解析、降级和严格模式经验。
- 前端学习页消费后端学习会话投影，不在浏览器内重建业务状态机。

## 领域决策

- **生成内容范围**：LLM 只生成 `personalized_note`、`knowledge_card`、`practice_quiz` 的内容。
- **原子单元**：LLM 资源生成以 `LearningPack` 为原子生成单元。
- **调用方式**：一次 LLM 调用输出整个非 code_lab 资源集合的结构化 JSON。
- **回退策略**：任一调用失败、解析失败或结构校验失败时，整个学习包使用静态兜底资源。
- **来源标记**：`generationSource` 和 `fallbackReason` 挂在 `LearningPack` 上，不复制到每个 `ResourceItem`。
- **结构稳定**：资源类型、顺序、学习节点、`nextAction` 和 code_lab 判题契约全部由后端确定性逻辑控制。
- **前端语义**：`generationSource` 只用于观测和排障展示，不参与前端控制流。

## API 契约变化

`LearningSessionView.currentLearningPack` 增加只读字段：

```json
{
  "learningPackId": "uuid",
  "learningPathNodeId": "uuid",
  "status": "ready",
  "generationSource": "llm",
  "fallbackReason": null,
  "resources": []
}
```

枚举建议：

- `generationSource`: `"llm"` 或 `"static"`
- `fallbackReason`: `null` 或 `"llm_generation_failed"` / `"llm_output_invalid"`

说明：

- `generationSource=llm` 表示本学习包的非 code_lab 资源来自 LLM 包级生成。
- `generationSource=static` 表示本学习包使用静态兜底资源。
- `fallbackReason` 只在静态兜底由 LLM 失败触发时填写。
- `sourceRefs` 仍属于每个 `ResourceItem`，表示知识来源，不表示生成实现来源。

## 后端实施计划

参考 `python-backend`：类型清晰、服务边界明确、路由薄、配置集中、失败早返回、数据库 schema 通过 Alembic 管理。

### 1. 数据模型与迁移

**文件**：

- `backend/app/models/runtime.py`
- `backend/alembic/versions/<new>_add_learning_pack_generation_source.py`
- `backend/sql/alembic_head_<date>_<rev>.sql`

给 `LearningPack` 增加字段：

```python
generation_source: Mapped[str] = mapped_column(
    String(32),
    nullable=False,
    default="static",
)
fallback_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
```

约束建议：

```sql
CHECK (generation_source IN ('static', 'llm'))
CHECK (
  fallback_reason IS NULL
  OR fallback_reason IN ('llm_generation_failed', 'llm_output_invalid')
)
```

迁移要求：

- 旧 `learning_packs` 回填 `generation_source='static'`。
- `fallback_reason` 默认为 `NULL`。
- 用 `uv run alembic upgrade head --sql` 验证 SQL 可渲染。

### 2. 学习会话投影

**文件**：`backend/app/services/learning_sessions.py`

在 `_pack_view()` 增加：

```python
"generationSource": pack.generation_source,
"fallbackReason": pack.fallback_reason,
```

不要把同名字段加到 `_resource_view()`。

测试重点：

- 新建但未建档会话的 `currentLearningPack` 仍为 `null`。
- 建档后学习包返回 `generationSource`。
- `ResourceItem` 响应不包含 `generationSource`。

### 3. ResourceGenerationService 边界

**新文件建议**：`backend/app/services/resource_generation.py`

服务边界保持和 `ProfileAnalysisService` 类似：

```python
from dataclasses import dataclass
from typing import Protocol

@dataclass(frozen=True)
class GeneratedResourceSpec:
    type: ResourceType
    title: str
    summary: str
    content: dict[str, object]
    source_refs: list[str]

@dataclass(frozen=True)
class ResourceGenerationResult:
    resources: list[GeneratedResourceSpec]
    generation_source: Literal["static", "llm"]
    fallback_reason: Literal["llm_generation_failed", "llm_output_invalid"] | None

class ResourceGenerationService(Protocol):
    provider_name: str

    def generate_initial_pack(
        self,
        *,
        profile: StudentProfile,
        learning_node: LearningPathNode,
    ) -> ResourceGenerationResult:
        ...
```

实现：

- `StaticResourceGenerationService`
  - 包装当前 `STARTER_RESOURCES`。
  - 返回 `generation_source="static"`、`fallback_reason=None`。
- `LLMResourceGenerationService`
  - 一次调用 LLM，生成三个非 code_lab 资源。
  - 输出合法则返回 `generation_source="llm"`。
  - 输出失败或不合法时调用静态服务整包回退，并设置 `generation_source="static"`、`fallback_reason`。

不要让路由层 import LLM 细节；路由只负责选择服务实现并传入 `submit_profiling()`。

### 4. LLM 结构化输出契约

LLM 输出只允许包含三个键：

```json
{
  "personalized_note": {
    "title": "string",
    "summary": "string",
    "content": {
      "body": "string",
      "focusPoints": ["string"]
    }
  },
  "knowledge_card": {
    "title": "string",
    "summary": "string",
    "content": {
      "concepts": ["string"],
      "commonPitfalls": ["string"]
    }
  },
  "practice_quiz": {
    "title": "string",
    "summary": "string",
    "content": {
      "questions": [
        {
          "prompt": "string",
          "answer": "string",
          "explanation": "string"
        }
      ]
    }
  }
}
```

校验规则：

- 必须包含三个资源。
- 不能包含 `code_lab`。
- 不能包含未知资源类型。
- 每个资源必须有非空 `title`、`summary`、`content`。
- `source_refs` 不由 LLM 自由生成；V1 统一使用当前前序遍历知识锚点，例如 `KB/tree/preorder_recursive`。
- 文本字段做长度上限，避免异常大响应写入数据库。
- 不合法输出整体丢弃，不能部分合并。

### 5. 接入建档流程

**文件**：`backend/app/services/learning_sessions.py`

当前 `_create_initial_learning_graph()` 使用 `STARTER_RESOURCES` 创建学习包。改造目标：

- 函数接收 `resource_generation: ResourceGenerationService`。
- 先创建 `LearningPath`、`LearningPathNode`。
- 调用 `resource_generation.generate_initial_pack(profile=profile, learning_node=node)`。
- 创建 `LearningPack` 时写入：
  - `generation_source=result.generation_source`
  - `fallback_reason=result.fallback_reason`
- 按固定顺序创建资源：
  1. `personalized_note`
  2. `knowledge_card`
  3. `practice_quiz`
  4. `code_lab`
- 前三个来自生成结果。
- `code_lab` 继续来自确定性静态定义。

注意事务边界：

- 建档提交、画像、路径、学习包、资源项应在一个事务中提交。
- LLM 调用失败不能让建档接口失败，除非未来显式增加严格模式。
- LLM 输出不合法不能写入部分资源。

### 6. 配置与依赖注入

**文件**：

- `backend/app/core/config.py`
- `backend/app/api/routes/learning_sessions.py`

新增配置建议：

```python
resource_generation_provider: Literal["llm", "static"] = "llm"
```

选择规则：

- `llm`：优先 LLM，失败整包回退 static。
- `static`：直接使用静态资源，便于测试和本地稳定开发。

保留当前 `profile_analysis_provider` 语义，不混用两个 provider。

路由层新增依赖函数，例如：

```python
def get_resource_generation_service(
    settings: Settings = Depends(get_settings),
) -> ResourceGenerationService:
    ...
```

### 7. 后端测试

建议新增 `backend/tests/test_resource_generation.py`：

- `StaticResourceGenerationService` 返回三个非 code_lab 资源。
- LLM 成功时返回 `generation_source="llm"`。
- LLM 输出 markdown code block 可解析。
- LLM 输出缺字段时整包回退 static，`fallback_reason="llm_output_invalid"`。
- LLM 客户端异常时整包回退 static，`fallback_reason="llm_generation_failed"`。
- LLM 输出包含 `code_lab` 或未知资源类型时整体丢弃。

更新 `backend/tests/test_learning_session_api.py`：

- 建档后 `currentLearningPack.generationSource == "llm"` 的成功路径。
- LLM 失败建档仍成功，`generationSource == "static"`，`fallbackReason == "llm_generation_failed"`。
- 非 code_lab 三个资源内容不同于固定模板时仍保持资源类型和顺序。
- code_lab 资源内容、判题契约和 `nextAction` 不变。
- `ResourceItem` 投影不暴露 `generationSource`。
- 现有 code_lab、节点反馈、画像来源测试继续通过。

## 前端实施计划

参考 `build-web-apps:react-best-practices`：避免浏览器业务状态机、避免多余请求瀑布、用事件触发更新、保持条件渲染清晰、不要引入无必要依赖。

### 1. 类型更新

**文件**：`frontend/src/lib/types.ts`

```ts
export type LearningPackGenerationSource = 'static' | 'llm';

export type LearningPackFallbackReason =
  | 'llm_generation_failed'
  | 'llm_output_invalid';

export interface LearningPackView {
  learningPackId: string;
  learningPathNodeId: string;
  status: string;
  generationSource?: LearningPackGenerationSource;
  fallbackReason?: LearningPackFallbackReason | null;
  resources: LearningResourceItem[];
}
```

字段保持 optional，兼容旧后端或测试 fixture。

### 2. 学习页只读展示

**文件**：`frontend/src/pages/LearnPage.tsx`

在当前学习包摘要区域展示包级来源：

- `generationSource === 'llm'`：显示“资源生成：LLM 个性化”
- `generationSource === 'static' && fallbackReason`：显示“资源生成：静态兜底”
- 无字段：不显示或显示“资源生成：未提供”

约束：

- 不根据 `generationSource` 改变可用动作。
- 不根据 `generationSource` 改变 `nextAction` 展示。
- 不遍历 resources 推断来源。
- 使用已有 `learningSession` 投影，不额外请求。
- 条件渲染继续用 ternary，不使用 `&&` 裸条件。

### 3. 路径页摘要展示

**文件**：`frontend/src/pages/PathPage.tsx`

在学习包摘要中可展示相同包级来源，帮助演示和排障。

保持展示组件简单，不为 V1 引入全局状态或数据获取库。

### 4. 前端测试

更新 `frontend/src/app/App.test.tsx` 或相关页面测试：

- fixture 包含 `generationSource="llm"` 时页面能渲染。
- `generationSource="static"` 且 `fallbackReason` 存在时页面能渲染静态兜底提示。
- 缺失该字段时不报错。
- 学习页仍由 `nextAction` 控制节点反馈、code_lab、完成态展示。

## 验证清单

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

真实链路验收：

1. 创建学习会话，确认 `nextAction=submit_profiling`。
2. 提交建档问卷。
3. 读取学习会话，确认当前学习包包含固定四类资源，顺序不变。
4. 确认 `currentLearningPack.generationSource=llm`。
5. 确认 `personalized_note`、`knowledge_card`、`practice_quiz` 内容体现学生画像。
6. 确认 `code_lab` 仍是前序遍历固定任务。
7. 提交 code_lab，通过或失败路径仍能进入既有闭环。
8. 临时让 LLM 失败，确认建档仍成功，`generationSource=static`，`fallbackReason=llm_generation_failed`。
9. 前端学习页和路径页能展示生成来源，但动作流仍由 `nextAction` 驱动。

## 暂不做

- 不做新资源类型。
- 不做新学习节点。
- 不做多模块动态路径规划。
- 不让 LLM 生成 code_lab。
- 不做逐资源回退。
- 不做逐资源 `generationSource`。
- 不新增前端状态管理库。
- 不新增资料研读页面。（**已在后续迭代中实现**——当前项目已有独立资料研读页。）
- 不暴露模型名称、prompt 或 token 细节到前端 API。

## 完成标准

- 建档后可以看到 LLM 个性化资源内容。
- 学习包级 `generationSource` / `fallbackReason` 可观测。
- LLM 失败时整包静态回退，建档闭环不中断。
- 资源类型、顺序、`nextAction` 和 code_lab 判题契约不变。
- 后端 pytest 和 Alembic SQL 渲染通过。
- 前端 typecheck、lint、test、build 通过。
- `CONTEXT.md`、API 投影、代码行为和测试一致。
