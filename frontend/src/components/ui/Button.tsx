import type { ButtonHTMLAttributes } from 'react';
import { cva, type VariantProps } from 'class-variance-authority';

import { cn } from '../../lib/cn';

export const buttonVariants = cva(
  'inline-flex items-center justify-center gap-2 rounded-btn border font-semibold transition-all duration-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20 disabled:pointer-events-none disabled:cursor-not-allowed disabled:border-disabled disabled:bg-disabled disabled:text-white disabled:shadow-none',
  {
    variants: {
      variant: {
        primary:
          'border-primary bg-primary text-white shadow-[0_4px_14px_rgb(36_87_214_/_25%)] hover:border-primary-hover hover:bg-primary-hover hover:shadow-[0_8px_24px_rgb(36_87_214_/_35%)] active:scale-[0.98]',
        secondary:
          'border-border-strong bg-white text-text hover:bg-surface-muted hover:text-text active:scale-[0.98]',
        ghost:
          'border-transparent bg-transparent text-text-muted hover:bg-surface-muted hover:text-text active:scale-[0.98]',
        danger:
          'border-danger bg-danger text-white hover:bg-danger/90 active:scale-[0.98]',
      },
      size: {
        sm: 'min-h-8 px-3 py-1.5 text-xs',
        md: 'min-h-10 px-4 py-2 text-sm',
        lg: 'min-h-11 px-5 py-2.5 text-base',
        icon: 'h-9 w-9 p-0',
      },
    },
    defaultVariants: {
      variant: 'primary',
      size: 'md',
    },
  },
);

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> &
  VariantProps<typeof buttonVariants>;

export function Button({ className, variant, size, type = 'button', ...props }: ButtonProps) {
  return (
    <button
      className={cn(buttonVariants({ variant, size }), className)}
      type={type}
      {...props}
    />
  );
}
