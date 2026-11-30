import { Send, Square } from 'lucide-react';
import { useLayoutEffect, useRef, useState } from 'react';

import { Button, Textarea } from '../ui';

type ChatComposerProps = {
  onSubmit: (message: string) => void | Promise<void>;
  onStop?: () => void;
  placeholder?: string;
  disabled?: boolean;
  submitLabel?: string;
  submittingLabel?: string;
  stopLabel?: string;
  isSubmitting?: boolean;
};

export function ChatComposer({
  onSubmit,
  placeholder = '输入你的问题...',
  disabled = false,
  submitLabel = '发送',
  submittingLabel = '发送中',
  stopLabel = '停止生成',
  isSubmitting = false,
  onStop,
}: ChatComposerProps) {
  const [inputValue, setInputValue] = useState('');
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const canSubmit = !disabled && !isSubmitting && inputValue.trim() !== '';
  const canStop = isSubmitting && onStop;

  useLayoutEffect(() => {
    const input = inputRef.current;
    if (!input) return;
    input.style.height = 'auto';
    const lineHeight = 20;
    const maxHeight = lineHeight * 5 + 18;
    input.style.height = `${Math.min(input.scrollHeight, maxHeight)}px`;
  }, [inputValue]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = inputValue.trim();
    if (!trimmed || !canSubmit) return;

    setInputValue('');
    await onSubmit(trimmed);
    inputRef.current?.focus();
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      const form = (e.target as HTMLElement).closest('form');
      if (form) form.requestSubmit();
    }
  }

  return (
    <form className="flex items-end gap-2 border-t border-slate-200 px-6 py-3 shrink-0" onSubmit={(e) => void handleSubmit(e)}>
      <Textarea
        ref={inputRef}
        className="max-h-[118px] min-h-10 flex-1 resize-none overflow-y-auto border-slate-200 rounded px-3.5 py-2.5 text-xs leading-5 placeholder:text-slate-400"
        placeholder={placeholder}
        rows={1}
        value={inputValue}
        onChange={(e) => setInputValue(e.target.value)}
        onKeyDown={handleKeyDown}
        disabled={disabled || isSubmitting}
      />
      <Button
        type={canStop ? 'button' : 'submit'}
        className="min-h-10 shrink-0 px-3.5 py-2 text-xs rounded"
        size="sm"
        variant={canStop ? 'secondary' : 'primary'}
        disabled={!canStop && !canSubmit}
        onClick={canStop ? onStop : undefined}
      >
        {canStop ? (
          <>
            <Square className="h-3.5 w-3.5" aria-hidden="true" />
            {stopLabel}
          </>
        ) : (
          <>
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
            {isSubmitting ? submittingLabel : submitLabel}
          </>
        )}
      </Button>
    </form>
  );
}
