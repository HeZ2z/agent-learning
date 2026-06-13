# Implementation Plan: 快速诊断 + 最小路径规划纵切

> **历史状态说明**：本文档追溯诊断评测和路径规划从 stub 到完整实现的过渡。当前诊断和路径规划已成主链路的一部分。
>
> 文中 `LearnPage`、`#/learn` 路由等引用属于当时实现上下文，保留供历史追溯。当前路由模型见 `frontend/README.md`。

## Overview

在现有建档→code_lab 闭环之间插入**快速诊断**和**路径规划**两个阶段，形成完整纵切：

```text
POST /api/v1/learning-sessions
  → state=IDLE, nextAction=submit_profiling

POST /api/v1/learning-sessions/{id}/profiling-submissions
  → ProfilingSubmission + StudentProfile(v1)
  → state=DIAGNOSING, nextAction=submit_diagnosis

GET  /api/v1/learning-sessions/{id}/diagnosis-questions
  → 半固定题库抽题（基于画像）

POST /api/v1/learning-sessions/{id}/diagnosis-submissions
  → DiagnosisSubmission + StudentProfile(v2) 写入诊断证据
  → 同步 PathPlanningService
  → LearningPath + LearningPathNode + LearningPack
  → state=AWAITING_FEEDBACK, nextAction=submit_code_lab
```

本计划只做 rule-based/stub 版本，不接真实模型调用。

## Current Facts

- `LearningSessionState` 已包含 `DIAGNOSING`、`PATH_PLANNING`，定义在 `backend/app/models/runtime.py:39`。
- `DiagnosticReport` ORM 模型已存在，字段包括 `selected_question_ids`、`answers`、`weak_module_signals`、`stuck_point_signals`、`error_mode_tags`、`source_refs`，定义在 `backend/app/models/runtime.py:309`。
- `StudentProfile` 版本化模型已存在，`diagnosis_context` JSONB 字段在 `LearningSession` 中已定义（`backend/app/models/runtime.py:192`）。
- `ProfileAnalysisService` Protocol 已定义（`backend/app/services/profile_analysis.py:52`），且 `RuleBasedProfileAnalysisService` 已实现。
- `ResourceGenerationService` Protocol 已定义（`backend/app/services/resource_generation.py:33`）。
- `submit_profiling()` 在 profiling 后直接跳到 `AWAITING_FEEDBACK`（`backend/app/services/learning_sessions.py:294`），需改为跳到 `DIAGNOSING`。
- `compute_next_action()` 目前只覆盖 profiling→code_lab 路径（`backend/app/services/learning_sessions.py:410`），需扩展 `submit_diagnosis`。**关键：DIAGNOSING 状态必须优先判断**——当前逻辑在没有 pack 时回退到 `submit_profiling`，如果 profiling 后 state=DIAGNOSING 但有 profile 无 pack，会返回错误动作。
- 前端 `App.tsx` 在 learn 路由下根据 `nextAction` 决定渲染 ProfilingPage 还是 LearnPage（`frontend/src/app/App.tsx:23`），需新增诊断页分支。
- 前端 `NextAction` 类型只覆盖 5 个动作（`frontend/src/lib/types.ts:138`），需扩展 `submit_diagnosis`。**不引入 `submit_path_planning`**，诊断提交后同步完成路径规划并返回 `submit_code_lab`。
- `_create_preorder_learning_path_and_pack()` 在 profiling 过程中内联调用（`backend/app/services/learning_sessions.py:93`），需抽到 PathPlanningService。
- `LearningPath` / `LearningPathNode` ORM 模型已存在，已有 `rationale` 和 `planning_context` 字段。

## Requirements Summary

