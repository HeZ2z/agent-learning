# 前端动态视觉增强设计规范 v0.1

## 背景

本规范基于对 `frontend-ui-optimization-v0.1.md` 完成后的前端页面的二次评估。前一阶段完成了设计 Token 体系、CSS Modules 拆分、Hook 重构、Dialog Primitive、建档向导和诊断流程化。当前前端设计语言保持极简工具风——白底、蓝主色、低装饰——但缺乏微交互反馈，页面在状态变化和用户操作时感知偏"静"。

本规范聚焦于**纯 CSS 驱动的动态视觉增强**，为关键动作和状态变化添加微交互反馈，提升操作触感、状态可感知性和学习仪式感。

## 目标

1. 为全页面主行动按钮添加发光 hover 效果和按压反馈。
2. 为建档页和诊断页的选项交互添加弹性 Chip 动画。
3. 为学习工作台的异步任务（判题中）添加脉冲指示器。
4. 为画像/路径变化添加弹入徽章提示。
5. 为建档向导和诊断页添加 scaleX 驱动的渐变进度条。
6. 为全页面数据加载场景提供骨架屏占位。
7. 为学习工作台和路径页的列表/时间线添加逐项入场动画。
8. 为 AI 生成的画像摘要和诊断结论提供打字机逐字输出效果。
9. 为学习工作台和路径页提供状态流转线可视化。
10. 为路径页的学习包摘要提供毛玻璃卡片层次感。

## 非目标

- 不引入任何动效库（framer-motion、GSAP、animate.css 等）。
- 不引入装饰性动画（庆祝彩纸、背景粒子、自动播放视效）。
- 不使用表情符号。
- 不影响现有 API 契约和业务逻辑。
- 不改变页面布局结构，仅增强已有 UI 元素的反馈。
- 不新增独立动效页面。

## 设计原则

### CSS-first 策略

所有动效优先使用 CSS `transition`、`animation`、`@keyframes` 实现。仅在需要真实运行时状态驱动时引入 JS：

| 效果 | 驱动方式 | JS 用量 |
|------|---------|--------|
| 发光按钮 | CSS `::after` + `transition` | 无 |
| 弹性 Chip | CSS `transition` with `--ease-spring` | 无，React class 切换 |
| 脉冲指示 | CSS `@keyframes pulse` | 无 |
| 弹入徽章 | CSS `@keyframes popIn` | 无 |
| 渐变进度条 | CSS `transform: scaleX()` + `transition` | 无（React state 传 scaleX 值） |
| 水波纹 | JS 点击坐标 + CSS `@keyframes ripple` | 少量（最低优先级） |
| 骨架屏 | CSS `@keyframes shimmer` | 无（React state 切换渲染） |
| 逐项入场 | CSS `nth-child` delay + `@keyframes staggerIn` | 无 |
| 打字机效果 | JS `setInterval` 逐字输出 | **唯一需要 JS 计时器的效果** |
| 状态流转线 | CSS `transition color` | 无（React class 切换） |
| 毛玻璃卡片 | CSS `backdrop-filter: blur()` | 无 |

### prefers-reduced-motion 全局降级

项目内所有 `@keyframes` 和 `transition` 必须在以下规则下降级：

```css
@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
  }

  /* 打字机特殊降级：直接显示全文，去除光标 */
  .typewriter-text.typing {
    border-right: none;
    animation: none;
  }

  .typewriter-panel__output {
    min-height: auto;
  }
}
```

### 抽象粒度

采用"纯 CSS class 为主，仅 Typewriter 抽组件"的粒度（方案 C）：

- **CSS class 层**：发光按钮、弹性 Chip、脉冲指示、弹入徽章、骨架屏、逐项入场、状态流转线、毛玻璃卡片。直接在 `tokens.css` 或组件级 `*.module.css` 中定义，通过 React className 切换触发。
- **Primitive 层**：仅 `<TypewriterText>`。因为它需要 JS 逐字计时器和 `prefers-reduced-motion` 降级逻辑，是唯一超过纯 CSS 能力范围的组件。

