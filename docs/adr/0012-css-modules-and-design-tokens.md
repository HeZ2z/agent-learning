# Adopt CSS Modules with a three-tier design token system and selective headless primitives

**Status: superseded by ADR-0023**

v0.1 frontend currently uses a single 980-line `styles.css` with ad-hoc CSS custom properties. As the number of pages and components grows, the lack of component-level style isolation and a coherent design token hierarchy causes browser-default form regression, class-definition drift, and inconsistent spacing/color usage across pages.

We therefore adopt **CSS Modules** as the component styling mechanism (zero-config with Vite), establish a **three-tier design token system** (raw → semantic → selective component tokens, targeting 70–90 tokens total), and selectively introduce **headless primitive components** (Dialog, Tooltip, Select) from Radix UI or shadcn/ui for complex interactive patterns.

The visual language remains the existing minimalist tool-style (white backgrounds, blue primary, low decoration). No full UI library migration, no Tailwind CSS rewrite, no dark mode in v0.1.

Constraint: visual style must stay consistent with the current "极简工具风" design language  
Constraint: all animations must respect `prefers-reduced-motion`  
Constraint: CSS Modules are Vite-native; no additional build tooling  
Constraint: primitive components only provide behavior and accessibility; visual styling remains controlled by our own design tokens  
Rejected: Tailwind CSS | 980 lines of existing CSS would produce a large diff; utility-first class naming does not inherently improve design quality for this project  
Rejected: Ant Design / MUI full component library | would overwhelm the existing visual style and increase bundle size for a two-person team demo  
Rejected: CSS-in-JS runtime (styled-components, Emotion) | adds runtime cost and deviates from Vite's zero-config CSS Modules support  
Rejected: full design system with dark mode, high-contrast mode, and 150+ tokens | over-engineered for a single-theme 408 exam prep tool  
Confidence: high  
Scope-risk: medium — touches all pages and components but incrementally  
Directive: future components should use CSS Modules by default; global styles should only contain reset, tokens, and base typography  
Tested: existing 14 frontend tests (Vitest) must continue to pass; manual visual regression across all 6 pages  
Not-tested: automated visual regression testing (pixel diff) is not in scope for v0.1  
