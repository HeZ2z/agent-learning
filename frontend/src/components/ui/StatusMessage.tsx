import type { HTMLAttributes } from 'react';
import { cva, type VariantProps } from 'class-variance-authority';

import { cn } from '../../lib/cn';

export const statusMessageVariants = cva(
  'rounded-card border px-3 py-2 text-sm font-medium',
  {
    variants: {
      tone: {
        neutral: 'border-border bg-surface-muted text-text-muted',
        info: 'border-primary/20 bg-primary-soft text-primary',
        success: 'border-teal/20 bg-teal-soft text-teal',
        warning: 'border-warning/20 bg-amber-50 text-warning',
        danger: 'border-danger/20 bg-danger-soft text-danger',
      },
    },
    defaultVariants: {
      tone: 'neutral',
    },
  },
);

export type StatusMessageProps = HTMLAttributes<HTMLParagraphElement> &
  VariantProps<typeof statusMessageVariants>;

export function StatusMessage({
  className,
  tone,
  role,
  'aria-live': ariaLive = 'polite',
  ...props
}: StatusMessageProps) {
  return (
    <p
      aria-live={ariaLive}
      className={cn(statusMessageVariants({ tone }), className)}
      role={role}
      {...props}
    />
  );
}
