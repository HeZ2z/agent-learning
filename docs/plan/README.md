# 初步开发计划

## 当前阶段文档

- [code_lab 门禁后的演示闭环计划](./demo-loop-after-code-lab.md)
- [code_lab 门禁后的演示闭环实施计划](./demo-loop-after-code-lab-impl-plan.md)
- [演示闭环验收计划](./demo-loop-acceptance.md)
- [真实建档最小实现计划](./real-profiling-impl-plan.md)

## 目标

先把项目从“规格文档”推进到“可开发工程骨架”，只覆盖第一条完整闭环。

## 第一阶段范围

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

全部 47 个后端测试通过。详见 [演示闭环验收计划](./demo-loop-acceptance.md)。

### 已完成：演示闭环验收

- API 场景 A1/A2/B/C 的端到端验收
- 前端手工路径验证
- 数据库/画像结果确认

验收清单保留为后续真实建档、快速诊断和动态路径规划开发的回归基线。

### 下一阶段：真实建档最小实现

- `POST /learning-sessions` 只创建 `IDLE` 学习会话
- 新增 `POST /learning-sessions/{id}/profiling-submissions`
- 建档问卷持久化为建档提交，再由画像分析边界生成 `StudentProfile(v1)`
- 建档后进入已验收的 preorder 学习包，不在同一阶段接入快速诊断

详见 [真实建档最小实现计划](./real-profiling-impl-plan.md)。

## 暂不做的事

- 不做资料研读页面。
- 不做完整多智能体实现。
- 不做复杂资源生成。
- 不接真实模型调用。

## 这阶段的完成标准

- ✅ 能通过 `POST /api/v1/learning-sessions` 创建演示学习会话，并拿到固定的首个学习包和 preorder `code_lab`。
- ✅ 能从 preorder `code_lab` 提交一路走到判题结果和最小画像新版本。
- ✅ 能看到状态、任务、画像、错误模式标签和风格提示标签的流转。
- ✅ 代码实操门禁满足：code_lab 提交、判题、错误模式标签、风格提示标签和画像更新链路完整。
- ✅ 演示闭环验收：已通过真实 PostgreSQL + Piston + 前端环境的 API 和手工路径验证。