1. 建档后不直接创建学习路径和资源包，改为进入诊断阶段（`DIAGNOSING`）。
2. `DiagnosisService` 根据画像上下文从半固定题库中选择题目（当前仅 `tree_binary_tree`）。
3. 诊断提交持久化为 `DiagnosisSubmission`（复用 `DiagnosticReport` 或新建）并作为画像证据写回 `StudentProfile`。
4. `PathPlanningService` 读取 `StudentProfile`，产出 `LearningPath` + `LearningPathNode` + `LearningPack`。
5. v0.1 PathPlanningService 为 rule-based/stub：始终产出 preorder 预序节点。
6. **诊断题目稳定性**：`GET /diagnosis-questions` 返回的题目列表必须持久化到 `LearningSession.diagnosis_context.selectedQuestionIds`，`POST /diagnosis-submissions` 使用已持久化的题目进行评测。v0.1 不使用随机抽题，按 difficulty 稳定排序。
7. **`compute_next_action()` 优先判断 DIAGNOSING**：在检查 pack 是否存在之前，先检查 `state=DIAGNOSING` 返回 `submit_diagnosis`。否则当前逻辑会在有 profile 无 pack 时回退到 `submit_profiling`。
8. **诊断画像版本继承 `analysis_provider`**：诊断创建的 `StudentProfile`(v2) 必须继承 v1 的 `analysis_provider`，与 code_lab/节点反馈版本继承规则一致。
9. **诊断增量使用 `DiagnosisProfileUpdate`**，不使用完整的 `StudentProfileDraft`。只包含 `knowledge_point_mastery`、`weak_modules`、`stuck_point_types`、`path_planning_hints`。
10. 前端新增诊断页，建档成功后自动跳转诊断页。
11. 诊断提交后同步完成路径规划和学习包生成，返回 `nextAction=submit_code_lab`。**不暴露 `submit_path_planning` 给前端**。
12. 完整闭环：建档 → 诊断 → 路径规划 → 学习包 → code_lab → 节点反馈。

---

## Step 1: DiagnosisService — 半固定题库

### 1.1 诊断题库模型

```python
# backend/app/services/diagnosis.py

@dataclass(frozen=True)
class DiagnosisQuestion:
    question_id: str
    module: str                          # e.g. "tree_binary_tree"
    knowledge_point_id: str              # e.g. "KB/tree/preorder_recursive"
    question_type: str                   # v0.1 只有 "single_choice"
    prompt: str
    options: list[DiagnosisOption]
    correct_answer: str                  # 单个 option value
    explanation: str
    tags: list[str]                      # e.g. ["recursion", "base_case"]
    difficulty: str                      # "easy" | "medium" | "hard"

@dataclass(frozen=True)
class DiagnosisOption:
    value: str
    label: str
```

### 1.2 半固定题库（v0.1 仅 tree_binary_tree）

题库为模块级 module-level 常量 `_DIAGNOSIS_QUESTION_BANK: dict[str, list[DiagnosisQuestion]]`，key 为 module。v0.1 包含 5-8 道题覆盖：

- 递归基例理解（1 道 easy）
- 前序遍历顺序（1 道 easy + 1 道 medium）
- 中序/后序遍历区分（1 道 medium）
- 空树处理（1 道 medium）
- 遍历结果代码推导（1 道 hard）

### 1.3 DiagnosisService Protocol

```python
# backend/app/services/diagnosis.py

@dataclass(frozen=True)
class DiagnosisProfileUpdate:
    """诊断对画像的增量更新，非完整 Draft。

    DiagnosisService 只产出诊断相关的字段变更，由 service 层合并到现有 profile 版本中。
    其余字段（error_mode_stats、style_hint_stats、code_ability、analysis_provider 等）
    从上一版 profile 继承。
    """
    knowledge_point_mastery: list[dict[str, object]]
    weak_modules: list[dict[str, object]]
    stuck_point_types: list[dict[str, object]]
    path_planning_hints: dict[str, object]

@dataclass(frozen=True)
class DiagnosisResult:
    score: float
    weak_module_signals: list[dict[str, object]]
    stuck_point_signals: list[dict[str, object]]
    error_mode_tags: list[str]
    profile_update: DiagnosisProfileUpdate

class DiagnosisService(Protocol):
    provider_name: str

    def select_questions(
        self, *, module: str, profile: StudentProfile, count: int
    ) -> list[DiagnosisQuestion]:
        ...

    def evaluate(
        self,
        *,
        questions: list[DiagnosisQuestion],
        answers: dict[str, str],
        profile: StudentProfile,
    ) -> DiagnosisResult:
        ...
```

### 1.4 RuleBasedDiagnosisService

- `select_questions()`: 按 module 过滤题库，按 difficulty 稳定排序（easy→medium→hard），**不随机**。选中结果写入 `LearningSession.diagnosis_context.selectedQuestionIds` 持久化，保证 GET 和 POST 看到同一组题。
- `evaluate()`: 逐题判断正误，计算正确率；根据错题映射 `weak_module_signals`（模块级）和 `error_mode_tags`（错误模式标签）；`profile_update` 更新 `knowledge_point_mastery` 中对应知识点的 mastery 和 confidence。

实现文件：`backend/app/services/diagnosis.py`

---

