# Full Tailwind style-system migration

The frontend style system will move from mixed global CSS, CSS Modules, and partial Tailwind usage to a full Tailwind CSS v4 implementation. This supersedes ADR-0023's incremental migration rule: the target is to remove business component styles from `styles.css` and CSS Modules while preserving the 408 exam-prep learning guide's state-driven information architecture.

Tailwind remains CSS-first: existing design tokens stay the theme source through `@theme`, with no separate `tailwind.config.js` source of truth. Global CSS is limited to Tailwind imports, token mapping, reset/base shell concerns, reduced-motion rules, and narrowly scoped generated-content styling such as Markdown. React structure may be flattened for clearer flex/grid layouts, but route semantics, learning-session state, `nextAction`, path-node accessibility, API calls, React keys, and test contracts must not change.

The migration introduces `clsx`, `tailwind-merge`, and `class-variance-authority` for typed UI primitives and conflict-safe class composition, plus `lucide-react` for structural icons. The visual language remains restrained, desktop-dense, and study-focused: academic blue as the primary action color, teal/emerald for completion, amber for warnings, red for errors, system Chinese font stack, moderate radius, weak shadows, complete focus/disabled/loading states, and no marketing, kid-learning, or generic dashboard restyle.

Completion requires refactor-safe semantic tests, `typecheck`, `lint`, unit tests, production build, and Playwright visual smoke checks across the core learning-guide routes.
