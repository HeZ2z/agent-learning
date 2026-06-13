# Implementation Plan: 前端设计优化 v0.1

> **历史状态说明**：本文档追溯前端 UI 优化阶段的实现。文中包含的 `LearnPage`、`LearnPracticePage` 引用属于当时主路径页面，当前已演进为以路径页为中心的导航模型。
>
> 保留供 CSS 模块、动画、响应式布局等设计决策的历史追溯。当前页面结构见 `frontend/README.md`。

## Overview

对前端 6 个页面（起始页、建档页、诊断页、学习页、练习页、路径页）和 11 个组件进行全面设计优化。核心策略：

- **CSS 架构**：保持手写 CSS，引入 CSS Modules + 三层设计 Token 体系（克制版，70-90 个 token）
- **组件库**：不引入整套 UI 库；复杂交互选择性引入 headless primitives（Dialog）
- **代码优化**：抽独立 hook（useCodeLabSubmission、useDiagnosis、useProfilingForm、useWorkspace）+ 请求去重
- **交互升级**：建档页从长表单改为分步向导，诊断页从多题平铺改为逐题流程
- **文案整理**：去除工程化表达，路径页从调试视图改为学习进度视图

本计划覆盖 CSS 拆分、样式补齐、hook 提取、Dialog primitive、交互流程改造、文案映射六个阶段。每个阶段独立可验收。

**设计决策见** [ADR 0012](../adr/0012-css-modules-and-design-tokens.md)。领域术语见 [CONTEXT.md](../../CONTEXT.md) 中 **设计 Token**、**CSS Modules**、**Primitive 组件**、**Dialog Primitive**、**建档向导**、**诊断答题流程**、**工程化表达** 等条目。

**依赖顺序**：Phase 1 (Token + CSS 拆分) → Phase 2 (补齐样式，依赖 1) → Phase 3 (抽 hook，依赖 2) → Phase 4 (Dialog primitive，依赖 3) → Phase 5 (交互升级，依赖 4) → Phase 6 (文案整理，独立可并行)。

---

## Current Facts

- 前端技术栈：React 19 + Vite 5 + TypeScript（严格模式）+ Vitest
- 样式现状：单文件 `src/styles.css`（980 行），15 个 CSS 变量，无 CSS Modules
- 组件现状：11 个组件，6 个页面，手动 Hash 路由
- API 层：`src/lib/api/` 下 `request.ts`、`health.ts`、`learning.ts` 共 11 个端点封装
- 类型：`src/lib/types.ts`（~360 行），`NextAction` 为手写 string union
- 设计语言：极简工具风——白底、蓝色主色调、少动画、少装饰
- 已有模态框：`NodeFeedbackModal.tsx`，手写 overlay + dialog，支持 ESC 关闭、遮罩点击关闭，但缺少样式和动画
- 测试：14 个前端测试全部通过（`pnpm test`）
- Vite 对 `.module.css` 零配置支持

---

## Phase 1: 设计 Token 体系 + CSS 文件拆分

### 1a. 新建 tokens.css

**文件**: `frontend/src/styles/tokens.css`

建立三层 Token 体系（克制版，目标 70-90 个）：

**Layer 1 — Raw tokens**（只供语义 token 引用，组件不直接消费）：

```css
:root {
  /* Gray scale */
  --gray-50: #f8fafc;
  --gray-100: #f4f6f8;
  --gray-200: #eef3f8;
  --gray-300: #d8e0ec;
  --gray-400: #b9c6d8;
  --gray-500: #94a3b8;
  --gray-600: #647084;
  --gray-700: #40516a;
  --gray-800: #2d3748;
  --gray-900: #172033;

  /* Blue */
  --blue-100: #e7efff;
  --blue-200: #cbd9f2;
  --blue-300: #c8d8f8;
  --blue-500: #2457d6;
  --blue-600: #2457d6;
  --blue-700: #173fa4;

  /* Accent */
  --teal-600: #0f766e;
  --teal-100: #dff7ef;
  --amber-600: #b7791f;
  --red-600: #b42318;
  --red-100: #fef2f2;

  /* Spacing scale */
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 24px;
  --space-8: 32px;
  --space-10: 40px;

  /* Radius */
  --radius-sm: 6px;
  --radius-md: 8px;
  --radius-lg: 10px;
  --radius-xl: 14px;
  --radius-full: 999px;

  /* Shadow */
  --shadow-line: 0 1px 0 rgb(15 23 42 / 5%);
  --shadow-soft: 0 18px 48px rgb(30 41 59 / 8%);
  --shadow-card: 0 10px 24px rgb(15 23 42 / 8%);
  --shadow-button: 0 8px 16px rgb(36 87 214 / 16%);

  /* Typography */
  --font-sans: "SF Pro Text", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  --font-mono: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  --font-size-xs: 0.72rem;
  --font-size-sm: 0.8rem;
  --font-size-base: 0.875rem;
  --font-size-md: 0.9rem;
  --font-size-lg: 1rem;
  --font-size-xl: 1.25rem;
  --font-weight-normal: 400;
  --font-weight-semibold: 600;
  --font-weight-bold: 700;
  --font-weight-heavy: 750;
  --font-weight-extrabold: 800;
  --line-height-base: 1.5;
  --line-height-tight: 1.35;

  /* Focus ring */
  --focus-ring: 0 0 0 2px var(--blue-100), 0 0 0 4px rgb(36 87 214 / 20%);
}
```

