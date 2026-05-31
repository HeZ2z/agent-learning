# 前端页面体验优化规范 v0.1

## 背景

本规范来自对本地前端服务 `http://localhost:5173/` 的页面巡检。巡检范围覆盖：

- 起始页
- 建档页
- 快速诊断页
- 学习页工作台
- 路径页
- 已实现但尚未充分样式化的节点反馈弹窗

当前前端设计语言偏极简工具风：白底、蓝色主色调、少动画、少装饰。后续优化应延续该方向，不引入重装饰营销风格，也不以整套 UI 组件库替换现有界面。

## 目标

1. 修复建档页、诊断页和反馈弹窗退回浏览器默认表单样式的问题。
2. 将建档问卷和快速诊断从长表单改造成低认知负担的分步流程。
3. 建立可复用的轻量表单、选项、弹窗和状态表达规范。
4. 保持现有 React + Vite + TypeScript 技术栈和手写 CSS 路线。
5. 提升桌面和移动端可读性、可访问性和状态表达清晰度。

## 非目标

- 不引入 Ant Design、MUI 等整套 UI 组件库。
- 不用 Tailwind CSS 彻底替换现有 `styles.css`。
- 不改变后端动作驱动 API 和学习会话状态机。
- 不新增与学习闭环无关的营销页、仪表盘页或装饰性页面。
- 不在前端自行推导业务状态；状态仍以后端 `nextAction`、`state`、`actionState` 等投影为准。

## 当前主要问题

### 1. 组件 class 与 CSS 定义脱节

多个页面已经使用了组件级 class，但 `styles.css` 中缺少对应规则，导致页面回退为浏览器默认控件样式。

受影响的主要位置：

- `src/pages/ProfilingPage.tsx`
  - `page--profiling`
  - `profiling-form`
  - `profiling-fieldset`
  - `option-chip`
  - `option-chip--disabled`
  - `inline-input`
  - `inline-textarea`
- `src/pages/DiagnosisPage.tsx`
  - `page--diagnosis`
  - `diagnosis-form`
  - `diagnosis-question`
  - `question-prompt`
  - `difficulty-tag`
  - `difficulty-tag--medium`
  - `difficulty-tag--hard`
  - `option-chip--selected`
- `src/components/NodeFeedbackModal.tsx`
  - `modal-overlay`
  - `modal`
  - `modal__header`
  - `modal__subtitle`
  - `modal__summary`
  - `modal__form`
  - `modal__actions`
  - `modal__success`

这是最高优先级问题。若不先补齐这些样式，后续讨论弹窗、问卷和诊断流程都会建立在不稳定的视觉基础上。

### 2. 建档页信息密度过高

建档页当前一次性展示 8 个字段组：

- 薄弱模块
- 舒适模块
- 卡点类型
- 资源偏好
- 学习节奏
- 讲解风格偏好
- 每日可用时长
- 补充说明

桌面端字段组横向过宽，移动端滚动过长。用户需要在进入学习前一次性处理过多选择，容易造成决策压力。

### 3. 快速诊断页缺少答题流程感

诊断页当前将 5 道单选题全部铺在同一面板中。问题与选项挤在一行，难以扫描，也缺少：

- 当前进度
- 单题焦点
- 已答/未答反馈
- 提交前检查
- 更明显的难度标记

诊断是高意图任务，应比普通表单更像一个短流程，而不是字段集合。

### 4. 节点反馈弹窗缺少完整模态框体验

`NodeFeedbackModal` 已有基本行为：

- 居中模态语义
- ESC 关闭
- 点击遮罩关闭
- 提交成功后短暂展示成功态再跳转

但缺少完整 UI 与可访问性约束：

- 缺少 overlay 和 dialog 样式
- 缺少入场/退场动画
- 缺少 `aria-modal`
- 缺少显式关闭按钮
- 缺少焦点锁定和关闭后焦点回收
- 成功态视觉弱

### 5. 学习页存在工程化表达外露

学习页工作台整体完成度较高，三栏结构清晰。但部分信息更像调试信息：

- UUID 直接作为主要内容展示
- `AWAITING_FEEDBACK` 直接暴露给用户
- `LLM 生成失败` 作为红色信息出现在主界面

这些内容应转换成用户语言，并将技术细节降级为次级信息。

### 6. 路径页当前更像调试页