## 设计 Token 扩展

在现有三层 Token 体系基础上新增以下变量：

### motion token 补充

```css
:root {
  /* 新增弹性缓动 */
  --ease-spring: cubic-bezier(0.34, 1.56, 0.64, 1);

  /* 逐项入场延迟阶梯 */
  --stagger-delay: 60ms;

  /* 打字机 */
  --typewriter-cursor-color: var(--color-primary);
  --typewriter-cursor-width: 2px;

  /* 骨架屏 shimmer 色 */
  --skeleton-base: var(--color-border);
  --skeleton-shine: var(--color-surface-strong);
}
```

### 组件 token 补充

```css
:root {
  /* 发光按钮 */
  --button-glow-bg: radial-gradient(
    circle at center, rgb(255 255 255 / 18%) 0%, transparent 70%
  );

  /* 毛玻璃卡片 */
  --glass-bg: rgb(255 255 255 / 55%);
  --glass-blur: 16px;
  --glass-border: rgb(255 255 255 / 70%);
}
```

## 效果详细规范

### 1. 发光按钮（Glow Button）

**适用范围**：全页面主行动按钮
**CSS 类名**：`.btn-glow`（在 `global.css` 中替换现有 `.primary-button` 的增强版）

**行为**：
- 默认：蓝底、白色文字、内光泽 `::after` 透明
- hover：背景加深、上浮 1px、阴影扩散、`::after` 渐显
- active：回落原位、缩至 0.98
- disabled：灰底、无阴影、`::after` 隐藏、`cursor: not-allowed`

**关键 CSS 属性**：
```css
.btn-glow {
  position: relative; overflow: hidden;
  transition: background var(--duration-fast) ease,
              transform var(--duration-fast) var(--ease-out),
              box-shadow var(--duration-normal) var(--ease-out);
  box-shadow: 0 4px 14px rgb(36 87 214 / 25%);
}

.btn-glow::after {
  content: ''; position: absolute; inset: 0;
  background: var(--button-glow-bg);
  opacity: 0; transition: opacity var(--duration-fast) ease;
}

.btn-glow:hover { transform: translateY(-1px); box-shadow: 0 8px 24px rgb(36 87 214 / 35%); }
.btn-glow:hover::after { opacity: 1; }
.btn-glow:active { transform: translateY(0) scale(0.98); }
```

### 2. 弹性 Chip（Elastic Chip）

**适用范围**：建档页（模块选择、卡点类型、资源偏好）、诊断页（选项）

**CSS 类名**：`.chip`

**行为**：
- 默认：白底、灰色边框
- hover：蓝色边框、浅蓝背景、放大至 1.05x
- 选中：蓝底、白色文字、缩回至 1.02x
- 禁用：opacity 0.45、`cursor: not-allowed`、hover 不变

**关键 CSS**：
```css
.chip {
  transition: border-color var(--duration-normal) var(--ease-spring),
              background var(--duration-normal) var(--ease-spring),
              transform var(--duration-normal) var(--ease-spring),
              color var(--duration-normal) var(--ease-spring);
}
.chip:hover { transform: scale(1.05); }
.chip.selected { transform: scale(1.02); }
```

**注意**：弹性 Chip 是现有 `.option-chip` 的增强版本。迁移方式：将 `--ease-spring` 替换 `transition` 中的 `ease`，并添加 `scale` 变换。

### 3. 脉冲指示（Pulse Indicator）

**适用范围**：学习工作台中判题任务进行中状态

**CSS 类名**：`.pulse-dot`

**行为**：呼吸式波纹扩散，2s 周期，无限循环

**关键 CSS**：
```css
@keyframes pulse {
  0%, 100% { box-shadow: 0 0 0 0 rgb(15 118 110 / 40%); }
  50% { box-shadow: 0 0 0 10px rgb(15 118 110 / 0%); }
}
```

### 4. 弹入徽章（Pop-in Badge）

**适用范围**：学习工作台（画像更新提示）、路径页（路径重规划提示）

**CSS 类名**：`.badge-pop`

