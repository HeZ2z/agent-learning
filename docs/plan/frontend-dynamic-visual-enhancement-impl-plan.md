# Implementation Plan: 前端动态视觉增强

> **状态**: 待实施 / 已延期（2026-06-22 评估）。当前优先级应为 Day 9 端到端验收与 Day 10 演示封版，本计划属于能力扩张，暂不推进。

## Overview

在已完成的设计 Token 体系、CSS Modules 拆分、Hook 重构、Dialog Primitive 和交互升级基础上，为前端 6 个页面添加 11 种纯 CSS 驱动的微交互动效。采用 CSS-first 策略——除打字机效果外全部用 CSS transition/animation/keyframes 实现，零动效库依赖。仅 `<TypewriterText>` 需要 JS 计时器抽成独立组件。

本计划覆盖 Token 扩展、全局样式增强、组件级动效接入、TypewriterText 组件和全页面接入五个阶段。每个阶段独立可验收。

**设计决策见** [动态视觉增强设计规范 v0.1](../design/frontend-dynamic-visual-enhancement-v0.1.md)。领域术语见 [CONTEXT.md](../../CONTEXT.md) 中 **动态视觉增强**、**发光按钮**、**弹性 Chip**、**脉冲指示**、**弹入徽章**、**骨架屏**、**逐项入场**、**打字机效果**、**状态流转线**、**毛玻璃卡片** 等条目。

**依赖顺序**：Phase 1 (Token 扩展) → Phase 2 (全局按钮/Chip 升级) → Phase 3 (骨架屏/进度条/徽章) → Phase 4 (TypewriterText 组件) → Phase 5 (状态流转/毛玻璃/逐项入场/脉冲) → Phase 6 (水波纹，最低优先级)。

---

## Current Facts

- `tokens.css` 已包含三层 Token 体系（raw / semantic / component）和 `--duration-*`、`--ease-*`、`--transition-*` 基础 motion token。
- `global.css` 已包含 `.primary-button`、`.secondary-button` 基础样式。
- `styles.css` 中已有 `.option-chip`、`.option-chip--selected`、`.diagnosis-progress`、`.diagnosis-tracker` 等组件样式。
- `<TypewriterText>` 尚未存在——打字机效果是新功能。
- 骨架屏（Skeleton）尚未实现——当前加载态使用纯文字"加载中..."。
- `prefers-reduced-motion` 降级规则尚未全局化——当前仅在 Dialog 组件中有局部降级。
- 水波纹（Ripple）标记为最低优先级，本计划中列为 Phase 6 可选。

---

## Phase 1: Token 扩展 + 全局 reduced-motion 降级

### 1a. 补充 motion token 和组件 token

**文件**: `frontend/src/styles/tokens.css`

在现有 `--transition-fade` 之后、向后兼容别名之前追加：

```css
/* 弹性缓动 */
--ease-spring: cubic-bezier(0.34, 1.56, 0.64, 1);

/* 逐项入场延迟阶梯 */
--stagger-delay: 60ms;

/* 打字机 */
--typewriter-cursor-color: var(--color-primary);
--typewriter-cursor-width: 2px;

/* 骨架屏 */
--skeleton-base: var(--color-border);
--skeleton-shine: var(--color-surface-strong);

/* 发光按钮 */
--button-glow-bg: radial-gradient(
  circle at center, rgb(255 255 255 / 18%) 0%, transparent 70%
);

/* 毛玻璃 */
--glass-bg: rgb(255 255 255 / 55%);
--glass-blur: 16px;
--glass-border: rgb(255 255 255 / 70%);
```

### 1b. 全局 prefers-reduced-motion 降级规则

**文件**: `frontend/src/styles/global.css`

在文件末尾追加：

```css
@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
    scroll-behavior: auto !important;
  }

  .typewriter-text.typing {
    border-right: none;
    animation: none;
  }

  .typewriter-panel__output {
    min-height: auto;
  }
}
```