路径页主要展示会话 ID、学生 ID、画像 ID、状态和当前学习包缺失。它对用户的学习路径理解帮助有限。

路径页应表达学习进度和下一步，而不是优先暴露后端字段。

## 推荐设计方向

### CSS 架构

继续保持手写 CSS，但补齐设计 token 和组件样式边界。

建议拆分方向：

- `tokens.css`
  - color
  - typography
  - spacing
  - radius
  - shadow
  - focus ring
  - motion
- `global.css`
  - reset
  - body
  - base typography
  - app shell
- 组件级 CSS
  - `FormControls.module.css`
  - `Dialog.module.css`
  - `ProfilingWizard.module.css`
  - `DiagnosisFlow.module.css`

若暂不拆文件，也应先在 `styles.css` 中按组件块补齐缺失 class，避免大范围重构。

### 表单选项

checkbox 和 radio 不应直接裸露为浏览器默认样式。推荐使用 option chip/card：

- 默认：白底、细边框、轻微 hover
- 选中：蓝色边框、浅蓝背景、清晰 check/radio 状态
- 禁用：低对比文字、禁用 cursor、保留原因文案
- focus：可见 focus ring
- 移动端：最小点击高度不低于 44px

选项排列规则：

- 桌面端可多列，但每项有稳定最小宽度。
- 移动端自然换行，避免一行塞多个长中文选项。
- 长选项应允许换行，不截断关键内容。

### 建档页

推荐从长表单改为分步问卷。

桌面端推荐形态：

- 居中 modal wizard 或页面内 stepper。
- 宽度建议 `680px` 到 `760px`。
- 顶部显示步骤标题和进度。
- 主体只展示当前步骤问题。
- 底部固定操作区：上一步、下一步、提交。

移动端推荐形态：

- 全屏 dialog 或独立步骤页。
- 不使用窄小居中弹窗。
- 底部操作按钮固定，避免用户滚动到底部才能继续。

推荐步骤：

1. 知识模块
   - 薄弱模块
   - 舒适模块
2. 学习卡点
   - 卡点类型
   - 资源偏好
3. 学习偏好
   - 学习节奏
   - 讲解风格
   - 每日可用时长
4. 补充说明与确认
   - 备注
   - 提交前摘要

### 快速诊断页

推荐从多题平铺改为逐题卡片。

基础体验：

- 顶部显示 `第 1 / 5 题`。
- 每次只突出一道题。
- 选项使用大点击区域。
- 已选答案有明确选中态。
- 最后一题后显示提交按钮。
- 提交前若有未答题，提示并定位。

桌面端可选增强：

- 左侧或顶部显示题号导航。
- 已答、当前、未答有不同状态。

移动端：

- 单题单屏优先。
- 底部固定上一题/下一题按钮。
- 避免所有题目堆叠造成长滚动。

### 通用 Dialog / Modal

建议抽象一个轻量 Dialog primitive，供节点反馈、诊断摘要、确认操作等场景复用。

最小能力：

- overlay
- dialog shell
- title / description / body / footer slots
- ESC 关闭
- 遮罩点击关闭，可配置
- 显式关闭按钮
- `role="dialog"`
- `aria-modal="true"`
- 初始焦点
- focus trap
- 关闭后焦点回收
- 入场/退场 fade + scale
- `prefers-reduced-motion` 支持

不建议一开始做成大而全的 wizard 框架。建档和诊断可以先共享 Dialog shell，再各自实现流程状态。

### 节点反馈弹窗

节点反馈弹窗应是“学习节点收尾确认”，不是普通表单。

推荐结构：

1. Header
   - 标题：节点反馈
   - 说明：提交后将结束当前学习节点
2. Summary
   - 当前学习节点
   - code lab 结果
   - 系统建议
3. Form
   - 自评掌握程度
   - 是否需要更多帮助
   - 花费时间
4. Footer
   - 取消
   - 提交反馈
5. Success
   - 明确成功 icon / 文案
   - 说明即将进入路径页

成功态停留 1.2s 可以保留，但提交中和成功态都应禁用重复提交。

### 学习页工作台

保留当前三栏结构。优化重点不是重做布局，而是降低工程化信息占比。

建议：

