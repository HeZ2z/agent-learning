# 快速诊断答题流程迁移试点实施计划

## Requirements Summary

目标是将 **快速诊断答题流程** 作为 Tailwind CSS + Radix primitive 的首个闭环 UI 单元迁移试点，验证新架构能在不依赖 `styles.css` 业务类的前提下承载诊断答题、题号导航、单选交互、提交门控和浏览器级无障碍交互。

本试点不改变后端动作驱动 API，不改变诊断题获取、答案提交、路径生成或学习会话状态语义。`Stepperize` 暂不作为硬依赖；若其动态步骤能力不适合后端返回题目列表，先实现项目内 `useQuestionStepper(total)`。

## Current Facts

- `frontend/src/pages/DiagnosisPage.tsx:1` 当前用 `useState` 管理 `currentIndex`。
- `frontend/src/pages/DiagnosisPage.tsx:26`、`71`、`146`、`172` 当前依赖 `diagnosis-*`、`.page`、`.page__panel` 等 `styles.css` 业务类。
- `frontend/src/pages/DiagnosisPage.tsx:163` 当前用 inline `style={{ transform: ... }}` 渲染进度条。
- `frontend/src/hooks/useDiagnosis.ts:24` 已封装诊断题加载、答案状态和提交动作，提交 payload 仍是 `{ answers }`。
- `frontend/vite.config.ts:10` 当前 Vite 插件只有 React，需要加入 Tailwind v4 Vite 插件。
- `frontend/src/styles/tokens.css:92` 已有语义 token，如 `--color-bg`、`--color-surface`、`--color-primary`、`--color-amber`。
- `frontend/src/main.tsx:4` 当前入口仍只导入 `./styles.css`，可继续保留全局 reset/app shell 与存量页面样式。

## Acceptance Criteria

- `DiagnosisPage.tsx` 不再包含这些旧业务类名：`page`、`page__`、`status-panel`、`eyebrow`、`option-chip`、`diagnosis-`、`primary-button`、`secondary-button`。
- 快速诊断页面仍通过 `fetchDiagnosisQuestions(sessionId)` 加载题目，并通过现有 `submitDiagnosis(sessionId, { answers })` 提交。
- Radix `RadioGroup` 承载单选题选项，支持键盘方向键切换选项和可见焦点。
- 题号导航满足状态规则：
  - 当前题视觉优先，使用主蓝高亮和 `aria-current="step"`。
  - 非当前已答题使用透明边框占位 + 灰底。
  - 非当前未答题使用琥珀色虚线边框 + 琥珀文字。
  - 所有题号按钮固定尺寸并保留边框占位，避免状态切换布局抖动。
  - `aria-label` 明确包含当前/已作答/未作答状态。
- 导航自由、提交把关：
  - `上一题` 只在第一题禁用。
  - `下一题` 只受最后一题边界影响，不因当前题未答而禁用。
  - 最后一题存在未答题时禁用 `提交诊断`，并在提交区就近显示未答数量提示。
  - 不弹 alert、toast 或全局顶部错误来提示未答。
- 提交中按钮显示 loading 文案/指示，并禁用重复提交。
- 移动宽度下选项卡片不溢出，交互目标高度不小于 44px。
- 浏览器级验证通过，不能只依赖代码级检查。

## Implementation Steps

1. 安装最小依赖
   - 在 `frontend/` 安装 `tailwindcss`、`@tailwindcss/vite`、`@radix-ui/react-radio-group`。
   - 暂不引入 Shadcn CLI、`components.json`、路径别名、`class-variance-authority`、`tailwind-merge` 或 `lucide-react`。

2. 接入 Tailwind v4 CSS-first
   - 修改 `frontend/vite.config.ts`，导入 `@tailwindcss/vite` 并在 `plugins` 中加入 `tailwindcss()`。
   - 在现有 CSS 入口链路中加入 `@import "tailwindcss";`，同时保留 `tokens.css`、`global.css` 和 `styles.css` 的存量路径，避免其他页面断样式。
   - 用 `@theme` 映射首批 15-20 个 token，优先覆盖快速诊断需要的颜色、圆角和阴影：
     - colors: `page`、`surface`、`surface-muted`、`border-main`、`border-strong`、`text-main`、`text-muted`、`primary`、`primary-hover`、`primary-soft`、`warning`、`danger`、`danger-soft`
     - radius: `card`、`button`、`pill`
     - shadow: `card`、`card-hover`
   - 不全量搬运 `--space-*`，间距先使用 Tailwind 默认 scale。