## Step 2: 诊断结果写回画像证据

### 2.1 DiagnosisSubmission 持久化

`DiagnosticReport` 已存在，但它的 `profile_id` 为 nullable。诊断提交后：

1. 创建 `DiagnosticReport` 行（先不设 `profile_id`），写入 `selected_question_ids`、`answers`、`weak_module_signals`、`stuck_point_signals`、`error_mode_tags`。
2. 从当前 `StudentProfile`(v1) 创建 v2，合并 `DiagnosisProfileUpdate`：
   - 更新 `knowledge_point_mastery`（覆盖或新增低掌握点）
   - 合并 `weak_modules`（诊断信号追加到自评薄弱模块）
   - 合并 `stuck_point_types`（诊断信号追加）
   - 追加 `evidence_refs: ["profiling_submission:{id}", "diagnosis_submission:{id}"]`
   - 继承 v1 的 `error_mode_stats`、`style_hint_stats`、`code_ability`（诊断不修改这些）
   - 继承 v1 的 `analysis_provider`（与 code_lab/节点反馈版本继承规则一致）
   - 更新 `path_planning_hints`（标记诊断完成、待规划）
3. 将 `DiagnosticReport.profile_id` 指向刚创建的 v2。语义：**这份诊断报告导出了这版画像**。

### 2.2 画像版本更新函数

```python
# backend/app/services/learning_sessions.py

def _create_profile_from_diagnosis(
    db: Session,
    learning_session: LearningSession,
    diagnosis_submission: DiagnosticReport,
    update: DiagnosisProfileUpdate,
) -> StudentProfile:
    """从诊断证据创建新的 StudentProfile 版本。

    合并规则：
    - knowledge_point_mastery: diagnosis 覆盖或新增
    - weak_modules, stuck_point_types: 追加（保留自评项，诊断信号追加）
    - error_mode_stats, style_hint_stats, code_ability: 继承 v1，不修改
    - analysis_provider: 继承 v1（与 code_lab/节点反馈规则一致）
    - evidence_refs: 追加 diagnosis_submission:{id}
    - path_planning_hints: 写入 needsReplan=True
    """
```

### 2.3 API 端点

```text
POST /api/v1/learning-sessions/{session_id}/diagnosis-submissions
```

Request:
```json
{
  "answers": {
    "DQ_tree_001": "A",
    "DQ_tree_002": "B",
    "DQ_tree_003": "C"
  }
}
```

Response `201 Created`:
```json
{
  "diagnosisSubmissionId": "...",
  "newProfileId": "...",
  "score": 0.625,
  "session": { "...": "LearningSessionView with nextAction=submit_code_lab" }
}
```

状态转换：`DIAGNOSING` → `AWAITING_FEEDBACK`（诊断提交后同步完成路径规划和学习包生成）。

`submit_diagnosis()` 内部执行链：
1. 从 `diagnosis_context.selectedQuestionIds` 读取已持久化题目
2. 评测答案 → `DiagnosisResult`
3. 创建 `DiagnosticReport`（暂不设 `profile_id`）
4. 创建 `StudentProfile`(v2) 继承 `analysis_provider`
5. 将 `DiagnosticReport.profile_id` 回指到 v2
6. 调用 `path_planning.plan()` 创建 `LearningPath` + `LearningPathNode`
7. 调用 `resource_generation.generate_initial_pack()` 创建 `LearningPack`
8. 更新 session state → `AWAITING_FEEDBACK`，current_* 指针
9. 返回 `nextAction=submit_code_lab`

---

## Step 3: PathPlanningService — rule-based/stub 版本

### 3.1 PathPlanningService Protocol

```python
# backend/app/services/path_planning.py

@dataclass(frozen=True)
class PathPlanResult:
    rationale: str
    nodes: list[PlannedNodeSpec]

@dataclass(frozen=True)
class PlannedNodeSpec:
    position: int
    node_type: str           # "remedial" | "reinforcement" | "extension"
    module: str
    title: str
    knowledge_node_refs: list[str]
    rationale: str

class PathPlanningService(Protocol):
    provider_name: str

    def plan(
        self, *, profile: StudentProfile, learning_session: LearningSession
    ) -> PathPlanResult:
        ...
```

### 3.2 RuleBasedPathPlanningService

v0.1 stub 实现：始终返回 preorder 预序节点。