**Layer 2 — Semantic tokens**（组件主要消费层）：

```css
:root {
  --color-bg: #f4f6f8;
  --color-bg-gradient: linear-gradient(180deg, #f7f9fc 0%, #eef3f8 100%);
  --color-surface: #ffffff;
  --color-surface-muted: var(--gray-50);
  --color-surface-strong: var(--blue-100);
  --color-border: var(--gray-300);
  --color-border-strong: var(--gray-400);
  --color-text: var(--gray-900);
  --color-text-muted: var(--gray-600);
  --color-primary: var(--blue-500);
  --color-primary-hover: var(--blue-700);
  --color-primary-soft: var(--blue-100);
  --color-primary-border-soft: var(--blue-200);
  --color-danger: var(--red-600);
  --color-danger-soft: var(--red-100);
  --color-teal: var(--teal-600);
  --color-teal-soft: var(--teal-100);
  --color-amber: var(--amber-600);
  --color-disabled: var(--gray-500);
}
```

**Layer 3 — Component tokens**（只给高频基础组件，不给业务页面）：

```css
:root {
  /* Button */
  --button-primary-bg: var(--color-primary);
  --button-primary-bg-hover: var(--color-primary-hover);
  --button-primary-text: #ffffff;
  --button-primary-shadow: var(--shadow-button);
  --button-height: 36px;
  --button-height-lg: 40px;

  /* Card / Panel */
  --card-bg: var(--color-surface);
  --card-bg-muted: var(--color-surface-muted);
  --card-border: var(--color-border);
  --card-radius: var(--radius-lg);
  --card-shadow: var(--shadow-soft);
  --card-padding: var(--space-4);

  /* Input */
  --input-bg: var(--color-surface-muted);
  --input-bg-focus: var(--color-surface);
  --input-border: var(--color-border-strong);
  --input-border-focus: var(--color-primary);
  --input-radius: var(--radius-md);
  --input-height: 44px;

  /* Option chip */
  --option-bg: var(--color-surface);
  --option-bg-selected: var(--color-primary-soft);
  --option-border: var(--color-border);
  --option-border-selected: var(--color-primary);
  --option-radius: var(--radius-md);

  /* Dialog */
  --dialog-overlay-bg: rgb(15 23 42 / 42%);
  --dialog-bg: var(--color-surface);
  --dialog-radius: var(--radius-lg);
  --dialog-shadow: var(--shadow-soft);
  --dialog-width-sm: 420px;
  --dialog-width-md: 560px;

  /* Status badge */
  --badge-radius: var(--radius-full);
}
```

**Motion tokens**:

```css
:root {
  --duration-fast: 120ms;
  --duration-normal: 160ms;
  --duration-slow: 220ms;
  --ease-standard: ease;
  --ease-out: cubic-bezier(0.16, 1, 0.3, 1);
  --transition-color: color var(--duration-fast) var(--ease-standard),
    background-color var(--duration-fast) var(--ease-standard),
    border-color var(--duration-fast) var(--ease-standard);
  --transition-transform: transform var(--duration-normal) var(--ease-out);
  --transition-modal: opacity var(--duration-normal) var(--ease-out),
    transform var(--duration-normal) var(--ease-out);
  --transition-fade: opacity var(--duration-fast) var(--ease-standard);
}

@media (prefers-reduced-motion: reduce) {
  :root {
    --duration-fast: 0ms;
    --duration-normal: 0ms;
    --duration-slow: 0ms;
  }
}
```

**Breakpoint 约定注释**（CSS 变量不能用于 @media，仅作文档）：

```css
/* Breakpoints (documentation only — not usable in @media)
   sm: 640px  — mobile compact
   md: 768px  — large phone / tablet
   lg: 1024px — workspace switches to single column
   xl: 1280px — wide desktop refinements
*/
```

**验收：** `tokens.css` 文件存在，包含 raw、semantic、component、motion 四组 token，`prefers-reduced-motion` 覆盖到位。

---

### 1b. 新建 global.css

**文件**: `frontend/src/styles/global.css`

从现有 `styles.css` 中提取以下内容（不新增，不改值）：

- reset（`* { box-sizing }`, `html/body/#root { min-height }`, `body { margin }`）
- 基础排版（`body { font-family, line-height, color, background }`）
- 链接重置（`a { color, text-decoration }`）
- app shell（`.app-shell`, `.topbar`, `.content`, `.content--learning`）
- 导航（`.nav`, `.nav a`, `.nav a[aria-current='page']`）
- 通用工具类（`.eyebrow`, `.page__copy`, `.page__lead`, `.page__panel`, `.empty-state`）
- 基础按钮（`.primary-button`, `.primary-button:hover`, `.primary-button:disabled`）
- 基础状态（`.status-panel--error`）
- 基础布局（`.page`, `.page--learning`）
- 响应式基础（`@media (max-width: 640px)`, `@media (max-width: 1024px)` 中的 app shell 部分）

