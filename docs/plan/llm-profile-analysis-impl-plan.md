# Implementation Plan: LLM 画像分析接入与画像来源追踪

> **Status (2026-05-28):** 已全部实现（含 Step 10 OpenAI 客户端 + JSON 解析 + markdown 容错 + 截断日志），后端 87 测试 / 前端 13 测试全部通过。

## Overview

本计划把 **画像分析 Agent** 作为第一个 LLM 接入点：保持现有 **动作驱动 API**、`nextAction` 推导和 code_lab 闭环不变，只在初始建档画像生成边界后面切换实现，并把本次画像生成来源持久化到 `StudentProfile`。

目标链路：

```text
POST /api/v1/learning-sessions
  -> IDLE 学习会话
  -> profilingProvider=null

POST /api/v1/learning-sessions/{sessionId}/profiling-submissions
  -> ProfileAnalysisService
  -> RuleBased 或 LLM 画像分析
  -> StudentProfile.analysis_provider
  -> LearningSessionView.profilingProvider
  -> 已验收 preorder 学习包
```

本计划只覆盖第一个 LLM 接入点，不扩展 **诊断评测 Agent**、**路径规划 Agent**、**资源生成 Agent** 或 **资料研读 Agent**。

## Current Facts

- 当前真实建档纵切已经存在：`POST /learning-sessions` 创建 `IDLE` 会话，`POST /profiling-submissions` 创建 `StudentProfile(v1)`、学习路径和 preorder 学习包。
- `ProfileAnalysisService` 和 `RuleBasedProfileAnalysisService` 已存在，适合作为第一个 LLM 可替换边界。
- 当前 `StudentProfile` 尚未记录 **画像分析来源**。
- 当前 `LearningSessionView` 只返回 `currentProfileId`，没有返回 `profilingProvider`。
- 当前 code_lab 和节点反馈都会创建新的 `StudentProfile` 版本，后续版本应继承初始画像来源。

## Requirements

1. `StudentProfile` 必须持久化本版本画像的 `analysis_provider`。
2. 初始建档画像来源只能是：
   - `rule_based`
   - `llm`
   - `llm_fallback_rule_based`
3. `LearningSessionView` 必须新增只读字段 `profilingProvider`。
4. 新建 `IDLE` 会话还没有画像时，`profilingProvider=null`。
5. 建档成功后，`profilingProvider` 返回当前画像的 `analysis_provider`。
6. LLM 输出不合法时必须整体丢弃，不能部分合并进 `StudentProfileDraft`。
7. `code_lab` 和 **节点反馈** 创建的新画像版本必须继承上一版 `analysis_provider`。
8. `profilingProvider` 不参与前端路由、`nextAction` 推导或主流程状态机。

## Backend Implementation

### Phase 1: StudentProfile 字段和迁移

**Files**

- `backend/app/models/runtime.py`
- `backend/alembic/versions/20260528_0006_add_profile_analysis_provider.py`
- `backend/sql/alembic_head_20260528_0006.sql`
- `backend/sql/README.md`

在 `StudentProfile` 增加：

```python
analysis_provider: Mapped[str] = mapped_column(String(32), nullable=False)
```

不要设置 ORM default 或 server default，避免服务层忘写时被数据库静默兜底。

迁移顺序：

```python
def upgrade() -> None:
    op.add_column(
        "student_profiles",
        sa.Column("analysis_provider", sa.String(length=32), nullable=True),
    )
    op.execute(
        "UPDATE student_profiles "
        "SET analysis_provider = 'rule_based' "
        "WHERE analysis_provider IS NULL"
    )
    op.alter_column("student_profiles", "analysis_provider", nullable=False)
    op.create_check_constraint(
        "ck_student_profiles_analysis_provider",
        "student_profiles",
        "analysis_provider IN ('rule_based', 'llm', 'llm_fallback_rule_based')",
    )
```

降级顺序：

```python
def downgrade() -> None:
    # Drop the CHECK constraint before dropping the constrained column.
    op.drop_constraint(
        "ck_student_profiles_analysis_provider",
        "student_profiles",
        type_="check",
    )
    op.drop_column("student_profiles", "analysis_provider")
```

### Phase 2: ProfileAnalysisService 结果对象

**File**

- `backend/app/services/profile_analysis.py`

新增结果对象：

```python
@dataclass(frozen=True)
class ProfileAnalysisResult:
    draft: StudentProfileDraft
    analysis_provider: str
```

调整协议：

```python
class ProfileAnalysisService(Protocol):
    provider_name: str

    def create_initial_profile(
        self,
        *,
        student_id: str,
        learning_session_id: UUID,
        evidence: ProfilingEvidence,
        evidence_ref: str,
    ) -> ProfileAnalysisResult:
        ...
```

`provider_name` 是静态实现家族，例如 `rule_based` 或 `llm`；`analysis_provider` 是本次实际执行路径，例如 LLM 降级时必须返回 `llm_fallback_rule_based`。