**验收**: `tokens.css` 包含 8 个新 token；`global.css` 末尾有 `prefers-reduced-motion` 规则。

---

## Phase 2: 全局按钮 + Chip 升级

### 2a. 发光按钮 — 替换 .primary-button 为增强版

**文件**: `frontend/src/styles/global.css`

将现有 `.primary-button` 规则替换为发光版：

```css
.primary-button {
  justify-self: start;
  min-height: var(--button-height-lg);
  padding: 9px 14px;
  border: 1px solid var(--button-primary-bg);
  border-radius: var(--radius-md);
  color: var(--button-primary-text);
  background: var(--button-primary-bg);
  font: inherit;
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
  position: relative;
  overflow: hidden;
  transition: background var(--duration-fast) ease,
              transform var(--duration-fast) var(--ease-out),
              box-shadow var(--duration-normal) var(--ease-out);
  box-shadow: 0 4px 14px rgb(36 87 214 / 25%);
}

.primary-button::after {
  content: '';
  position: absolute;
  inset: 0;
  background: var(--button-glow-bg);
  opacity: 0;
  transition: opacity var(--duration-fast) ease;
  pointer-events: none;
}

.primary-button:hover:not(:disabled) {
  border-color: var(--button-primary-bg-hover);
  background: var(--button-primary-bg-hover);
  transform: translateY(-1px);
  box-shadow: 0 8px 24px rgb(36 87 214 / 35%);
}

.primary-button:hover:not(:disabled)::after {
  opacity: 1;
}

.primary-button:active:not(:disabled) {
  transform: translateY(0) scale(0.98);
}

.primary-button:disabled {
  border-color: var(--color-disabled);
  background: var(--color-disabled);
  box-shadow: none;
  cursor: not-allowed;
}

.primary-button:disabled::after {
  display: none;
}
```

### 2b. 弹性 Chip — 升级 .option-chip transition

**文件**: `frontend/src/styles.css`

将 `.option-chip` 的 `transition` 属性中的 `ease` 替换为 `var(--ease-spring)`，并添加 `transform` 过渡：

```css
.option-chip {
  /* ... 保留现有属性 ... */
  transition: border-color var(--duration-normal) var(--ease-spring),
              background var(--duration-normal) var(--ease-spring),
              transform var(--duration-normal) var(--ease-spring),
              color var(--duration-normal) var(--ease-spring);
  user-select: none;
}

.option-chip:hover {
  border-color: var(--color-primary-border-soft);
  background: var(--color-surface-muted);
  transform: scale(1.05);
}

.option-chip:has(input:checked) {
  border-color: var(--option-border-selected);
  background: var(--option-bg-selected);
  color: var(--color-primary);
  font-weight: var(--font-weight-semibold);
  transform: scale(1.02);
}
```

**验收**: `pnpm dev` 启动后主按钮 hover 有光泽上浮效果；建档/诊断页 Chip 有弹性缩放。

---

## Phase 3: 骨架屏 + 进度条 scaleX + 弹入徽章

### 3a. 骨架屏 CSS

**文件**: `frontend/src/styles.css`（在末尾追加）

```css
/* ── Skeleton loading ── */

.skeleton {
  background: linear-gradient(
    90deg,
    var(--skeleton-base) 0%,
    var(--skeleton-shine) 50%,
    var(--skeleton-base) 100%
  );
  background-size: 200% 100%;
  animation: shimmer 1.5s ease-in-out infinite;
  border-radius: var(--radius-sm);
}

.skeleton-line {
  height: 13px;
  margin-bottom: 10px;
}

.skeleton-line:last-child {
  width: 60%;
}

.skeleton-card {
  height: 80px;
  border-radius: var(--radius-md);
}

@keyframes shimmer {
  0% { background-position: -200% 0; }
  100% { background-position: 200% 0; }
}
```

### 3b. 骨架屏轻量组件（可选 — 也可直接使用 CSS class）