**不提取的内容**（留在 `styles.css` 或后续迁移到组件 CSS Module）：
- 工作台三栏布局（`.workspace`, `.workspace__*`）→ 后续迁入 `LearningWorkspace.module.css`
- 知识面板（`.knowledge-*`）→ 后续迁入 `KnowledgePanel.module.css`
- 对话面板（`.conversation-*`）→ 后续迁入 `ConversationPanel.module.css`
- 资源面板（`.resource-*`）→ 后续迁入 `ResourcePanel.module.css`
- 练习页（`.practice-*`）→ 后续迁入 `LearnPracticePage.module.css`
- 节点反馈表单（`.node-feedback-form`）→ 后续迁入 `NodeFeedbackModal.module.css`

**验收：** `global.css` 文件存在，`pnpm dev` 启动后 app shell 和导航栏视觉不变。

---

### 1c. 修改 styles.css 入口

**文件**: `frontend/src/styles.css`

替换文件内容为：

```css
@import './styles/tokens.css';
@import './styles/global.css';

/* 以下为尚未拆分的组件样式，后续阶段逐步迁移到 CSS Modules */
/* (保留现有全部组件样式代码，暂不做删除) */
```

**文件**: `frontend/src/main.tsx`

确认 `import './styles.css'` 保持不变（Vite 会递归处理 `@import`）。

**验收：** `pnpm dev` 启动后所有页面视觉与改造前完全一致；`pnpm build` 无报错。

---

## Phase 2: 补齐缺失组件样式

### 2a. 建档页和诊断页表单控件样式

**文件**: `frontend/src/styles.css`（在现有 `@import` 下方追加）

> 注：此阶段暂不拆 CSS Modules，先补齐缺失 class 消除浏览器默认样式。后续在 Phase 5 交互升级时再拆分到 `ProfilingWizard.module.css` 和 `DiagnosisPage.module.css`。

追加以下规则：

```css
/* ── Profiling form controls ── */

.profiling-fieldset {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  background: var(--color-surface);
}

.profiling-fieldset legend {
  font-weight: var(--font-weight-bold);
  font-size: var(--font-size-md);
  padding: 0 var(--space-2);
  color: var(--color-text);
}

.fieldset-hint {
  margin: 0 0 var(--space-3);
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}

.option-group {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.option-chip {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-height: var(--input-height);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--option-border);
  border-radius: var(--option-radius);
  background: var(--option-bg);
  font-size: var(--font-size-base);
  cursor: pointer;
  transition: var(--transition-color);
}

.option-chip:hover {
  border-color: var(--color-primary-soft);
  background: var(--color-surface-muted);
}

.option-chip input {
  /* 隐藏原生 checkbox/radio，用自定义选中态表达 */
  position: absolute;
  opacity: 0;
  pointer-events: none;
}

.option-chip:has(input:checked) {
  border-color: var(--option-border-selected);
  background: var(--option-bg-selected);
  color: var(--color-primary);
  font-weight: var(--font-weight-semibold);
}

.option-chip:has(input:focus-visible) {
  box-shadow: var(--focus-ring);
}

.option-chip--disabled {
  opacity: 0.5;
  cursor: not-allowed;
  background: var(--color-surface-muted);
}

.option-chip--selected {
  border-color: var(--option-border-selected);
  background: var(--option-bg-selected);
}

/* ── Inline inputs ── */

.inline-input,
.inline-textarea {
  width: 100%;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--input-border);
  border-radius: var(--input-radius);
  font: inherit;
  font-size: var(--font-size-base);
  background: var(--input-bg);
  transition: var(--transition-color);
}

.inline-input:focus,
.inline-textarea:focus {
  outline: none;
  border-color: var(--input-border-focus);
  background: var(--input-bg-focus);
  box-shadow: var(--focus-ring);
}

.inline-textarea {
  resize: vertical;
  min-height: 80px;
}

/* ── Diagnosis form ── */

.diagnosis-question {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  background: var(--color-surface);
}

.diagnosis-question legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-2);
  font-weight: var(--font-weight-semibold);
}

.question-prompt {
  font-size: var(--font-size-lg);
  line-height: var(--line-height-tight);
  color: var(--color-text);
}

.difficulty-tag {
  padding: 2px 8px;
  border-radius: var(--radius-full);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-bold);
}

.difficulty-tag--easy {
  display: none; /* 简单题不标注 */
}

.difficulty-tag--medium {
  background: var(--color-primary-soft);
  color: var(--color-primary);
}

.difficulty-tag--hard {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
```

**验收：** 建档页 fieldset 有边框和圆角；option chip 有选中高亮态；诊断题每题独立卡片；难度标签有色差；`pnpm dev` 无样式报错。

---

### 2b. 反馈弹窗样式

**文件**: `frontend/src/styles.css`（在 `@import` 下方追加）

