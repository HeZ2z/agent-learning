# 初步开发计划

> 本文档是 `docs/plan/` 目录的索引与阶段脉络说明。它追溯了从工程骨架到当前 1.0 完整纵切的开发历程，主要作为历史上下文和回归基线。
>
> 要理解当前系统能力，优先阅读：
> - `backend/README.md` — 后端能力总览与 API 分组
> - `frontend/README.md` — 前端页面结构与路由
> - `CONTEXT.md` — 领域词汇与产品边界
> - ADR 文档 — 关键架构决策

## 总体状态

> **评估日期**: 2026-06-22 | **代码基线**: 后端 329 passed / 1 failed（跨学生删除授权边界），前端 lint/typecheck/test(15)/build 通过，Alembic SQL 可生成
>
> 当前项目处于 [1.0 完整纵切十天计划](./v1-complete-vertical-10-day-plan.md) 的 **Day 8（前端集成收口）与 Day 9（端到端验收）之间**。已完成 Day 1-5 以及 Day 3 的升级确认，Day 6-8 部分完成，Day 9-10 未完成。

## 计划文档索引

### 🚧 当前实施中（2 份）

| 计划文件 | 状态 |
|---|---|
| [code_lab 练习样例与运行尝试实施计划](./code-lab-practice-runs-and-examples-plan.md) | 待实施；只服务深模块 code_lab，code_case 不接运行尝试 |
| [学习页资源生成工作台实施计划](./resource-studio-impl-plan.md) | 待实施；右栏辅助资源、版本历史、typed citations、snippet 高亮 |

### 🟡 待实施（2 份）

| 计划文件 | 状态 |
|---|---|
| [Agent Runtime orchestration module + tool pool module 重构计划](./agent-runtime-orchestration-and-tool-pool-refactor-plan.md) | 待实施；先收 orchestration module，再收 tool pool module，仍保持单后端服务 |
| [多 Agent 可见协作与富资料上传实施计划](./multi-agent-visible-collaboration-impl-plan.md) | 待实施；Agent Team 展示、资源子 Agent、Critic/Council 治理闭环、Office/OCR/多文件上传 |

### 🔧 当前专项实施（1 份）

| 计划文件 | 状态 |
|---|---|
| [Critic/Council 资源治理闭环实施计划](./critic-council-governance-impl-plan.md) | 待实施；资源版本治理、双 Critic 审阅、Owner 修订和条件触发 Council |

### ✅ 已完成（14 份）

| 计划文件 | 完成日期/评估 |
|---|---|
| [API 契约基线实施计划](./api-contract-baseline-impl-plan.md) | 2026-06-06 |
| [code_lab 门禁后的演示闭环计划](./demo-loop-after-code-lab.md) | 历史完成 |
| [code_lab 门禁后的演示闭环实施计划](./demo-loop-after-code-lab-impl-plan.md) | 历史完成 |
| [演示闭环验收计划](./demo-loop-acceptance.md) | 历史完成 |
| [真实建档最小实现计划](./real-profiling-impl-plan.md) | 历史完成 |
| [LLM 画像分析接入与画像来源追踪计划](./llm-profile-analysis-impl-plan.md) | 2026-05-28 |
| [快速诊断 + 最小路径规划纵切实施计划](./diagnosis-path-planning-impl-plan.md) | 历史完成 |
| [前端设计优化实施计划](./frontend-ui-optimization-impl-plan.md) | 历史完成 |
| [学习页 NotebookLM 化与启动期健康检查计划](./learning-page-notebooklm-and-startup-health-plan.md) | 历史完成 |
| [轻量用户身份入口与续学恢复实施计划](./lightweight-identity-entry-impl-plan.md) | 2026-06-22 确认 |
| [LLM 资源生成 Agent 接入实施计划](./llm-resource-generation-impl-plan.md) | 2026-06-22 确认 |
| [学习页练习子路由与节点反馈弹窗计划](./learn-practice-route-and-feedback-modal-plan.md) | 2026-06-22 确认 |
| [路径页与节点学习工作区实施计划](./path-page-node-workspace-impl-plan.md) | 2026-06-22 确认 |
| [1.0 全量 11 节点路径与课程事实源建设计划](./full-11-node-path-and-course-facts-plan.md) | 2026-06-22 确认 |

### 🟡 核心已完成 / 待收尾（2 份）

| 计划文件 | 状态 |
|---|---|
| [课程事实源驱动学习包结构实施计划](./course-fact-driven-learning-pack-structure-plan.md) | Phase 1-4 已落地；代码练习题面/运行尝试纵切待补 |
| [资料研读 1.0 实施计划](./material-study-v1-impl-plan.md) | 核心已实现；3 项端到端验收待补 |

### 🔜 已延期（1 份）

| 计划文件 | 状态 |
|---|---|
| [前端动态视觉增强实施计划](./frontend-dynamic-visual-enhancement-impl-plan.md) | 待 Day 10 封版后评估 |

### 📊 总控计划

[1.0 完整纵切十天实施计划](./v1-complete-vertical-10-day-plan.md) — 当前进度：Day 1-5 ✅，Day 6-8 🟡，Day 9-10 ❌

---

## 当前推进口径

项目已完成工程骨架、数据模型、迁移、健康检查、前端页面结构以及以下关键纵切：

