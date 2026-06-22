# 初步开发计划

> 本文档是 `docs/plan/` 目录的索引与阶段脉络说明。它追溯了从工程骨架到当前 1.0 完整纵切的开发历程，主要作为历史上下文和回归基线。
>
> 要理解当前系统能力，优先阅读：
> - `backend/README.md` — 后端能力总览与 API 分组
> - `frontend/README.md` — 前端页面结构与路由
> - `CONTEXT.md` — 领域词汇与产品边界
> - ADR 文档 — 关键架构决策

## 当前阶段文档

- [1.0 完整纵切十天实施计划](./v1-complete-vertical-10-day-plan.md)
- [课程事实源驱动学习包结构实施计划](./course-fact-driven-learning-pack-structure-plan.md)
- [1.0 全量 11 节点路径与课程事实源建设计划](./full-11-node-path-and-course-facts-plan.md)
- [资料研读 1.0 实施计划](./material-study-v1-impl-plan.md)
- [路径页与节点学习工作区实施计划](./path-page-node-workspace-impl-plan.md)
- [code_lab 门禁后的演示闭环计划](./demo-loop-after-code-lab.md)
- [code_lab 门禁后的演示闭环实施计划](./demo-loop-after-code-lab-impl-plan.md)
- [演示闭环验收计划](./demo-loop-acceptance.md)
- [学习页 NotebookLM 化与启动期健康检查计划](./learning-page-notebooklm-and-startup-health-plan.md)
- [学习页练习子路由与节点反馈弹窗计划](./learn-practice-route-and-feedback-modal-plan.md)
- [真实建档最小实现计划](./real-profiling-impl-plan.md)
- [轻量用户身份入口与续学恢复实施计划](./lightweight-identity-entry-impl-plan.md)
- [LLM 画像分析接入与画像来源追踪计划](./llm-profile-analysis-impl-plan.md)
- [LLM 资源生成 Agent 接入实施计划](./llm-resource-generation-impl-plan.md)
- [快速诊断 + 最小路径规划纵切实施计划](./diagnosis-path-planning-impl-plan.md)
- [前端设计优化实施计划](./frontend-ui-optimization-impl-plan.md)
- [前端动态视觉增强实施计划](./frontend-dynamic-visual-enhancement-impl-plan.md)

## 目标

先把项目从“规格文档”推进到“可开发工程骨架”，只覆盖第一条完整闭环。

## 第一阶段范围

以下为项目早期规划，已于 v0.1 骨架阶段完成。当前推进口径见下方。

- 创建 `backend` 和 `frontend` 工程骨架。
- 先不写业务实现，只固定目录、入口和依赖边界。
- 先实现首个闭环需要的最小后端 API 和数据模型。
- 先把 `code_lab` 门禁链路放在最高优先级。

## 推荐顺序

1. 后端工程初始化
2. 数据模型和迁移
3. 首批动作驱动 API
4. `code_lab` 提交与判题链路
5. 前端三页骨架
6. 结构化知识库和诊断题库

## 当前推进口径

当前项目已完成工程骨架、运行时数据模型、迁移、健康检查、前端三页骨架 **和 code_lab 门禁纵切**。

### 已完成：code_lab 门禁 + 节点反馈闭环

- 创建演示学习会话 → 固定学习包（personalized_note / knowledge_card / practice_quiz / code_lab）
- code_lab 提交、判题、错误模式标签、风格提示标签、画像更新
- 错题卡点解析（失败代码时自动生成或更新）
- 节点反馈（含资源反馈）
- 画像更新（code_lab 判题写入 error_mode_stats/style_hint_stats，节点反馈不重复累计）
- **nextAction 推荐链**：submit_code_lab → review_mistake_analysis（推荐，非门禁）→ submit_node_feedback → demo_loop_completed
- 节点反馈门禁：至少一次有效 code_lab 判题结果（静态拒绝和基础设施失败不算）
- 跳过推荐解析信号：后端派生记录，写入 NodeFeedback.resource_completion 和画像 path_planning_hints

全部后端测试通过。详见 [演示闭环验收计划](./demo-loop-acceptance.md)。

### 已完成：演示闭环验收

- API 场景 A1/A2/B/C 的端到端验收
- 前端手工路径验证
- 数据库/画像结果确认

验收清单保留为后续真实建档、快速诊断和动态路径规划开发的回归基线。

### 已完成：真实建档纵切