```css
/* ── Modal / Dialog ── */

.modal-overlay {
  position: fixed;
  inset: 0;
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--dialog-overlay-bg);
  animation: modal-overlay-in var(--duration-normal) var(--ease-out);
}

.modal {
  position: relative;
  width: min(var(--dialog-width-md), calc(100vw - var(--space-8)));
  max-height: calc(100vh - var(--space-10) * 2);
  overflow-y: auto;
  padding: var(--space-6);
  border-radius: var(--dialog-radius);
  background: var(--dialog-bg);
  box-shadow: var(--dialog-shadow);
  animation: modal-in var(--duration-normal) var(--ease-out);
}

.modal__header {
  margin-bottom: var(--space-4);
}

.modal__header h3 {
  margin: 0;
}

.modal__subtitle {
  margin: var(--space-1) 0 0;
  font-size: var(--font-size-base);
  color: var(--color-text-muted);
}

.modal__close {
  position: absolute;
  top: var(--space-4);
  right: var(--space-4);
  width: 32px;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  font-size: var(--font-size-lg);
  color: var(--color-text-muted);
  cursor: pointer;
  transition: var(--transition-color);
}

.modal__close:hover {
  border-color: var(--color-border);
  background: var(--color-surface-muted);
  color: var(--color-text);
}

.modal__close:focus-visible {
  box-shadow: var(--focus-ring);
}

.modal__summary {
  padding: var(--space-3);
  margin-bottom: var(--space-5);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface-muted);
}

.modal__result-text {
  margin: var(--space-2) 0 0;
  font-size: var(--font-size-base);
  color: var(--color-text-muted);
}

.modal__form {
  display: grid;
  gap: var(--space-4);
}

.modal__form label {
  display: grid;
  gap: var(--space-2);
  font-weight: var(--font-weight-semibold);
  font-size: var(--font-size-md);
}

.modal__form select,
.modal__form input {
  width: 100%;
  min-height: var(--button-height-lg);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--input-border);
  border-radius: var(--input-radius);
  font: inherit;
  font-size: var(--font-size-base);
  font-weight: var(--font-weight-normal);
  background: var(--color-surface);
  transition: var(--transition-color);
}

.modal__form select:focus,
.modal__form input:focus {
  outline: none;
  border-color: var(--input-border-focus);
  box-shadow: var(--focus-ring);
}

.modal__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border);
}

.modal__success {
  text-align: center;
  padding: var(--space-8) var(--space-4);
}

.modal__success p {
  font-size: var(--font-size-xl);
  font-weight: var(--font-weight-bold);
  color: var(--color-teal);
}

/* ── Modal animations ── */

@keyframes modal-overlay-in {
  from { opacity: 0; }
  to { opacity: 1; }
}

@keyframes modal-in {
  from {
    opacity: 0;
    transform: scale(0.96) translateY(8px);
  }
  to {
    opacity: 1;
    transform: scale(1) translateY(0);
  }
}

@media (prefers-reduced-motion: reduce) {
  .modal-overlay,
  .modal {
    animation: none;
  }
}
```

### 2c. 给 NodeFeedbackModal 补齐无障碍属性

**文件**: `frontend/src/components/NodeFeedbackModal.tsx`

在当前 `<div className="modal" role="dialog">` 基础上补充：

```tsx
<div className="modal" role="dialog" aria-modal="true" aria-label="提交节点反馈">
```

在 modal__header 内增加显式关闭按钮：

```tsx
<header className="modal__header">
  <h3>节点反馈</h3>
  <p className="modal__subtitle">提交反馈后将结束当前学习节点。</p>
  <button
    className="modal__close"
    type="button"
    aria-label="关闭"
    onClick={onClose}
    disabled={isSubmitting}
  >
    ✕
  </button>
</header>
```

**验收：** 弹窗打开时有遮罩和动画；ESC 关闭、遮罩点击关闭、✕ 按钮关闭行为一致；`aria-modal="true"` 存在。

---

## Phase 3: 代码优化 — 抽 Hook + 请求去重

### 3a. useProfilingForm hook

**文件**: `frontend/src/hooks/useProfilingForm.ts`

从 `ProfilingPage.tsx` 提取表单状态和提交逻辑：

```typescript
// 返回类型
interface UseProfilingFormReturn {
  weakModules: string[];
  comfortableModules: string[];
  stuckPointTypes: string[];
  preferredResourceTypes: string[];
  pace: string;
  explanationStyle: string;
  dailyMinutes: number | null;
  notes: string;
  isSubmitting: boolean;
  errorText: string | null;
  toggleModule: (setter: React.Dispatch<React.SetStateAction<string[]>>, value: string) => void;
  setWeakModules: React.Dispatch<React.SetStateAction<string[]>>;
  setComfortableModules: React.Dispatch<React.SetStateAction<string[]>>;
  setStuckPointTypes: React.Dispatch<React.SetStateAction<string[]>>;
  setPreferredResourceTypes: React.Dispatch<React.SetStateAction<string[]>>;
  setPace: React.Dispatch<React.SetStateAction<string>>;
  setExplanationStyle: React.Dispatch<React.SetStateAction<string>>;
  setDailyMinutes: React.Dispatch<React.SetStateAction<number | null>>;
  setNotes: React.Dispatch<React.SetStateAction<string>>;
  handleSubmit: (sessionId: string, onSuccess: (session: LearningSessionView) => void) => Promise<void>;
}
```