### 已完成：code_lab 门禁 + 节点反馈闭环

- 创建学习会话 → 固定学习包（personalized_note / knowledge_card / practice_quiz / code_lab）
- code_lab 提交、判题、错误模式标签、风格提示标签、画像更新
- 错题卡点解析（失败代码时自动生成或更新）
- 节点反馈（含资源反馈）
- 画像更新（code_lab 判题写入 error_mode_stats/style_hint_stats，节点反馈不重复累计）
- **nextAction 推荐链**：submit_code_lab → review_mistake_analysis（推荐，非门禁）→ submit_node_feedback → demo_loop_completed
- 节点反馈门禁：至少一次有效 code_lab 判题结果（静态拒绝和基础设施失败不算）

详见 [演示闭环验收计划](./demo-loop-acceptance.md)。

### 已完成：真实建档纵切

- `POST /identity` 创建/恢复轻量用户身份
- `POST /learning-sessions` 创建 `IDLE` 学习会话
- `POST /learning-sessions/{id}/profiling-submissions` 接收建档问卷
- `RuleBasedProfileAnalysisService` 生成保守初始画像，LLM 优先分析 + 规则兜底
- 建档后进入诊断 → 路径规划 → 学习包 → code_lab 闭环

详见 [真实建档最小实现计划](./real-profiling-impl-plan.md)。

### 已完成：LLM 画像分析接入

- `StudentProfile.analysis_provider` 持久化（`rule_based` / `llm` / `llm_fallback_rule_based`）
- 默认 LLM 优先、规则兜底；严格模式（`llm_strict`）返回 503
- `prompt` 工程 + JSON 解析容错（markdown 代码块）+ 截断日志
- code_lab / 节点反馈产生的新画像版本继承上一版 `analysis_provider`

### 已完成：快速诊断 + 路径规划

- 五模块诊断评测（规则选题 + LLM 内容增强）
- `PathPlanningService` 生成全量 11 节点路径，按画像驱动排序
- `CourseFactLoader` 加载课程事实源，`ResourceTemplateAnchor` 类型化锚点
- 路径节点状态机：locked → available → in_progress → completed
- open_node 懒生成学习包

### 已完成：API 契约收口

- ErrorResponse 统一三字段信封：`error`（稳定机器码）、`message`（可读说明）、`details`（结构化上下文）
- 16 个 ErrorCode 机器码集中定义在 `backend/app/api/error_codes.py`
- 7 个异常处理器覆盖所有错误场景
- OpenAPI schema 可通过 `uv run python scripts/export_openapi.py` 导出

### 已完成：LLM 资源生成接入

- LLM 资源生成 Agent：包级结构化输出、schema 校验、整包 static 回退
- 支持五模块学习包（personalized_note / knowledge_card / practice_quiz）

### 已完成：资料研读（核心功能）

- 独立 `MaterialStudyPage`：材料上传、material-session、摘要、QA、局部资源
- QA 采用"始终尝试回答"模式（无拒绝门禁）
- 回流信号 → 节点反馈消费弱信号 → 画像更新
- NotebookLM 式中央区视觉复用（`ChatPanelShell`/`ChatBubble`/`ChatComposer`）

### 下一步（按优先级）

1. **Day 9 端到端验收与缺陷修复**
   - 修复跨学生删除授权边界测试失败（1 个用例）
   - 深模块 code_lab 成功/失败路径端到端验收
   - 四个浅模块 code_case 路径验收
   - 资料研读 8 条验收脚本回归
2. **Day 10 演示封版**
   - 固化 `.env.example`/Docker Compose/启动命令/演示脚本
3. **延期评估** — 前端动态视觉增强（11 种 CSS 微交互动效）

---

## 目标

先把项目从"规格文档"推进到"可开发工程骨架"，只覆盖第一条完整闭环。

## 第一阶段范围

以下为项目早期规划，已于 v0.1 骨架阶段完成。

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

## 暂不做的事（部分已被后续迭代覆盖）

- ~~不做资料研读页面。~~（**已实现**——独立 `MaterialStudyPage` 已落地。）
- ~~不做复杂资源生成。~~（**已实现**——LLM 资源生成 Agent 已接入。）
- ~~不接除 **画像分析 Agent** 之外的真实模型调用。~~（**已实现**——资源生成 Agent 和资料研读 Agent 均已接入 LLM。）
- 不做完整多智能体实现。（仍为当前边界——使用 Orchestrator 调用五个专业 Agent 边界，不做自由通信式多 Agent 网络。）

## 已完成阶段的验收基线

- ✅ 能通过 `POST /identity` 创建/恢复轻量用户身份。
- ✅ 能从建档提交一路走到判题结果、错题解析、节点反馈、`demo_loop_completed`。
- ✅ `profilingProvider` 在建档前返回 `null`，建档后返回当前画像来源，code_lab/节点反馈后继承。
- ✅ LLM 成功、LLM 降级、LLM 严格模式异常路径均有测试覆盖。
- ✅ `CourseFactLoader.node_count == 11`，`PathPlanningService` 生成全量 11 节点路径。
- ✅ 后端 329 passed / 1 failed（跨学生删除授权边界），前端 15 passed；Alembic 迁移 SQL 可生成。
- ✅ 真实 PostgreSQL + Piston + 前端环境端到端可通过。