`RuleBasedProfileAnalysisService`：

```python
class RuleBasedProfileAnalysisService:
    provider_name = "rule_based"

    def create_initial_profile(...) -> ProfileAnalysisResult:
        draft = ...
        return ProfileAnalysisResult(
            draft=draft,
            analysis_provider="rule_based",
        )
```

更新 `_student_profile_from_draft()`：

```python
def _student_profile_from_draft(
    draft: StudentProfileDraft,
    *,
    student_id: str,
    learning_session_id: UUID,
    analysis_provider: str,
) -> StudentProfile:
    return StudentProfile(
        ...,
        analysis_provider=analysis_provider,
    )
```

### Phase 3: LLMProfileAnalysisService

**File**

- `backend/app/services/llm_profile_analysis.py`

新增 `LLMProfileAnalysisService`，职责限制在画像分析边界内：

- 构建建档画像提示词。
- 调用 LLM 客户端。
- 将返回结果校验并归一化为 `StudentProfileDraft`。
- 成功返回 `ProfileAnalysisResult(..., analysis_provider="llm")`。
- 失败且允许降级时，调用 `RuleBasedProfileAnalysisService`，但把结果标记为 `llm_fallback_rule_based`。
- 严格模式失败时抛出专用异常，由路由映射为 503。

建议服务构造：

```python
class LLMProfileAnalysisService:
    provider_name = "llm"

    def __init__(
        self,
        *,
        fallback_service: ProfileAnalysisService,
        strict: bool,
    ) -> None:
        ...
```

实现时通过 `LLMClient` Protocol 抽象了 LLM 调用，并提供了 `OpenAILLMClient`（基于 `openai` SDK）作为生产实现。测试通过 fake client 固定返回，不依赖真实网络。

降级返回必须创建新的 frozen 结果对象，不能修改 fallback 结果：

```python
fallback_result = self._fallback.create_initial_profile(
    student_id=student_id,
    learning_session_id=learning_session_id,
    evidence=evidence,
    evidence_ref=evidence_ref,
)
return ProfileAnalysisResult(
    draft=fallback_result.draft,
    analysis_provider="llm_fallback_rule_based",
)
```

LLM 输出校验规则：

- 顶层字段必须完整，字段类型必须匹配 `StudentProfileDraft`。
- `weak_modules`、`stuck_point_types` 和 `knowledge_point_mastery` 的列表元素必须符合约定 schema。
- 必须包含 `StudentProfileDraft` 所需字段。
- `error_mode_stats` 必须使用预定义错误模式键，初始建档不得写非零值。
- `style_hint_stats` 必须使用预定义风格提示键，初始建档不得写非零值。
- `code_ability.status` 必须表示尚未测量。
- 未通过校验时整份丢弃，不能部分采用。

### Phase 4: 配置和依赖注入

**Files**

- `backend/app/core/config.py`
- `backend/app/api/routes/learning_sessions.py`

新增配置：

```python
profile_analysis_provider: str = "llm"
```

取值：

- `llm`：默认，LLM 优先，失败或输出非法时降级为规则画像。
- `llm_strict`：严格模式，LLM 失败或输出非法时返回 503。

`rule_based` 不作为当前运行配置值；它只出现在历史数据回填、纯规则服务测试或 `analysis_provider` 结果字段中。

依赖注入：

```python
def get_profile_analysis_service() -> ProfileAnalysisService:
    if settings.profile_analysis_provider == "llm_strict":
        return LLMProfileAnalysisService(
            fallback_service=RuleBasedProfileAnalysisService(),
            strict=True,
        )
    return LLMProfileAnalysisService(
        fallback_service=RuleBasedProfileAnalysisService(),
        strict=False,
    )
```

`RuleBasedProfileAnalysisService` 保留为 fallback 实现；默认产品策略是 `llm` 带规则降级，不配 `LLM_API_KEY` 时自动降级。

### Phase 5: 写入和继承画像来源

**Files**

- `backend/app/services/learning_sessions.py`
- `backend/app/services/code_lab.py`

`submit_profiling()`：

```python
result = profile_analysis.create_initial_profile(...)
profile = _student_profile_from_draft(
    result.draft,
    student_id=learning_session.student_id,
    learning_session_id=session_id,
    analysis_provider=result.analysis_provider,
)
```

`_create_profile_from_node_feedback()`：

```python
analysis_provider=current.analysis_provider
```

`_create_profile_version_from_submission()`：

```python
analysis_provider=(
    current_profile.analysis_provider
    if current_profile is not None
    else "rule_based"
)
```

`else "rule_based"` 仅作异常数据防御；正常 code_lab 流程必须存在当前画像。

### Phase 6: LearningSessionView 投影

**File**

- `backend/app/services/learning_sessions.py`

在 `get_learning_session_view()` 中读取当前画像：