实现要点：
- 内部维护所有表单字段 state
- `toggleModule` 使用函数式更新（`setter((current) => ...)`）
- `handleSubmit` 调用 `submitProfiling` API，成功后回调 `onSuccess`
- 提交中禁用重复提交
- 从 `ProfilingPage.tsx` 迁移所有表单常量（`MAIN_PATH_MODULE_OPTIONS` 等）

---

### 3b. useDiagnosis hook

**文件**: `frontend/src/hooks/useDiagnosis.ts`

从 `DiagnosisPage.tsx` 提取题目加载和提交逻辑：

```typescript
interface UseDiagnosisReturn {
  pageState: { status: 'loading' } | { status: 'ready'; questions: DiagnosisQuestionItem[] } | { status: 'error'; errorText: string };
  answers: Record<string, string>;
  isSubmitting: boolean;
  errorText: string | null;
  setAnswer: (questionId: string, value: string) => void;
  handleSubmit: (sessionId: string, onSuccess: (session: LearningSessionView) => void) => Promise<void>;
}
```

实现要点：
- `useEffect` 加载题目（`fetchDiagnosisQuestions`），支持 AbortController 取消
- `setAnswer` 合并到 `answers` state
- `handleSubmit` 调用 `submitDiagnosis` API，成功后回调 `onSuccess`
- loading/error/success 三态

---

### 3c. useCodeLabSubmission hook

**文件**: `frontend/src/hooks/useCodeLabSubmission.ts`

从 `LearnPracticePage.tsx` 提取 codeLab 状态机：

```typescript
interface UseCodeLabSubmissionReturn {
  rawCode: string;
  isSubmitting: boolean;
  task: TaskView | null;
  result: CodeLabSubmissionResult | null;
  errorText: string | null;
  setRawCode: (code: string) => void;
  handleSubmit: (sessionId: string, resourceItemId: string) => Promise<void>;
}
```

实现要点：
- 内部 12 次轮询（每次 300ms），直到 `isTerminalTask` 返回 true
- 轮询结束后自动调用 `fetchCodeLabSubmission` 获取判题结果
- `handleSubmit` 调用 `submitCodeLabSubmission` API，然后启动轮询
- 提交中禁用重复提交

---

### 3d. useWorkspace hook（含请求去重）

**文件**: `frontend/src/hooks/useWorkspace.ts`

```typescript
interface UseWorkspaceReturn {
  workspace: WorkspaceResponse | null;
  isLoading: boolean;
  loadError: string | null;
  refresh: () => Promise<void>;
}
```

实现要点：
- 按 `sessionId` 作为缓存 key，使用模块级 `Map<string, WorkspaceResponse>` 做简单缓存
- `refresh()` 强制重新拉取并更新缓存
- `LearningWorkspace` 和 `LearnPracticePage` 同级调用 `useWorkspace(sessionId)` 时，第二次调用复用缓存不重复请求
- 首次加载时 `isLoading=true`，后续 `refresh` 不设 loading 态（避免闪烁）

---

### 3e. 迁移页面组件

| # | 文件 | 变更 |
|---|------|------|
| 3e.1 | `frontend/src/pages/ProfilingPage.tsx` | **重构** — 改为使用 `useProfilingForm` hook。页面只渲染 UI，hook 管理状态和提交。保留所有 JSX 结构和 class 名不变 |
| 3e.2 | `frontend/src/pages/DiagnosisPage.tsx` | **重构** — 改为使用 `useDiagnosis` hook。页面只渲染 UI |
| 3e.3 | `frontend/src/pages/LearnPracticePage.tsx` | **重构** — 改为使用 `useCodeLabSubmission` + `useWorkspace` hook。代码编辑器、判题按钮、轮询进度、判题结果每一块由 hook 返回值驱动 |
| 3e.4 | `frontend/src/components/LearningWorkspace.tsx` | **重构** — 改为使用 `useWorkspace` hook，去掉内联 `loadWorkspace` 函数和相关 state |

**验收：** `pnpm typecheck && pnpm test && pnpm build` 全绿；ProfilingPage 行数降至 ~150 行以下，LearnPracticePage 行数降至 ~120 行以下。

---

## Phase 4: 通用 Dialog Primitive

### 4a. 新建 Dialog 组件

**文件**: `frontend/src/components/Dialog.tsx`

```typescript
interface DialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  width?: 'sm' | 'md';
}
```

最小能力清单：

