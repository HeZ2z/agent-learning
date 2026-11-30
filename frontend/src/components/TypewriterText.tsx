import { useEffect } from 'react';

import { useTypewriter } from '../hooks/useTypewriter';
import { cn } from '../lib/cn';

export interface TypewriterTextProps {
  /** Full text to type out. */
  text: string;
  /** Interval per character in ms. Default: 45. */
  speed?: number;
  /** When true, starts typing. */
  isActive: boolean;
  /** Called when typing finishes. */
  onComplete?: () => void;
}

/**
 * Typewriter text animation.
 *
 * Renders text character-by-character inside a fixed-height container.
 * Supports prefers-reduced-motion (shows full text immediately).
 * The parent is responsible for placing the trigger button outside
 * the fixed-height output container so it never moves.
 *
 * Usage:
 * ```tsx
 * <div className="grid gap-3">
 *   <div className="min-h-36">
 *     <TypewriterText text={summary} isActive={isGenerating} onComplete={onDone} />
 *   </div>
 *   <div>
 *     <button disabled={isGenerating}>生成画像摘要</button>
 *   </div>
 * </div>
 * ```
 */
export function TypewriterText({
  text,
  speed = 45,
  isActive,
  onComplete,
}: TypewriterTextProps) {
  const { visibleText, isTyping, start, cancel } = useTypewriter(speed);

  useEffect(() => {
    if (isActive && text) {
      start(text);
    }
    // Cleanup: cancel interval when isActive flips to false or component unmounts
    return () => {
      cancel();
    };
  }, [isActive, text, start, cancel]);

  // Notify parent when typing completes
  useEffect(() => {
    if (!isTyping && visibleText === text && visibleText.length > 0) {
      onComplete?.();
    }
  }, [isTyping, visibleText, text, onComplete]);

  return (
    <p
      className={cn(
        'm-0 whitespace-pre-wrap',
        isTyping
          ? 'border-r-[var(--typewriter-cursor-width)] border-solid border-r-[var(--typewriter-cursor-color)] motion-safe:animate-[cursorBlink_0.8s_step-end_infinite]'
          : 'border-r-0',
      )}
      aria-label={isTyping ? '正在生成...' : text}
      role="status"
      aria-live="polite"
    >
      {isActive ? visibleText : text}
    </p>
  );
}