```python
class RuleBasedPathPlanningService:
    provider_name = "rule_based"

    def plan(self, *, profile, learning_session):
        return PathPlanResult(
            rationale="基于画像诊断结果，推荐从二叉树前序遍历开始。",
            nodes=[
                PlannedNodeSpec(
                    position=1,
                    node_type="remedial",
                    module="tree_binary_tree",
                    title="二叉树前序遍历",
                    knowledge_node_refs=["KB/tree/preorder_recursive"],
                    rationale="前序遍历是二叉树最基础的遍历方式。",
                )
            ],
        )
```

后续扩展时读取 `profile.path_planning_hints`、`profile.knowledge_point_mastery`、`profile.error_mode_stats` 做决策。

### 3.3 路径规划触发（集成在 submit_diagnosis 内）

诊断提交成功后，**同步**触发路径规划（为 v0.1 简化，不引入异步）：

```python
# 在 submit_diagnosis() 内部:
def submit_diagnosis(db, session_id, payload, diagnosis_service, path_planning, resource_generation):
    # 1. 从 session.diagnosis_context.selectedQuestionIds 读取已持久化题目
    # 2. 评测答案 → DiagnosisResult
    # 3. 创建 DiagnosticReport（暂不设 profile_id）
    # 4. 创建 StudentProfile(v2)，继承 analysis_provider（与现有规则一致）
    # 5. DiagnosticReport.profile_id = v2.id（报告导出此版画像）
    # 6. 调用 path_planning.plan(profile=v2) → PathPlanResult
    # 7. 创建 LearningPath + LearningPathNode（persistence 逻辑从 profiling 路径抽取）
    # 8. 调用 resource_generation.generate_initial_pack() → LearningPack
    # 9. 设置 session state=AWAITING_FEEDBACK，current_* 指针
    # 10. 返回完整 view（nextAction=submit_code_lab）
```

**`compute_next_action()` 调整**：

```python
def compute_next_action(db, learning_session):
    # 0. IDLE without profile → submit_profiling
    if learning_session.state == LearningSessionState.IDLE:
        return "submit_profiling"

    # 1. DIAGNOSING → submit_diagnosis（必须优先于 pack 检查）
    if learning_session.state == LearningSessionState.DIAGNOSING:
        return "submit_diagnosis"

    # 2. AWAITING_FEEDBACK → 现有 code_lab / mistake_analysis / node_feedback 逻辑
    ...
```

### 3.4 重构现有逻辑

将 `_create_preorder_learning_path_and_pack()` 从 `learning_sessions.py` 抽取到 `path_planning.py`，作为 PathPlanningService 调用后的 persistence 步骤。profiling 路径不再直接调用它。

---

## Step 4: 前端诊断页和建档后跳转

### 4.1 新增路由

```typescript
// frontend/src/app/routes.ts
export const routes = {
  start: "/",
  learn: "/learn",
  path: "/path",
  diagnosis: "/diagnosis",  // 新增
} as const;
```

### 4.2 新增 DiagnosisPage

```tsx
// frontend/src/pages/DiagnosisPage.tsx
```
使用与 ProfilingPage 一致的样式体系（`page--diagnosis`、`diagnosis-form`、`question-card`）。

核心逻辑：
- `mount` 时调用 `GET /api/v1/learning-sessions/{id}/diagnosis-questions` 获取题目
- 每道题渲染为单选卡片（v0.1 只做单选）
- 提交时调用 `POST /diagnosis-submissions`
- 提交成功后 `nextAction` 变为 `submit_code_lab`，App 层自动切换 `LearnPage`

题目列表**不**通过 `LearningSessionView` 暴露。前端只通过 GET 端点获取。

### 4.3 App.tsx 诊断分支

```tsx
// frontend/src/app/App.tsx — renderRoute 中新增:
case routes.learn:
  if (learningSession?.nextAction === 'submit_profiling') {
    return <ProfilingPage ... />;
  }
  if (learningSession?.nextAction === 'submit_diagnosis') {
    return <DiagnosisPage ... />;
  }
  return <LearnPage ... />;
```

### 4.4 建档后自动跳转

`ProfilingPage` 提交成功后 `onSessionUpdated` 被调用，此时 `nextAction` 变为 `submit_diagnosis`。App 检测到后自动渲染 `DiagnosisPage`（已在 learn 路由内，无需改 hash）。

### 4.5 前端类型扩展

```typescript
// frontend/src/lib/types.ts
export type NextAction =
  | 'submit_profiling'
  | 'submit_diagnosis'          // 新增：诊断提交后同步路径规划，不额外暴露动作
  | 'submit_code_lab'
  | 'review_mistake_analysis'
  | 'submit_node_feedback'
  | 'demo_loop_completed';
```