- `AWAITING_FEEDBACK` 显示为 `待完成反馈`。
- `模型降级为规则画像` 可显示为 `使用规则画像`，详情放 tooltip。
- `LLM 生成失败，已回退静态资源` 改为 `已切换到内置资源`，错误细节折叠。
- 会话 UUID 不应作为首屏强信息；可放到“技术信息”折叠区。
- 右侧资源生成占位应降低空白感，表达“完成代码练习后生成”。

### 路径页

路径页应从调试字段展示改为学习进度视图。

推荐结构：

- 当前学习阶段时间线
  - 已建档
  - 已诊断
  - 学习中
  - 待反馈
  - 已完成
- 当前节点摘要
- 下一步行动
- 学习包状态
- 技术信息折叠区

空状态不应只显示“暂无”，应说明为什么暂无，以及用户下一步该做什么。

## 实施顺序

### 阶段 1：补齐缺失样式

范围：

- `profiling-fieldset`
- `option-chip`
- `option-chip--selected`
- `option-chip--disabled`
- `inline-input`
- `inline-textarea`
- `diagnosis-question`
- `question-prompt`
- `difficulty-tag`
- `modal-overlay`
- `modal`
- `modal__*`

验收：

- 建档页不再出现浏览器默认 fieldset 视觉。
- 诊断页选项不再挤在单行。
- 节点反馈弹窗打开时有真实遮罩和 dialog 样式。

### 阶段 2：抽轻量 Dialog primitive

范围：

- 复用 overlay、dialog、header、body、footer、close 行为。
- 迁移 `NodeFeedbackModal` 到该 primitive。

验收：

- ESC、遮罩点击、关闭按钮行为一致。
- 键盘 focus 不逃出弹窗。
- 支持 reduced motion。

### 阶段 3：建档页分步化

范围：

- 将 8 个字段组拆成 4 个步骤。
- 增加步骤进度和提交前摘要。

验收：

- 桌面端首屏只出现当前步骤问题。
- 移动端不再一次性滚动完整问卷。
- 必填项缺失时能给出明确反馈。

### 阶段 4：诊断页答题流程化

范围：

- 逐题卡片或短流程 stepper。
- 题号进度、选项卡片、已答状态。

验收：

- 用户能清楚知道当前第几题。
- 未答题不能误提交。
- 移动端每题阅读不拥挤。

### 阶段 5：学习页和路径页文案整理

范围：

- 转换原始状态码、UUID、LLM 错误信息。
- 增加用户语言状态说明。
- 技术信息折叠。

验收：

- 首屏不再以原始后端字段作为主要信息。
- 路径页能表达当前学习阶段和下一步。

## 验收标准

### 视觉

- 页面整体保持白底、蓝色主色、低装饰工具风。
- 表单、卡片、弹窗使用一致的圆角、边框、间距和阴影。
- 不出现浏览器默认 fieldset/legend 视觉。
- 不出现长选项文字挤压或不可读。

### 响应式

- 390px 宽移动端无横向溢出。
- 选项点击区域不小于 44px 高。
- 建档和诊断不依赖超长滚动完成核心任务。

### 可访问性

- 所有交互控件有可见 focus 状态。
- Dialog 使用 `aria-modal="true"`。
- Dialog 打开后焦点进入弹窗，关闭后回到触发按钮。
- ESC 行为一致。
- 动画遵守 `prefers-reduced-motion`。

### 性能

- 动画优先使用 CSS transition，不引入动画库。
- Dialog、诊断流程等非首屏组件可按需懒加载。
- 不为弹窗重复注册全局事件监听。
- 避免为纯样式问题引入大体积 UI 库。

### 回归验证

建议至少覆盖以下人工路径：

1. 打开起始页，创建演示学习会话。
2. 完成建档问卷。
3. 完成快速诊断。
4. 进入学习页，检查三栏工作台。
5. 进入练习页并触发节点反馈弹窗。
6. 提交反馈后进入路径页。
7. 使用 390px 移动端视口重复关键流程。

建议命令：

```text
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

## 决策记录

当前推荐路线是：

- 保持手写 CSS。
- 先补齐缺失组件样式。
- 后续再逐步拆出设计 token 和组件级 CSS Modules。
- 复杂交互优先抽 headless Dialog primitive。
- 不进行 Tailwind 或整套 UI 库迁移。

该路线风险最低，能最大程度保留现有极简工具风，并直接解决当前页面粗糙的主要原因。