**文件**: `frontend/src/components/Skeleton.tsx`

```tsx
export function SkeletonLine() {
  return <div className="skeleton skeleton-line" />;
}

export function SkeletonCard() {
  return <div className="skeleton skeleton-card" />;
}
```

### 3c. 进度条改为 scaleX

**文件**: `frontend/src/styles.css`

修改 `.diagnosis-progress__bar`：

```css
.diagnosis-progress__bar {
  height: 100%;
  border-radius: 2px;
  transform-origin: left center;
  background: linear-gradient(90deg, var(--color-primary), #4f8fff);
  transform: scaleX(0);
  transition: transform 0.6s var(--ease-out);
  will-change: transform;
}
```

**文件**: `frontend/src/pages/DiagnosisPage.tsx`

将 `style={{ width: ... }}` 改为 `style={{ transform: 'scaleX(' + ratio + ')' }}`。

### 3d. 弹入徽章 CSS

**文件**: `frontend/src/styles.css`（末尾追加）

```css
/* ── Pop-in badge ── */

.badge-pop {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--color-teal-soft);
  color: var(--color-teal);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-bold);
  animation: popIn var(--duration-slow) var(--ease-spring);
}

@keyframes popIn {
  0% { transform: scale(0); opacity: 0; }
  60% { transform: scale(1.15); }
  100% { transform: scale(1); opacity: 1; }
}
```

**验收**: 骨架屏 shimmer 动画可见；诊断页进度条使用 scaleX 过渡；弹入徽章动画存在。

---

## Phase 4: TypewriterText 组件

### 4a. Hook: useTypewriter

**文件**: `frontend/src/hooks/useTypewriter.ts`

```typescript
interface UseTypewriterReturn {
  visibleText: string;
  isTyping: boolean;
  start: (text: string) => void;
  cancel: () => void;
}

export function useTypewriter(speed: number = 45): UseTypewriterReturn {
  // 使用 useState + useRef + setInterval
  // 支持 prefers-reduced-motion 检测：直接显示全文
  // isTyping 状态用于控制光标闪烁
  // cancel 清除计时器
}
```

### 4b. 组件: TypewriterText

**文件**: `frontend/src/components/TypewriterText.tsx`

```tsx
interface TypewriterTextProps {
  text: string;
  speed?: number;
  isTyping: boolean;
  onComplete?: () => void;
}

export function TypewriterText({ text, speed = 45, isTyping, onComplete }: TypewriterTextProps) {
  // 使用 useTypewriter hook
  // 渲染 .typewriter-text 并依据 isTyping 添加 .typing / .done class
}
```

### 4c. 打字机面板 CSS

**文件**: `frontend/src/components/TypewriterText.module.css`

```css
.panel { display: grid; gap: 12px; }
.output {
  min-height: 140px;
  max-height: 160px;
  overflow-y: auto;
  padding: 14px 16px;
  background: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  font-size: 0.88rem;
  line-height: 1.6;
}
.text { margin: 0; white-space: pre-wrap; }
.text.typing {
  border-right: var(--typewriter-cursor-width) solid var(--typewriter-cursor-color);
  animation: cursorBlink 0.8s step-end infinite;
}
.text.done { border-right: none; }
@keyframes cursorBlink { 50% { border-color: transparent; } }
```

### 4d. 测试

**文件**: `frontend/src/hooks/useTypewriter.test.ts`（或组件测试）

- 正常逐字输出
- `prefers-reduced-motion` 降级（直接显示全文）
- `onComplete` 回调触发
- `cancel` 清除计时器

**验收**: `pnpm test` 新增 3-4 个测试通过；TypewriterText 组件可独立渲染打字机效果。

---

## Phase 5: 页面级效果接入

### 5a. 状态流转线 — 学习工作台

**文件**: `frontend/src/components/NextActionBanner.tsx`（或 `LearningWorkspace.tsx`）