| 能力 | 实现方式 |
|------|---------|
| overlay | 固定定位 `inset: 0`，点击时调用 `onClose` |
| dialog shell | 居中白底卡片，宽度由 `width` prop 控制（sm=420px, md=560px） |
| 标题 | `title` prop 渲染 `<h3>` |
| 描述 | `description` prop 渲染 `.modal__subtitle` |
| 内容区 | `children` |
| 底部操作区 | `footer` prop |
| ESC 关闭 | `useEffect` 监听 `keydown`，`Escape` 时调用 `onClose` |
| 遮罩点击关闭 | overlay `onClick` 判断 `e.target === e.currentTarget`，默认开启 |
| 显式关闭按钮 | header 右侧 ✕ 按钮 |
| `role="dialog"` | 根元素 |
| `aria-modal="true"` | 根元素 |
| `aria-label` | 使用 `title` prop |
| focus trap | 打开时焦点移到弹窗内第一个可聚焦元素；关闭后焦点回到触发元素（通过 `useRef` 记录） |
| 入场动画 | CSS `@keyframes modal-in`（已在 Phase 2b 中定义） |
| 退场动画 | 通过 `open=false` 触发退场动画（延迟 200ms 再卸载 DOM），或使用 CSS `animation` + `onAnimationEnd` |
| `prefers-reduced-motion` | CSS 中已设置 `animation: none`（Phase 2b） |

**不做的能力**（v0.1 暂不需要）：
- 多步骤 wizard 框架
- 嵌套弹窗
- 拖拽
- body scroll lock（用 `overflow: hidden` 在 `open` 时设置即可）

**文件**: `frontend/src/components/Dialog.module.css`

从 `styles.css` 中迁移 `.modal-overlay`、`.modal`、`.modal__header`、`.modal__subtitle`、`.modal__close`、`.modal__actions`、`@keyframes modal-*` 等规则到本文件，改用 CSS Modules 的局部 class 名。

---

### 4b. 迁移 NodeFeedbackModal 到 Dialog primitive

**文件**: `frontend/src/components/NodeFeedbackModal.tsx`

```tsx
// 改造后结构
export function NodeFeedbackModal({ feedbackState, learningSession, onCompleted, onClose }: Props) {
  // ... 所有 state 和 handleSubmit 逻辑保持不变 ...

  if (showSuccess) {
    return (
      <Dialog open={true} onClose={onClose} title="节点反馈">
        <div className="modal__success">  {/* ⚠ 迁移到 NodeFeedbackModal.module.css */}
          <p>已提交</p>
        </div>
      </Dialog>
    );
  }

  return (
    <Dialog
      open={true}
      onClose={onClose}
      title="节点反馈"
      description="提交反馈后将结束当前学习节点。"
      footer={
        <div className="modal__actions">
          <button className="secondary-button" disabled={isSubmitting} onClick={onClose}>取消</button>
          <button className="primary-button" disabled={isSubmitting || !selfAssessedMastery} onClick={handleSubmit}>
            {isSubmitting ? '提交中...' : '提交反馈'}
          </button>
        </div>
      }
    >
      <section className="modal__summary">
        <dl className="definition-list">
          <div><dt>学习节点</dt><dd>{summary.nodeTitle}</dd></div>
          <div><dt>代码实操</dt><dd>{summary.codeLabTitle}</dd></div>
        </dl>
        <p className="modal__result-text">{summary.resultText}</p>
      </section>
      <form className="modal__form" onSubmit={handleSubmit}>
        {/* 自评掌握度、帮助请求、花费时间 — 保持不变 */}
      </form>
    </Dialog>
  );
}
```

**文件**: `frontend/src/components/NodeFeedbackModal.module.css`

迁移 `.modal__summary`、`.modal__result-text`、`.modal__form`、`.modal__success` 等（仅弹窗内部样式，不含 overlay/dialog shell）。

**验收：** 现有节点反馈流程完全不受影响；ESC/遮罩/✕ 三种关闭方式一致；Tab 键焦点不逃出弹窗；关闭后焦点回到"提交节点反馈"按钮。

---

## Phase 5: 交互升级 — 建档向导 + 诊断流程化

### 5a. 建档向导

**文件**: `frontend/src/components/ProfilingWizard.tsx`

四步分步建档：

```
步骤 1: 知识模块     → 薄弱模块 + 舒适模块（checkbox chip）
步骤 2: 学习卡点     → 卡点类型 + 资源偏好（checkbox chip）
步骤 3: 学习偏好     → 学习节奏（radio） + 讲解风格（radio） + 每日时长（number input）
步骤 4: 补充确认     → 备注（textarea） + 提交前摘要 + 提交按钮
```

组件结构：

```tsx
function ProfilingWizard({ learningSession, onSessionUpdated }: Props) {
  const form = useProfilingForm();
  const [step, setStep] = useState(1);

  // 顶部步骤进度条
  // 主体：当前步骤内容
  // 底部固定操作栏：上一步 / 下一步 / 提交
}
```

关键交互规则：
- 步骤 1 必填薄弱模块至少 1 个，未选时"下一步" disabled
- 步骤 4 展示所有已选选项的摘要（只读），确认后提交
- 提交使用 `form.handleSubmit(sessionId, onSessionUpdated)`
- 提交中所有导航按钮 disabled
- 移动端：步骤内容占据全宽，底部操作栏 `position: sticky` 或固定

**文件**: `frontend/src/components/ProfilingWizard.module.css`

