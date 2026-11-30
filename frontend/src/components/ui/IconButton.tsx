import type { ButtonHTMLAttributes, ReactNode } from 'react';

import { Button, type ButtonProps } from './Button';

export type IconButtonProps = Omit<ButtonProps, 'children' | 'size'> &
  ButtonHTMLAttributes<HTMLButtonElement> & {
    label: string;
    children: ReactNode;
  };

export function IconButton({ label, children, ...props }: IconButtonProps) {
  return (
    <Button aria-label={label} size="icon" {...props}>
      {children}
    </Button>
  );
}