在 NextActionBanner 下方添加状态流转条：

```tsx
<div className="status-flow">
  <span className={`status-step ${state >= PROFILING ? 'done' : ''}`}>建档</span>
  <span className="status-arrow">→</span>
  <span className={`status-step ${state >= AWAITING_FEEDBACK ? 'done' : state === DIAGNOSING ? 'active' : ''}`}>诊断</span>
  <span className="status-arrow">→</span>
  {/* ... 学习中 / 待反馈 / 已完成 ... */}
</div>
```

**CSS**: `frontend/src/styles.css` 末尾追加：

```css
.status-flow {
  display: flex; align-items: center; gap: 4px; flex-wrap: wrap;
  font-size: 0.82rem; padding: 10px 16px;
  background: var(--color-surface); border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
}
.status-step { display: flex; align-items: center; gap: 4px; color: var(--color-text-muted); transition: color var(--duration-slow) var(--ease-out), font-weight var(--duration-slow) ease; }
.status-step.active { color: var(--color-primary); font-weight: 700; }
.status-step.done { color: var(--color-teal); }
.status-dot { width: 8px; height: 8px; border-radius: 50%; background: currentColor; }
.status-arrow { color: var(--color-border-strong); margin: 0 2px; font-size: 0.75rem; }
```

### 5b. 逐项入场 — 资源列表 + 路径时间线

**文件**: `frontend/src/styles.css` 末尾追加（已在上文定义 stagger CSS）

**React 接入**：给资源列表容器一个稳定的 `key`（如 `learningPackId`），确保每次进入新节点时子元素重新挂载触发动画：

```tsx
<div key={learningPackId} className="resource-panel__list">
  {resources.map((r) => (
    <div key={r.resourceItemId} className="stagger-item resource-card--compact">
      {/* ... */}
    </div>
  ))}
</div>
```

### 5c. 脉冲指示 — 判题进行中

**文件**: `frontend/src/pages/LearnPracticePage.tsx`

在 `codeLab.task` 状态为 `queued` 或 `running` 时：

```tsx
{codeLab.task && !codeLab.result && (
  <div className="task-status">
    <p><span className="pulse-dot" />判题进行中</p>
  </div>
)}
```

**CSS**: `frontend/src/styles.css` 末尾追加：

```css
.pulse-dot {
  display: inline-block; width: 10px; height: 10px; border-radius: 50%;
  background: var(--color-teal); margin-right: 6px; vertical-align: middle;
  animation: pulse 2s ease-in-out infinite;
}
@keyframes pulse {
  0%, 100% { box-shadow: 0 0 0 0 rgb(15 118 110 / 40%); }
  50% { box-shadow: 0 0 0 10px rgb(15 118 110 / 0%); }
}
```

### 5d. 毛玻璃卡片 — 路径页

**文件**: `frontend/src/pages/PathPage.tsx`

将学习包摘要区域包裹在 `.glass-stage` 中，摘要卡片使用 `.glass-card`：

```tsx
<div className="glass-stage">
  <div className="glass-card">
    <h3>学习包摘要</h3>
    {/* ... */}
  </div>
</div>
```

**CSS**: `frontend/src/styles.css` 末尾追加：

```css
.glass-stage {
  background: linear-gradient(135deg, #e0ecff, #ede0ff, #e0f0ff, #e0ecff);
  padding: 32px 24px;
  border-radius: var(--radius-xl);
}
.glass-card {
  background: var(--glass-bg);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-xl);
  padding: 24px;
  box-shadow: var(--shadow-soft);
}
```

### 5e. 弹入徽章接入路径页

在路径页画像版本变化时：

```tsx
{profileVersion > 1 && (
  <span className="badge-pop" key={`v${profileVersion}`}>
    v{profileVersion}
  </span>
)}
```

**验收**: `pnpm dev` 启动后：学习工作台有状态流转线；资源列表逐项入场；判题中有脉冲指示；路径页有毛玻璃卡片和弹入徽章。