```css
.profiling-stepper { /* 步骤进度条 */ }
.profiling-step { /* 当前步骤内容 */ }
.profiling-footer { /* 底部操作栏 */ }
/* 移动端全屏适配 */
```

**文件**: `frontend/src/app/App.tsx`

当 `nextAction === 'submit_profiling'` 时，渲染 `<ProfilingWizard>` 替代 `<ProfilingPage>`。ProfilingPage.tsx 保留不删，以备回退。

---

### 5b. 诊断答题流程化

**文件**: `frontend/src/pages/DiagnosisPage.tsx`

改造为逐题卡片模式：

```tsx
function DiagnosisPage({ learningSession, onSessionUpdated }: Props) {
  const diagnosis = useDiagnosis();
  const [currentIndex, setCurrentIndex] = useState(0);

  // loading / error 态保持不变
  // ready 态：渲染当前题目卡片 + 题号导航 + 上一题/下一题按钮
}
```

关键交互规则：
- 顶部显示 `第 1 / 5 题` + 进度条（`(currentIndex + 1) / total * 100%`）
- 每次只突出一道题 + 4 个选项 chip
- 左侧或底部显示题号导航条：已答 → 蓝色圆点、当前 → 蓝色实心、未答 → 灰色圆点
- 点击题号可跳转（已答和当前题可直达，未来题不限制跳转）
- 最后一题后显示"提交诊断"按钮
- 提交前若 `Object.keys(answers).length < total`，按钮 disabled + 提示"请完成全部题目后提交"
- 提交使用 `diagnosis.handleSubmit(sessionId, onSessionUpdated)`

**文件**: `frontend/src/pages/DiagnosisPage.module.css`

迁移 `styles.css` 中诊断相关规则到本文件，新增：
- `.diagnosis-progress` — 进度条
- `.diagnosis-tracker` — 题号导航条
- `.diagnosis-nav` — 上一题/下一题按钮

**验收：** 桌面端首屏只出现一道题；题号导航可点击跳转；未全部作答时提交按钮 disabled；移动端每题不拥挤。

---

## Phase 6: 文案整理 — 去工程化表达

### 6a. 状态标签映射

**文件**: `frontend/src/lib/labels.ts`

在现有 `profilingProviderLabels` 等基础上新增：

```typescript
export const sessionStateLabels: Record<string, string> = {
  IDLE: '待建档',
  PROFILING: '建档中',
  DIAGNOSING: '诊断中',
  PATH_PLANNING: '路径规划中',
  RESOURCE_GENERATING: '资源生成中',
  AWAITING_FEEDBACK: '待完成反馈',
  UPDATING_PROFILE: '画像更新中',
};

export const llmFallbackLabels: Record<string, string> = {
  llm_fallback_rule_based: '使用规则画像',
  static_fallback: '已切换到内置资源',
};
```

---

### 6b. 学习页状态文案替换

**文件**: `frontend/src/pages/LearnPage.tsx`

- 状态显示：`learningSession.state` → `sessionStateLabels[learningSession.state] ?? learningSession.state`
- 会话 UUID：从首屏 `<dl>` 中移除，改为可折叠 `<details>` 区
- 画像来源：`LLM 生成失败，已回退静态资源` → `已切换到内置资源`，原始错误信息放入 `<details>` 折叠

```tsx
{/* 技术信息折叠区 */}
<details className="tech-info">
  <summary>技术信息</summary>
  <dl>
    <dt>会话 ID</dt>
    <dd>{learningSession.sessionId}</dd>
    <dt>状态码</dt>
    <dd>{learningSession.state}</dd>
  </dl>
</details>
```

---

### 6c. 路径页改造

**文件**: `frontend/src/pages/PathPage.tsx`

从调试字段展示改为学习进度视图：

```tsx
// 推荐结构
<section className="page">
  <div className="page__lead">
    <p className="eyebrow">学习路径</p>
    <h2>学习进度</h2>
  </div>

  {/* 时间线 */}
  <div className="page__panel path-timeline">
    <ol className="timeline-steps">
      <li className="timeline-step timeline-step--done">已建档</li>
      <li className="timeline-step timeline-step--done">已诊断</li>
      <li className="timeline-step timeline-step--current">学习中</li>
      <li className="timeline-step">待反馈</li>
      <li className="timeline-step">已完成</li>
    </ol>
  </div>

  {/* 当前节点摘要 */}
  {learningPack && (
    <div className="page__panel">
      <h3>当前学习包</h3>
      {/* 资源列表 + 状态 */}
    </div>
  )}

  {/* 空状态：说明为什么暂无 + 下一步操作 */}
  {!learningSession && (
    <EmptyState
      label="尚未创建学习会话"
      title="尚无学习进度"
      description="请先在起始页创建学习会话，建档完成后这里将展示学习路径和进度。"
    />
  )}

  {/* 技术信息折叠区 */}
</section>
```

关键改进：
- 学习阶段时间线根据 `state` 和 `currentLearningPack` 等字段派生
- 空状态说明为什么暂无，以及下一步做什么
- 原始 UUID 移入折叠区

---

### 6d. 资源面板文案替换

**文件**: `frontend/src/components/ResourcePanel.tsx`