3. 新建局部 stepper hook
   - 新建 `frontend/src/hooks/useQuestionStepper.ts`，输入 `total`，返回 `currentIndex`、`next`、`prev`、`jumpTo`、`isFirst`、`isLast`。
   - `jumpTo` 必须夹紧边界，`total` 变化时避免 `currentIndex` 越界。
   - 不把后端题目建模成静态 Stepperize 步骤。

4. 封装诊断单选选项
   - 新建 `frontend/src/components/DiagnosisRadioGroup.tsx` 或在 `DiagnosisPage.tsx` 内局部组合 Radix `RadioGroup`。
   - 每个选项使用 `RadioGroup.Item` 作为整块卡片，包含可见 radio indicator。
   - 选中状态不能只靠颜色表达：至少同时改变边框/背景，并显示 indicator。
   - 使用 Tailwind class 表达 hover、focus-visible、data-state checked 和 disabled/loading 状态。

5. 重写 `DiagnosisPage.tsx` 视图层
   - 保留 `useDiagnosis` 的数据和提交接口。
   - 替换旧 `QuestionCard` 和 `QuestionTracker` 的全局类名为 Tailwind。
   - 页面容器、标题、卡片、进度、按钮、错误提示全部使用 Tailwind；不再引用 `styles.css` 业务类。
   - 移除进度条 inline `style` 或把动态宽度限制在必要范围；优先用结构化文本 `第 X / N 题` 和题号导航表达进度。
   - 计算 `unansweredQuestionIndices`、`unansweredCount`、`hasUnanswered`，最后一题时展示就近提示。

6. 更新测试
   - 补充或调整前端测试，覆盖 `useQuestionStepper` 边界行为。
   - 如现有 `App.test.tsx` 或诊断相关测试受 class 变化影响，改为语义查询（role/name/text），不要绑定样式类。

7. 清理与保留
   - 不在本试点中删除 `styles.css` 的旧诊断规则，避免误伤其他页面或未完成迁移引用。
   - 只确保 `DiagnosisPage.tsx` 自身不再引用旧业务类。

## Verification Steps

代码级检查：

```bash
cd frontend
pnpm lint
pnpm typecheck
pnpm test
pnpm build
rg "page__|status-panel|eyebrow|option-chip|diagnosis-|primary-button|secondary-button" src/pages/DiagnosisPage.tsx
```

浏览器级验证：

- 启动前端 dev server，进入快速诊断页面。
- 验证题目加载成功，加载态和错误态视觉正常。
- 使用 Tab 聚焦进入 Radix RadioGroup，方向键可切换并选择 A/B/C/D。
- 验证选项卡片选中态有 radio indicator，不只靠颜色。
- 未答题点击 `下一题` 可继续；返回后答案保持。
- 题号导航当前/已答/未答状态符合规则，状态切换无明显布局抖动。
- 最后一题未全部作答时，提交按钮禁用并显示就近提示；点击未答题号可补答。
- 提交时按钮进入提交中状态并禁用重复提交。
- 在移动宽度下检查题号导航、选项卡片和按钮不溢出，点击目标高度不小于 44px。

## Risks and Mitigations

- **Tailwind v4 包或 Vite 插件安装失败**：先按官方 v4 Vite 路径处理；若包生态与当前环境冲突，再降级 Tailwind v3，并记录为 ADR-0023 的 follow-up。
- **Tailwind base 与现有全局 CSS 顺序冲突**：保持 `tokens.css` 和 `global.css` 的基础层稳定，优先让 DiagnosisPage 脱离业务类，而不是全站改 CSS 顺序。
- **Radix RadioGroup 改变选项键盘行为**：用浏览器和测试验证 Tab/Arrow 行为，确保不手写重复键盘逻辑。
- **页面视觉与旧页面不一致**：以已确认的 Tailwind token 映射为准，保留克制备考工具风，不引入营销化或 MD3 风格。
- **未答提示过强**：只在最后一题提交区就近展示，不在跳题时弹窗或 toast。

## Out of Scope

- 不迁移 PathPage、LearningWorkspace、MaterialStudyPage 或 UserProfilePage。
- 不删除全局 `styles.css` 旧规则。
- 不引入 Shadcn CLI 或通用 Button 组件。
- 不改变后端 API、学习会话状态、路径节点状态或诊断提交语义。
- 不做全站视觉回归，只做快速诊断试点的浏览器级交互验证。

