# Adopt Tailwind CSS with Shadcn/Radix primitives and Stepperize for local UI flows

**Status: superseded by ADR-0026**

The frontend usability work for the 408 exam-prep learning loop now needs faster iteration on dense, stateful interaction surfaces than the earlier CSS Modules direction provides. We adopt Tailwind CSS as the forward style engine, keep design tokens as the theme source, and use Shadcn/Radix primitives for accessible interaction behavior. Stepperize or equivalent stepper tooling may be used only for local UI step control such as profiling wizards, diagnosis question flow, or confirmation dialogs; it must not own the main learning-loop state, path-node unlock semantics, next actions, exercise gates, or student profile updates.

Tailwind integration uses the v4 CSS-first path with the official Vite plugin. Existing CSS custom-property tokens remain the source of truth; Tailwind `@theme` variables map to the current token names such as `--color-primary`, `--color-surface`, `--color-border`, `--radius-lg`, and `--shadow-card` instead of introducing a second color or spacing system.

Existing CSS Modules and global CSS are not deleted in one pass. Migration follows "new code uses Tailwind; touched closed-loop UI units migrate as a unit", with diagnosis feedback as the first proving ground. Material Design 3 is rejected because its mobile-system visual language and density assumptions conflict with the current restrained exam-prep tool style.

Considered Options:
- Keep CSS Modules as the default: rejected because the existing global stylesheet has grown into a broad cross-page coupling surface and slows high-frequency interaction iteration.
- Full immediate rewrite: rejected because it would mix infrastructure migration with usability fixes and create unnecessary delivery risk.
- Material Design 3: rejected because it imposes a strong visual system that does not fit the desktop-heavy learning workspace.
