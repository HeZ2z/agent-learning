import { useEffect, useRef, type ReactNode } from 'react';

import { Button } from './ui';
import { cn } from '../lib/cn';

export type DialogProps = {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
  /** Dialog width variant. Default: 'md' (560px). 'fullscreen' targets 95vw/95vh for immersive views. */
  width?: 'sm' | 'md' | 'fullscreen';
};

/**
 * Generic modal dialog primitive.
 *
 * Provides overlay, ESC/click-outside close, focus trap, close-button,
 * and fade+scale entry animation with prefers-reduced-motion support.
 */
export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  width = 'md',
}: DialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);

  // Capture previous focus and move focus into the dialog on open
  useEffect(() => {
    if (!open) return;

    previousFocusRef.current = document.activeElement as HTMLElement | null;

    // Small delay to let the dialog render before focusing
    const id = setTimeout(() => {
      const firstFocusable = dialogRef.current?.querySelector<HTMLElement>(
        'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])',
      );
      firstFocusable?.focus();
    }, 0);

    return () => clearTimeout(id);
  }, [open]);

  // Restore focus when the dialog closes without unmounting the component
  useEffect(() => {
    if (wasOpenRef.current && !open) {
      previousFocusRef.current?.focus();
      previousFocusRef.current = null;
    }
    wasOpenRef.current = open;
  }, [open]);

  // Restore focus on unmount
  useEffect(() => {
    return () => {
      previousFocusRef.current?.focus();
    };
  }, []);

  // ESC key and focus trap
  useEffect(() => {
    if (!open) return;

    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        onClose();
        return;
      }

      if (e.key !== 'Tab') {
        return;
      }

      const focusable = Array.from(
        dialogRef.current?.querySelectorAll<HTMLElement>(
          'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      );

      if (focusable.length === 0) {
        e.preventDefault();
        dialogRef.current?.focus();
        return;
      }

      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const active = document.activeElement;

      if (e.shiftKey && active === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      }
    }
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const isFullscreen = width === 'fullscreen';

  const dialogClass = cn(
    'relative overflow-y-auto rounded-[var(--dialog-radius)] bg-[color:var(--dialog-bg)] p-6 shadow-[var(--dialog-shadow)] motion-safe:animate-[dialogIn_var(--duration-normal)_var(--ease-out)]',
    isFullscreen
      ? 'w-[95vw] h-[95vh] max-h-[95vh]'
      : 'max-h-[calc(100vh_-_var(--space-10)_*_2)] w-[min(var(--dialog-width-md),calc(100vw_-_var(--space-8)))]',
    width === 'sm' && !isFullscreen && 'w-[min(var(--dialog-width-sm),calc(100vw_-_2rem))]',
  );

  return (
    <div
      className="fixed inset-0 z-[1000] flex items-center justify-center bg-[color:var(--dialog-overlay-bg)] motion-safe:animate-[overlayIn_var(--duration-normal)_var(--ease-out)]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        className={dialogClass}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
      >
        <header className="relative mb-4 pr-10">
          <h3 className="m-0 text-lg font-semibold text-slate-950">{title}</h3>
          {description ? <p className="mt-1 text-sm text-slate-500">{description}</p> : null}
          <Button
            aria-label="关闭"
            className="absolute right-0 top-0 text-slate-500 hover:text-slate-900"
            size="icon"
            variant="ghost"
            type="button"
            onClick={onClose}
          >
            ✕
          </Button>
        </header>

        {children}

        {footer ? (
          <div className="mt-5 flex justify-end gap-2 border-t border-slate-200 pt-3">
            {footer}
          </div>
        ) : null}
      </div>
    </div>
  );
}
