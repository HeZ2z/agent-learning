import type { HTMLAttributes } from 'react';
import { cva, type VariantProps } from 'class-variance-authority';

import { cn } from '../../lib/cn';

export const panelVariants = cva('rounded-card border', {
  variants: {
    variant: {
      surface: 'border-border bg-surface shadow-sm',
      muted: 'border-border bg-surface-muted',
      subtle: 'border-slate-100 bg-slate-50/50',
      danger: 'border-danger/20 bg-danger-soft text-danger',
    },
    padding: {
      none: 'p-0',
      sm: 'p-3',
      md: 'p-4',
      lg: 'p-6',
    },
  },
  defaultVariants: {
    variant: 'surface',
    padding: 'md',
  },
});

export type PanelProps = HTMLAttributes<HTMLDivElement> &
  VariantProps<typeof panelVariants>;

export function Panel({ className, variant, padding, ...props }: PanelProps) {
  return <div className={cn(panelVariants({ variant, padding }), className)} {...props} />;
}
