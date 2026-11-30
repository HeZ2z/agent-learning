import { useCallback, useEffect, useRef, useState } from 'react';

export interface UseTypewriterReturn {
  visibleText: string;
  isTyping: boolean;
  start: (text: string) => void;
  cancel: () => void;
}

/** Returns true if the user has requested reduced motion. */
function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined') return false;
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function useTypewriter(speed: number = 45): UseTypewriterReturn {
  const [visibleText, setVisibleText] = useState('');
  const [isTyping, setIsTyping] = useState(false);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const indexRef = useRef(0);
  const textRef = useRef('');

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const cancel = useCallback(() => {
    clearTimer();
    setIsTyping(false);
  }, [clearTimer]);

  // Cleanup on unmount
  useEffect(() => {
    return () => clearTimer();
  }, [clearTimer]);

  const start = useCallback(
    (text: string) => {
      clearTimer();
      textRef.current = text;
      indexRef.current = 0;

      if (prefersReducedMotion()) {
        // Reduced motion: show full text immediately
        setVisibleText(text);
        setIsTyping(false);
        return;
      }

      setVisibleText('');
      setIsTyping(true);

      timerRef.current = setInterval(() => {
        indexRef.current += 1;
        if (indexRef.current >= textRef.current.length) {
          clearTimer();
          setVisibleText(textRef.current);
          setIsTyping(false);
          return;
        }
        setVisibleText(textRef.current.slice(0, indexRef.current));
      }, speed);
    },
    [speed, clearTimer],
  );

  return { visibleText, isTyping, start, cancel };
}