新增 API 函数：
```typescript
// frontend/src/lib/api/learning.ts
export function fetchDiagnosisQuestions(sessionId: string, options?: ApiOptions)
export function submitDiagnosis(sessionId: string, body: DiagnosisSubmissionRequest, options?: ApiOptions)
```

### 4.6 React 最佳实践（vercel-react-best-practices）

- **`rerender-no-inline-components`**: DiagnosisPage 内题目卡片抽取为独立组件 `QuestionCard`，避免在 map 中定义内联组件。
- **`rendering-conditional-render`**: 使用三元运算符而非 `&&` 处理条件渲染（loading/error/success 三态）。
- **`js-combine-iterations`**: 题目列表一次遍历同时完成校验和序列化。
- **状态管理**: 提交中状态、错误信息、答案草稿均使用 `useState`。这些值直接影响 UI 渲染，是 state 而非 ref。

---

## Step 5: 完整闭环验收

### 5.1 验收场景

| 场景 | 路径 | 验收点 |
|------|------|--------|
| D1 | 建档 → 诊断 → 学习包 | profiling → 自动跳转诊断页 → 提交诊断 → 自动跳转学习页 → code_lab 正常 |
| D2 | 诊断题目数正确 | 选择 tree_binary_tree → 题库返回 5-8 道题 |
| D3 | 诊断写回画像 | 诊断提交后 profile v2 的 `knowledge_point_mastery` 包含诊断更新的知识点 |
| D4 | 路径规划产出 | LearningPath v1 由 PathPlanningService 生成，rationale 非空 |
| D5 | 学习包正确 | 诊断后学习包包含 personalized_note + knowledge_card + practice_quiz + code_lab |
| D6 | 后端测试全绿 | 所有现有测试 + 新增诊断/路径规划测试通过 |
| D7 | IDLE 会话拒绝诊断 | 未建档直接请求诊断返回 409 |
| D8 | 诊断完成后不可重复提交 | 已 DIAGNOSING 状态可提交；已完成则返回 409 |

### 5.2 后端测试

新增测试文件：
- `backend/tests/test_diagnosis.py` — DiagnosisService 单元测试（题库选择、答案评测）
- `backend/tests/test_path_planning.py` — PathPlanningService 单元测试（rule-based 返回正确结构）
- `backend/tests/test_diagnosis_api.py` — 诊断 API 集成测试（D1, D2, D7, D8）
- `backend/tests/test_path_planning_api.py` — 路径规划 API 集成测试

### 5.3 前端测试

- `DiagnosisPage` 渲染测试（loading/empty/error/正常题目列表）
- 提交诊断 loading/error/success 状态测试
- ProfilingPage 提交成功后 `nextAction=submit_diagnosis` 验证

### 5.4 手工验收清单

1. 启动后端 `uvicorn app.main:app --reload`
2. 启动前端 `npm run dev`
3. 起始页 → 创建学习会话
4. 建档页 → 选择 "树与二叉树" + "代码实现困难" → 提交建档
5. 诊断页自动出现 → 完成全部诊断题 → 提交诊断
6. 学习页自动出现 → code_lab 提交 → 判题 → 错题解析 → 节点反馈 → 闭环完成
7. 检查数据库 `student_profiles` 表是否有 v1 + v2 两行
8. 检查 `diagnostic_reports` 表有对应记录
9. 检查 `learning_paths` 表的 `planning_context` 非空

---

## Implementation Sequence

### Phase A — 后端 DiagnosisService（Step 1）

| # | 文件 | 变更 |
|---|------|------|
| A1 | `backend/app/services/diagnosis.py` | **新建** — DiagnosisService Protocol + RuleBasedDiagnosisService + 半固定题库 |
| A2 | `backend/app/models/runtime.py` | 无需变更（`DiagnosticReport` 已存在） |
| A3 | `backend/tests/test_diagnosis.py` | **新建** — 题库选择、评测逻辑单元测试 |

### Phase B — 诊断写回画像（Step 2）

