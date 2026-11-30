import type { HTMLAttributes } from 'react';
import { cva, type VariantProps } from 'class-variance-authority';

import { cn } from '../../lib/cn';

export const badgeVariants = cva(
  'inline-flex items-center gap-1 rounded-pill border px-2 py-0.5 text-xs font-semibold leading-none',
  {
    variants: {
      variant: {
        neutral: 'border-border bg-surface-muted text-text-muted',
        primary: 'border-primary/20 bg-primary-soft text-primary',
        success: 'border-teal/20 bg-teal-soft text-teal',
        warning: 'border-warning/20 bg-amber-50 text-warning',
        danger: 'border-danger/20 bg-danger-soft text-danger',
      },
    },
    defaultVariants: {
      variant: 'neutral',
    },
  },
);

export type BadgeProps = HTMLAttributes<HTMLSpanElement> &
  VariantProps<typeof badgeVariants>;

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