```python
profile = None
if learning_session.current_profile_id is not None:
    profile = db.get(StudentProfile, learning_session.current_profile_id)
```

返回：

```python
"profilingProvider": (
    profile.analysis_provider if profile is not None else None
),
```

约束：

- 这是只读投影字段。
- 不参与 `compute_next_action()`。
- 不暴露历史画像版本。

## Frontend Implementation

### Phase 7: 类型契约

**File**

- `frontend/src/lib/types.ts`

新增类型：

```ts
export type ProfilingProvider =
  | 'rule_based'
  | 'llm'
  | 'llm_fallback_rule_based';
```

新增 provider 枚举值时，必须同步更新后端 CHECK 约束、前端 `ProfilingProvider` 类型和展示文案 `profilingProviderLabels`。

更新 `LearningSessionView`：

```ts
profilingProvider: ProfilingProvider | null;
```

### Phase 8: 展示策略

**Files**

- `frontend/src/pages/LearnPage.tsx`
- `frontend/src/pages/ProfilingPage.tsx`（必要时）
- `frontend/src/pages/PathPage.tsx`（必要时）

展示建议：

- 建档前不展示来源，或显示 `暂无画像来源`。
- 建档后在学习页的会话摘要区域展示当前画像来源。
- 只展示可读文案，不把来源作为流程判断条件。

推荐文案：

```ts
const profilingProviderLabels: Record<ProfilingProvider, string> = {
  rule_based: '规则画像',
  llm: '模型画像',
  llm_fallback_rule_based: '模型降级为规则画像',
};
```

React 约束：

- 静态 label map 放在模块作用域。
- 不为 `profilingProvider` 增加 React state；直接从 `learningSession` 派生展示。
- 条件渲染使用三元表达式。
- 不引入 React Query、全局状态或额外路由。
- 不使用 `Promise.all` 包装单个请求。

## Tests

### Backend Tests

**Model / migration**

- 历史 `student_profiles` 回填为 `rule_based`。
- `analysis_provider` 不允许为空。
- 非法 provider 被 CHECK 约束拒绝。

**Profile analysis service**

- `RuleBasedProfileAnalysisService` 返回 `analysis_provider="rule_based"`。
- LLM 成功时返回 `analysis_provider="llm"`。
- LLM 输出非法时整份丢弃，降级返回 `analysis_provider="llm_fallback_rule_based"`。
- `llm_strict` 模式下 LLM 失败或输出非法，不创建画像。

**Learning session API**

- 新建学习会话返回 `profilingProvider=null`。
- 建档成功后返回 `profilingProvider`。
- code_lab 画像更新后 provider 不变。
- 节点反馈画像更新后 provider 不变。
- `nextAction` 不因 provider 变化而改变。

### Frontend Tests

- `LearningSessionView` 类型包含 `profilingProvider`。
- 学习页能展示 `rule_based`、`llm`、`llm_fallback_rule_based` 三种文案。
- `profilingProvider=null` 时页面不崩溃。
- 建档、code_lab、节点反馈现有交互不受影响。

## Verification

Backend:

```bash
cd backend
uv run pytest
uv run alembic upgrade head --sql
```

Frontend:

```bash
cd frontend
pnpm typecheck
pnpm lint
pnpm test
pnpm build
```

Manual smoke:

1. `POST /api/v1/learning-sessions`
2. 确认 `state=IDLE`、`nextAction=submit_profiling`、`profilingProvider=null`
3. `POST /api/v1/learning-sessions/{id}/profiling-submissions`
4. 确认 `nextAction=submit_code_lab`、`profilingProvider` 为有效值
5. 提交失败 code_lab，确认新画像版本继承 provider
6. 提交节点反馈，确认闭环完成且 provider 仍不变

## Non-Goals

- 不接 **诊断评测 Agent** 的 LLM 实现。
- 不接 **路径规划 Agent** 的 LLM 实现。
- 不接 **资源生成 Agent** 的 LLM 实现。
- 不改变 code_lab 判题、错题卡点解析、节点反馈门禁。
- 不新增前端状态机或全局状态管理。

## Suggested Implementation Order

1. 增加 `StudentProfile.analysis_provider` 和迁移。
2. 更新 `ProfileAnalysisService` 返回 `ProfileAnalysisResult`。
3. 更新 `RuleBasedProfileAnalysisService` 和 `_student_profile_from_draft()`。
4. 更新 `submit_profiling()` 写入 provider。
5. 更新 code_lab 和 node_feedback 画像版本继承 provider。
6. 更新 `LearningSessionView.profilingProvider`。
7. 补后端测试并跑迁移 SQL。
8. 更新前端类型和展示。
9. 补前端测试并跑 typecheck/lint/test/build。
10. ✅ 实现并接入真实 `LLMProfileAnalysisService` 客户端（`OpenAILLMClient` + prompt + JSON 解析 + 截断日志）。