- `POST /learning-sessions` 只创建 `IDLE` 学习会话
- `POST /learning-sessions/{id}/profiling-submissions` 接收建档问卷
- 建档问卷持久化为建档提交，再由 `RuleBasedProfileAnalysisService` 生成保守初始画像
- `ProfilingPage` 提供建档问卷 UI
- 建档后进入已验收的 preorder 学习包，并继续 code_lab 闭环

详见 [真实建档最小实现计划](./real-profiling-impl-plan.md)。该文档是已执行计划，保留用于回溯实现依据。

### 已完成：LLM 画像分析接入

- 以 **画像分析 Agent** 作为第一个 LLM 接入点。
- `StudentProfile.analysis_provider` 持久化（`rule_based` / `llm` / `llm_fallback_rule_based`）并通过迁移回填。
- `LearningSessionView.profilingProvider` 投影当前画像来源。
- `ProfileAnalysisService` Protocol 返回 `ProfileAnalysisResult`，`OpenAILLMClient` 接入真实 `openai` SDK。
- 默认 LLM 优先、规则兜底；严格模式（`llm_strict`）返回 503。
- `prompt` 工程 + JSON 解析容错（markdown 代码块） + 截断日志。
- code_lab / 节点反馈产生的新画像版本继承上一版 `analysis_provider`。
- 后端 87 测试 / 前端 13 测试全部通过。

详见 [LLM 画像分析接入与画像来源追踪计划](./llm-profile-analysis-impl-plan.md)。

### 下一步

- ✅ **已完成** — 快速诊断 + 最小路径规划纵切（详见 [diagnosis-path-planning-impl-plan](./diagnosis-path-planning-impl-plan.md)）。后端 153 测试、前端 14 测试全部通过。
- ✅ **已完成** — 前端设计优化（详见 [frontend-ui-optimization-impl-plan](./frontend-ui-optimization-impl-plan.md)）
- 🔜 **下一步** — 前端动态视觉增强（详见 [frontend-dynamic-visual-enhancement-impl-plan](./frontend-dynamic-visual-enhancement-impl-plan.md)）：11 种纯 CSS 微交互动效，CSS-first 策略，零动效库依赖。
- 多模块动态路径规划 → 后续迭代

### 已完成：API 契约收口

- ErrorResponse 统一三字段信封：`error`（稳定机器码）、`message`（可读说明）、`details`（结构化上下文，外层固定为对象，无附加内容时使用空对象）
- 16 个 ErrorCode 机器码集中定义在 `backend/app/api/error_codes.py`，按 HTTP 状态分层：404 按资源类型命名、409 按动作语义命名、422 按修复责任命名、503 按产品能力命名
- 后端 7 个异常处理器覆盖 RequestValidationError、ProfilingSubmissionValidationError、CodeLabSubmissionValidationError、LLMProfileAnalysisError、ConversationUnavailableError、HTTPException、Exception
- 新增 `ConversationUnavailableError` 替换 RuntimeError 作为对话不可用信号
- 核心读端点和健康检查端点均有 response_model
- OpenAPI schema 可通过 `uv run python scripts/export_openapi.py` 导出
- 前端 `ApiError` 读取 `error` 字段（替代旧 `code`），`details` 泛化为 `Record<string, unknown>`
- 后端 153 测试通过、前端 14 测试通过

## 暂不做的事（部分已被后续迭代覆盖）

- ~~不做资料研读页面。~~（**已实现**——独立 `MaterialStudyPage` 已落地，用于上传材料、QA 和局部资源生成。）
- ~~不做复杂资源生成。~~（**已实现**——LLM 资源生成 Agent 已接入，支持个性化讲义/知识卡/练习。）
- ~~不接除 **画像分析 Agent** 之外的真实模型调用。~~（**已实现**——资源生成 Agent 和资料研读 Agent 均已接入 LLM。）
- 不做完整多智能体实现。（仍为当前边界——使用 Orchestrator 调用五个专业 Agent 边界，不做自由通信式多 Agent 网络。）

## 已完成阶段的验收基线

- ✅ 能通过 `POST /api/v1/learning-sessions` 创建 IDLE 学习会话，拿到 `nextAction=submit_profiling`。
- ✅ 能从建档提交一路走到判题结果、错题解析、节点反馈、`demo_loop_completed`。
- ✅ `profilingProvider` 在建档前返回 `null`，建档后返回当前画像来源，code_lab/节点反馈后继承。
- ✅ LLM 成功、LLM 降级、LLM 严格模式异常路径均有测试覆盖。
- ✅ 后端 153 passed、前端 14 passed；Alembic 迁移 SQL 可生成。
- ✅ 真实 PostgreSQL + Piston + 前端环境端到端可通过。
