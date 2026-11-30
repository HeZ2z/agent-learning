import { ChevronRight, Sparkles, X } from 'lucide-react';
import { useState } from 'react';

import { cn } from '../../lib/cn';

type ChatQuickActionsProps = {
  label: string;
  prompts: string[];
  onSelect: (prompt: string) => void;
  disabled?: boolean;
  variant?: 'empty' | 'compact';
};

export function ChatQuickActions({
  label,
  prompts,
  onSelect,
  disabled = false,
  variant = 'compact',
}: ChatQuickActionsProps) {
  const [expanded, setExpanded] = useState(false);
  const [dismissed, setDismissed] = useState(false);

  if (prompts.length === 0 || dismissed) return null;

  const visiblePrompts = variant === 'empty' || expanded ? prompts : prompts.slice(0, 3);
  const hasMore = prompts.length > visiblePrompts.length;

  if (variant === 'empty') {
    return (
      <div className="flex w-full max-w-[340px] flex-col gap-2 text-left" aria-label={label}>
        <div className="flex items-center justify-center gap-1.5 text-xs font-semibold text-slate-500">
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{label}</span>
        </div>
        {visiblePrompts.map((prompt) => (
          <button
            key={prompt}
            className="min-h-10 rounded-btn border border-slate-200 bg-white px-3 py-2.5 text-left text-xs font-semibold leading-snug text-text shadow-sm transition-colors hover:border-primary hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20 disabled:cursor-not-allowed disabled:opacity-60"
            disabled={disabled}
            type="button"
            onClick={() => onSelect(prompt)}
          >
            {prompt}
          </button>
        ))}
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2 border-t border-slate-100 bg-white px-3 py-2" aria-label={label}>
      <div className="flex min-w-0 flex-1 items-center gap-1.5 overflow-hidden">
        <Sparkles className="h-3.5 w-3.5 shrink-0 text-primary" aria-hidden="true" />
        <div className="flex min-w-0 flex-1 items-center gap-2 overflow-x-auto pb-0.5">
          {visiblePrompts.map((prompt, index) => (
            <button
              key={prompt}
              className={cn(
                'shrink-0 rounded-full border px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20 disabled:cursor-not-allowed disabled:opacity-60',
                index === 0
                  ? 'border-primary/20 bg-primary/5 text-primary hover:border-primary/40 hover:bg-primary/10'
                  : 'border-slate-200 bg-slate-50 text-slate-600 hover:border-primary/30 hover:text-primary',
              )}
              disabled={disabled}
              type="button"
              onClick={() => onSelect(prompt)}
            >
              {prompt}
            </button>
          ))}
          {hasMore || expanded ? (
            <button
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-slate-200 bg-white text-slate-500 transition-colors hover:border-primary/30 hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20"
              type="button"
              aria-label={expanded ? '收起快捷问题' : '查看更多快捷问题'}
              onClick={() => setExpanded((value) => !value)}
            >
              <ChevronRight
                className={cn('h-4 w-4 transition-transform', expanded && 'rotate-90')}
                aria-hidden="true"
              />
            </button>
          ) : null}
        </div>
      </div>
      <button
        className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20"
        type="button"
        aria-label="收起快捷问题"
        onClick={() => setDismissed(true)}
      >
        <X className="h-4 w-4" aria-hidden="true" />
      </button>
    </div>
  );
}