| # | 文件 | 变更 |
|---|------|------|
| B1 | `backend/app/services/learning_sessions.py` | **修改** — 新增 `submit_diagnosis()` 和 `_create_profile_from_diagnosis()`；`submit_profiling()` 改为 state=DIAGNOSING 不直接创建 path/pack |
| B2 | `backend/app/api/routes/learning_sessions.py` | **修改** — 新增 `POST /diagnosis-submissions` 和 `GET /diagnosis-questions` 端点；`ProfilingSubmissionRequest` 相关路由注入 DiagnosisService |
| B3 | `backend/app/core/config.py` | **修改** — 新增 `diagnosis_provider` 配置项 |
| B4 | `backend/tests/test_diagnosis_api.py` | **新建** — 诊断 API 集成测试 |

### Phase C — PathPlanningService（Step 3）

| # | 文件 | 变更 |
|---|------|------|
| C1 | `backend/app/services/path_planning.py` | **新建** — PathPlanningService Protocol + RuleBasedPathPlanningService |
| C2 | `backend/app/services/learning_sessions.py` | **修改** — `submit_diagnosis()` 成功后调用 PathPlanningService；抽取 `_create_preorder_learning_path_and_pack` 的持久化逻辑 |
| C3 | `backend/app/api/routes/learning_sessions.py` | **修改** — 注入 PathPlanningService 依赖 |
| C4 | `backend/tests/test_path_planning.py` | **新建** — 路径规划单元测试 |

### Phase D — 前端（Step 4）

| # | 文件 | 变更 |
|---|------|------|
| D1 | `frontend/src/pages/DiagnosisPage.tsx` | **新建** — 诊断页组件 |
| D2 | `frontend/src/app/App.tsx` | **修改** — 新增诊断页分支路由 |
| D3 | `frontend/src/app/routes.ts` | **修改** — 新增 `/diagnosis` 路由 |
| D4 | `frontend/src/lib/types.ts` | **修改** — 新增 `NextAction` 值和诊断相关类型 |
| D5 | `frontend/src/lib/api/learning.ts` | **修改** — 新增诊断 API 封装函数 |
| D6 | `frontend/src/pages/ProfilingPage.tsx` | **修改** — 提交建档成功后自动跳转逻辑（保持现有行为，由 App 层根据 nextAction 自动切换） |

### Phase E — 闭环验收（Step 5）

| # | 任务 |
|---|------|
| E1 | 运行全部后端测试确认无回归 |
| E2 | 运行全部前端测试确认无回归 |
| E3 | 手工执行验收清单 5.4 |
| E4 | 更新 `docs/plan/README.md` 进度状态 |

---

## API Contract Summary

### GET /api/v1/learning-sessions/{session_id}/diagnosis-questions

首次调用时从半固定题库按 `difficulty` 稳定排序选择题目，将 `selectedQuestionIds` 持久化到 `LearningSession.diagnosis_context`。后续调用返回同一组题。

v0.1 不随机、不重选。

Response `200`:
```json
{
  "questions": [
    {
      "questionId": "DQ_tree_001",
      "module": "tree_binary_tree",
      "knowledgePointId": "KB/tree/preorder_recursive",
      "questionType": "single_choice",
      "prompt": "以下关于递归基例的描述，哪项是正确的？",
      "options": [
        { "value": "A", "label": "基例是递归函数中最复杂的部分" },
        { "value": "B", "label": "基例是递归终止的条件" },
        { "value": "C", "label": "基例只在树的叶子节点执行" },
        { "value": "D", "label": "每个递归函数最多有一个基例" }
      ],
      "tags": ["recursion", "base_case"],
      "difficulty": "easy"
    }
  ]
}
```

### POST /api/v1/learning-sessions/{session_id}/diagnosis-submissions

Request:
```json
{
  "answers": {
    "DQ_tree_001": "B",
    "DQ_tree_002": "C"
  }
}
```

Response `201`:
```json
{
  "diagnosisSubmissionId": "...",
  "newProfileId": "...",
  "score": 0.625,
  "session": { "...": "LearningSessionView with nextAction=submit_code_lab" }
}
```

---

## 暂不做的事

- 不接 LLM 诊断生成（仅 rule-based 半固定题库）
- 不做自适应抽题算法（仅按模块过滤 + 低掌握点优先）
- 不做多模块动态路径规划（仅 preorder stub）
- 不做诊断报告详情页（诊断完成后直接进入学习闭环）
- 不做 IRT/CTT 测量模型
- 不修改 code_lab 门禁逻辑

## 后续迭代方向

- 诊断题库扩展至全部 5 个主路径模块
- PathPlanningService 读取 `error_mode_stats` 和 `path_planning_hints` 做动态路径决策
- LLM 诊断题目按学生画像实时生成
- 诊断报告可视化（雷达图、薄弱知识点分布）