---

## Phase 6: 水波纹（最低优先级 — 可延后）

### 6a. 水波纹 CSS + JS hook

**文件**: `frontend/src/hooks/useRipple.ts`

```typescript
export function useRipple() {
  // 返回 onClick handler，在点击位置创建 <span> 元素
  // CSS @keyframes ripple 扩散后 animationend 移除 DOM
}
```

**文件**: `frontend/src/styles.css` 末尾追加：

```css
.btn-ripple { position: relative; overflow: hidden; }
.ripple-effect {
  position: absolute; border-radius: 50%;
  background: rgb(36 87 214 / 12%);
  transform: scale(0); animation: ripple 0.6s ease-out forwards;
  pointer-events: none;
}
@keyframes ripple { to { transform: scale(4); opacity: 0; } }
```

**验收**: 点击卡片区域有波纹扩散效果；`prefers-reduced-motion` 下无波纹。

---

## 测试策略

### 自动化测试

```bash
cd agent-learning-frontend
pnpm typecheck
pnpm test
pnpm build
```

| Phase | 新增测试 |
|-------|---------|
| Phase 4 | `useTypewriter` 3-4 个单元测试（正常输出、reduced-motion 降级、onComplete 回调、cancel） |
| Phase 6 | `useRipple` 1-2 个单元测试（坐标计算、DOM 清理） |

### 手工验证

每个 Phase 完成后至少跑一遍：

```
1. 起始页 → 按钮 hover 发光 → 创建会话
2. 建档向导 → 步骤 Chip 弹性选中 → 进度条 scaleX → 提交
3. 诊断页 → Chip 弹性选项 → 进度条 scaleX → 逐题 → 提交
4. 学习工作台 → 状态流转线可见 → 资源逐项入场 → 对话区打字机
5. 练习页 → 提交 code_lab → 脉冲指示 → 判题结果
6. 路径页 → 毛玻璃卡片 → 弹入徽章 → 状态流转线
7. Chrome DevTools 模拟 prefers-reduced-motion → 所有动效静止
```

---

## Implementation Sequence

```
Phase 1  (Token + reduced-motion)
  ├── 1a. 补充 8 个 motion/component token
  └── 1b. 全局 prefers-reduced-motion 降级规则
        │
Phase 2  (按钮 + Chip 升级，依赖 Phase 1)
  ├── 2a. .primary-button 升级为发光版
  └── 2b. .option-chip 添加弹性过渡
        │
Phase 3  (骨架屏 + 进度条 + 徽章，依赖 Phase 1)
  ├── 3a. 骨架屏 CSS + Skeleton 组件
  ├── 3b. 进度条改为 scaleX
  └── 3c. 弹入徽章 CSS
        │
Phase 4  (TypewriterText，依赖 Phase 1)
  ├── 4a. useTypewriter hook
  ├── 4b. TypewriterText 组件 + CSS Module
  └── 4c. 单元测试
        │
Phase 5  (页面接入，依赖 Phase 2-4)
  ├── 5a. 状态流转线 — LearningWorkspace
  ├── 5b. 逐项入场 — 资源列表 + 路径时间线
  ├── 5c. 脉冲指示 — LearnPracticePage
  ├── 5d. 毛玻璃卡片 — PathPage
  └── 5e. 弹入徽章 — PathPage
        │
Phase 6  (水波纹 — 可延后)
  ├── 6a. useRipple hook + CSS
  └── 6b. 接入（按需）
```

每个 Phase 完成后可独立 merge，不阻塞后续 Phase。

---

## 暂不做的事

- 不引入 framer-motion / GSAP / animate.css 等动效库。
- 不添加庆祝彩纸/撒花动画。
- 不添加背景粒子/代码雨等环境装饰。
- 不在非对话区使用打字机效果。
- 不使用表情符号。
- 不新增独立动效配置页面。