**行为**：scale(0) → scale(1.15) → scale(1)，一次性入场动画

**关键 CSS**：
```css
@keyframes popIn {
  0% { transform: scale(0); opacity: 0; }
  60% { transform: scale(1.15); }
  100% { transform: scale(1); opacity: 1; }
}
```

**React 集成**：通过 `key` prop 变化触发重新挂载：
```tsx
<Badge key={`profile-v${version}`}>v{version}</Badge>
```

### 5. 渐变进度条（Gradient Progress）

**适用范围**：建档向导（步骤进度）、诊断页（答题进度）

**实现方式**：`transform: scaleX()` 替代 `width` 百分比，避免触发 Layout 重排。

**关键 CSS**：
```css
.progress-bar {
  height: 6px; border-radius: 3px;
  background: var(--color-border); overflow: hidden;
  transform-origin: left center;
}

.progress-fill {
  height: 100%; border-radius: 3px;
  transform-origin: left center;
  background: linear-gradient(90deg, var(--color-primary), #4f8fff);
  transform: scaleX(0);
  transition: transform 0.6s var(--ease-out);
  will-change: transform;
}
```

**React 集成**：通过 `style={{ transform: 'scaleX(' + ratio + ')' }}` 传入进度比例。

### 6. 骨架屏（Skeleton Screen）

**适用范围**：全页面数据加载占位

**实现方式**：React 组件根据 `isLoading` state 条件渲染 `<SkeletonLine>` / `<SkeletonCard>` 或真实内容。动画本身纯 CSS shimmer。

**组件接口**：
```tsx
// 文本行骨架
<SkeletonLine />  // 单行，最后一行自动 60% 宽度

// 卡片骨架
<SkeletonCard />  // 固定高度 80px 卡片
```

**关键 CSS**：
```css
@keyframes shimmer {
  0% { background-position: -200% 0; }
  100% { background-position: 200% 0; }
}
```

### 7. 逐项入场（Staggered Entrance）

**适用范围**：学习工作台资源列表、路径页学习节点时间线

**CSS 类名**：`.stagger-item`

**行为**：每个子项 `opacity: 0, translateY(10px)` → `opacity: 1, translateY(0)`，通过 `nth-child` 错开 `--stagger-delay` 延迟。

**关键 CSS**：
```css
.stagger-item {
  opacity: 0; transform: translateY(10px);
  animation: staggerIn 0.35s var(--ease-out) forwards;
}

.stagger-item:nth-child(1) { animation-delay: calc(var(--stagger-delay) * 1); }
.stagger-item:nth-child(2) { animation-delay: calc(var(--stagger-delay) * 2); }
/* ... up to nth-child(5) */

@keyframes staggerIn {
  to { opacity: 1; transform: translateY(0); }
}
```

**React 集成**：通过在父容器上施加 `key` 变化触发子元素重新挂载和动画重播。

### 8. 打字机效果（Typewriter）

**适用范围**：学习工作台对话区的 AI 生成的画像分析总结和诊断结论

**组件**：`<TypewriterText>`（唯一需要抽成组件的效果）

**组件接口**：
```tsx
interface TypewriterTextProps {
  text: string;
  /** 逐字间隔，默认 45ms */
  speed?: number;
  /** 是否正在输出 */
  isTyping: boolean;
  /** 输出完成回调 */
  onComplete?: () => void;
}
```

**渲染结构**：
```tsx
<div className="typewriter-panel">
  <h3>画像分析总结</h3>
  <div className="typewriter-panel__output">
    <p className={`typewriter-text ${isTyping ? 'typing' : 'done'}`}>
      {visibleText}
    </p>
  </div>
  <div className="typewriter-panel__actions">
    <button className="btn-glow" disabled={isTyping}>
      {isTyping ? '生成中...' : '生成画像摘要'}
    </button>
  </div>
</div>
```