- `generationSource === 'static' && fallbackReason` 时：
  - 主文案：`已切换到内置资源`
  - 折叠区：原始错误信息

```tsx
{data.fallbackReason && (
  <details className="resource-panel__fallback-details">
    <summary>已切换到内置资源</summary>
    <p>{formatFallbackReason(data.fallbackReason)}</p>
  </details>
)}
```

**验收：** 学习页首屏不再以 `AWAITING_FEEDBACK` 展示状态；路径页有时间线和节点摘要；资源面板 LLM 失败信息折叠。

---

## 测试策略

### 自动化测试

每个 Phase 完成后运行：

```bash
cd agent-learning-frontend
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

新增测试（在对应 Phase 中）：

| Phase | 测试内容 |
|-------|---------|
| Phase 3 | `useProfilingForm`、`useDiagnosis`、`useCodeLabSubmission` 各 2-3 个单元测试（初始状态、提交成功路径） |
| Phase 4 | `Dialog` 组件渲染测试（open/close、ESC 触发、遮罩点击关闭） |
| Phase 5 | `ProfilingWizard` 步骤切换测试、DiagnosisPage 逐题导航测试 |

### 手工回归验证

全流程手工验证清单（Phase 6 完成后执行）：

```
1. 起始页 → 创建演示学习会话
2. 建档向导 → 完成 4 步建档
3. 诊断页 → 逐题完成全部诊断
4. 学习页 → 检查三栏工作台、对话区、资源面板
5. 练习页 → 提交 code_lab → 等待判题 → 打开节点反馈弹窗
6. 提交反馈 → 进入路径页 → 检查时间线和学习包摘要
7. Chrome DevTools 模拟 390px → 重复步骤 2-6
8. 检查所有弹窗的 ESC / 遮罩点击 / ✕ 关闭行为
9. 检查 system 级别 `prefers-reduced-motion` 下弹窗无动画
```

---

## 验收标准

### 视觉

- 所有页面保持白底、蓝色主色、低装饰工具风
- 不出现浏览器默认 fieldset/legend/checkbox/radio 视觉
- 表单、卡片、弹窗使用一致的圆角、边框、间距和阴影
- 不出现长选项文字挤压或不可读

### 响应式

- 390px 移动端无横向溢出
- 选项 chip / 按钮点击区域不低于 44px
- 建档和诊断不依赖超长滚动完成核心任务

### 可访问性

- 所有交互控件有可见 focus 状态
- Dialog 使用 `aria-modal="true"` 和 `role="dialog"`
- Dialog 打开后焦点进入弹窗，关闭后回到触发按钮
- ESC 行为一致

### 性能

- 动画使用 CSS transition/animation，不引入动画库
- 非首屏组件（Dialog）按需加载
- 不为弹窗重复注册全局事件

---

## 暂不做的事

- 不引入 Tailwind CSS 或原子化框架
- 不引入 Ant Design / MUI 整套 UI 库
- 不做暗色模式、高对比度模式（设计 Token 体系不包含相应变量）
- 不做 OpenAPI 类型自动生成（NextAction 等类型留待后续工程化阶段）
- 不做全局状态管理重构（useContext / useReducer）
- 不新增独立页面或修改 API 契约
- 不为"弹窗体系完整"提前新增诊断结果摘要弹窗、确认对话框等——按真实业务需求逐个接入
- 不把 ProfilingPage 删除——保留以便回退

---

## Implementation Sequence

```
Phase 1  (Token + CSS 拆分)
  ├── 1a. tokens.css
  ├── 1b. global.css
  └── 1c. styles.css 入口调整
        │
Phase 2  (补齐样式，依赖 Phase 1)
  ├── 2a. 表单控件样式（profiling + diagnosis）
  ├── 2b. 弹窗样式（modal overlay/dialog/animation）
  └── 2c. NodeFeedbackModal 无障碍属性
        │
Phase 3  (抽 Hook，依赖 Phase 2 的样式已稳定)
  ├── 3a. useProfilingForm
  ├── 3b. useDiagnosis
  ├── 3c. useCodeLabSubmission
  ├── 3d. useWorkspace（含请求去重）
  └── 3e. 迁移 4 个页面/组件
        │
Phase 4  (Dialog primitive，依赖 Phase 3 的 hook 已就位)
  ├── 4a. Dialog.tsx + Dialog.module.css
  └── 4b. NodeFeedbackModal 迁移到 Dialog
        │
Phase 5  (交互升级，依赖 Phase 4 的 Dialog primitive)
  ├── 5a. ProfilingWizard + ProfilingWizard.module.css + App.tsx 路由
  └── 5b. DiagnosisPage 逐题流程 + DiagnosisPage.module.css
        │
Phase 6  (文案整理，可与 Phase 5 并行)
  ├── 6a. labels.ts 状态映射
  ├── 6b. LearnPage.tsx 文案替换 + 技术信息折叠
  ├── 6c. PathPage.tsx 进度视图改造
  └── 6d. ResourcePanel.tsx 文案替换
```

每个 Phase 完成后可独立 merge，不阻塞后续 Phase。
