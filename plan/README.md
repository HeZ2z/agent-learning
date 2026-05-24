# 初步开发计划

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

当前项目已完成工程骨架、运行时数据模型、迁移、健康检查和前端三页骨架。
下一阶段验收收窄为 `code_lab` 门禁纵切：

- 创建一个演示学习会话后，系统返回固定的第一个学习节点和 `code_lab` 学习包。
- 演示学习会话必须通过 `POST /api/v1/learning-sessions` 创建；seed 数据只能用于测试，不能作为演示路径入口。
- v0.1 的 `POST /api/v1/learning-sessions` 使用固定模板创建初始画像、第一条路径、第一个学习包和 preorder `code_lab` 资源，不实现完整建档/诊断/动态路径规划。
- 第一个学习包仍包含 `personalized_note`、`knowledge_card`、`practice_quiz` 和 `code_lab` 四类资源；code_lab 门禁阶段只有 `code_lab` 必须具备提交交互，其他资源可先固定模板只读。
- v0.1 的 `POST /api/v1/learning-sessions` 不做幂等或按 `studentId` 自动复用；重复 POST 创建多个会话，前端负责禁用重复点击。
- `GET /api/v1/learning-sessions/{sessionId}` 返回当前学习状态投影，嵌入当前学习包和资源摘要；禁止透传 ORM 内部字段。
- `POST /api/v1/learning-sessions` 返回 `201 Created`、`Location` header 和同一个 `LearningSessionView`，前端创建后不需要强制再 GET。
- 固定模板创建后的会话状态为 `AWAITING_FEEDBACK`；code_lab 提交只允许在该状态且资源属于当前学习包时发生，否则返回 `409 Conflict`。
- 第一个 `code_lab` 固定为二叉树前序遍历函数补全。
- 学生提交多行代码后，后端完成判题、持久化原始代码和结果。
- 判题结果必须包含 `passed`、`failedCases`、`errorModeTags`、`styleHints` 和 `sourceRefs`。
- 画像分析链路消费 `errorModeTags` 和 `styleHints`，分别更新学生画像中的错误模式统计、风格提示统计和代码能力证据。
- 前端只接真实链路：展示任务、提交代码、轮询结果、展示错因标签；不模拟完整学习流程。
- 实现上先同步完成固定 code_lab 判题，但保留 `202 Accepted`、`taskId` 和轮询接口的异步契约。
- 同步判题必须调用隔离的 Piston 服务，不允许在 FastAPI 进程内执行学生代码；Piston 调用必须设置超时，超时标记为任务失败。
- `code_lab_submission` 任务进入 `completed` 前，必须已经完成本次提交引发的最小画像更新；画像更新失败时任务不能标记为完成。
- 最小画像更新通过创建新的 `StudentProfile` 版本完成，并更新 `LearningSession.current_profile_id`；v0.1 不新增公开画像版本历史 API。
- 第一个 preorder code_lab 只能在 `errorModeTags` 返回该题允许的错误模式标签；通过但非期望风格只进入 `styleHints`。

## 实现前置条件

在实现 code_lab 提交与判题逻辑前，必须先修正后端 schema：

- 从 `ERROR_MODE_TAGS` 移除 `ITERATIVE_NOT_EXPECTED`。
- 新增 `STYLE_HINT_TAGS`，首个值为 `ITERATIVE_NOT_EXPECTED`。
- `CodeLabSubmission` 增加 `style_hints` 字段。
- `StudentProfile` 增加 `style_hint_stats` 字段。
- 增加 Alembic 迁移，使数据库结构与 ORM 对齐。
- 增加回归测试：preorder 迭代实现通过时，`passed=true`、`error_mode_tags=[]`、`style_hints=["ITERATIVE_NOT_EXPECTED"]`。

## 暂不做的事

- 不做资料研读页面。
- 不做完整多智能体实现。
- 不做复杂资源生成。
- 不接真实模型调用。

## 这阶段的完成标准

- 能通过 `POST /api/v1/learning-sessions` 创建演示学习会话，并拿到固定的首个学习包和 preorder `code_lab`。
- 能从 preorder `code_lab` 提交一路走到判题结果和最小画像新版本。
- 能看到状态、任务、画像、错误模式标签和风格提示标签的流转。
- 能手动验证主流程是否稳定。