**关键 CSS**：
```css
.typewriter-panel { display: grid; gap: 12px; }

.typewriter-panel__output {
  min-height: 140px;
  max-height: 160px;
  overflow-y: auto;
}

.typewriter-text.typing {
  border-right: var(--typewriter-cursor-width) solid var(--typewriter-cursor-color);
  animation: cursorBlink 0.8s step-end infinite;
}

.typewriter-text.done {
  border-right: none;
}
```

**prefers-reduced-motion 降级**：直接显示完整 `text`，不启用 `setInterval`，不显示光标。

### 9. 状态流转线（Status Flow）

**适用范围**：学习工作台 NextActionBanner 旁、路径页进度区

**CSS 类名**：`.status-flow`、`.status-step`

**行为**：已完成 → teal，当前 → blue + 加粗，待完成 → 灰色。颜色过渡使用 `transition: color var(--duration-slow) var(--ease-out)`。

**结构示例**：
```tsx
<div className="status-flow">
  <span className="status-step done">建档</span> →
  <span className="status-step done">诊断</span> →
  <span className="status-step active">学习中</span> →
  <span className="status-step">待反馈</span> →
  <span className="status-step">已完成</span>
</div>
```

### 10. 毛玻璃卡片（Glass Card）

**适用范围**：路径页的学习包摘要、画像信息展示

**CSS 类名**：`.glass-card`（子卡片）、`.glass-stage`（父容器渐变背景）

**关键 CSS**：
```css
.glass-stage {
  background: linear-gradient(135deg, #e0ecff, #ede0ff, #e0f0ff, #e0ecff);
}

.glass-card {
  background: var(--glass-bg);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  border: 1px solid var(--glass-border);
}
```

### 11. 水波纹（Ripple）— 最低优先级

**适用范围**：学习工作台卡片区

**CSS 类名**：`.btn-ripple`

**实现方式**：JS 点击坐标 → 创建 `<span className="ripple-effect">` → CSS `@keyframes ripple` 扩散后移除 DOM。

此效果标记为**最低优先级**，在所有其他效果完成且验证通过后再考虑。

## 页面效果映射

| 效果 | 起始页 | 建档向导 | 诊断页 | 学习工作台 | 练习页 | 路径页 |
|------|:---:|:---:|:---:|:---:|:---:|:---:|
| 发光按钮 | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| 弹性 Chip | — | ✓ | ✓ | — | — | — |
| 脉冲指示 | — | — | — | ✓ | ✓ | — |
| 弹入徽章 | — | — | — | ✓ | — | ✓ |
| 渐变进度条 | — | ✓ | ✓ | — | — | — |
| 水波纹 | — | — | — | (低优) | — | (低优) |
| 骨架屏 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 逐项入场 | — | — | — | ✓ | — | ✓ |
| 打字机 | — | — | — | ✓(对话区) | — | — |
| 状态流转线 | — | — | — | ✓ | — | ✓ |
| 毛玻璃卡片 | — | — | — | — | — | ✓ |

## 验收标准

### 视觉

- 所有按钮 hover 有光泽和阴影变化，active 有按压反馈，disabled 灰显。
- Chip 选中/取消有弹性动画，无生硬跳变。
- 判题进行中有呼吸波纹指示。
- 进度条填充使用平滑渐变过渡。
- 骨架屏 shimmer 动画流畅。
- 打字机光标闪烁、文字逐字输出，按钮静止不动。
- 毛玻璃卡片在渐变背景上可见模糊背景。

### 可访问性

- 所有动画在 `prefers-reduced-motion: reduce` 下静止或瞬间完成。
- 打字机降级时直接显示全文。

### 性能

- 零动效库引入。bundle size 增加仅来自 CSS 代码（预计 < 2KB gzip）。
- 进度条使用 `transform` 而非 `width`，不触发 Layout。
- 骨架屏使用纯 CSS `background-position` 动画，不触发 Paint（仅 Composite）。
- `will-change: transform` 仅用于进度条 fill 元素，不滥用。

### 测试

- `pnpm typecheck` 零错误。
- `pnpm test` 14 测试全通过。
- `pnpm build` 成功。
- 新增 TypewriterText 组件 2-3 个单元测试（正常输出、reduced-motion 降级、输出完成回调）。
