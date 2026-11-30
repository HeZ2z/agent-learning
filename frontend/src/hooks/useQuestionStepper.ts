import { useCallback, useEffect, useState } from 'react';

export interface UseQuestionStepperReturn {
  currentIndex: number;
  next: () => void;
  prev: () => void;
  jumpTo: (index: number) => void;
  isFirst: boolean;
  isLast: boolean;
}

export function useQuestionStepper(total: number): UseQuestionStepperReturn {
  const [currentIndex, setCurrentIndex] = useState(0);

  const clamp = useCallback(
    (index: number, maxTotal: number) => {
      const maxIdx = Math.max(0, maxTotal - 1);
      return Math.min(Math.max(0, index), maxIdx);
    },
    []
  );

  // Clamp current index if total changes
  useEffect(() => {
    setCurrentIndex((prevIndex) => clamp(prevIndex, total));
  }, [total, clamp]);

  const next = useCallback(() => {
    setCurrentIndex((prevIndex) => clamp(prevIndex + 1, total));
  }, [total, clamp]);

  const prev = useCallback(() => {
    setCurrentIndex((prevIndex) => clamp(prevIndex - 1, total));
  }, [total, clamp]);

  const jumpTo = useCallback(
    (index: number) => {
      setCurrentIndex(clamp(index, total));
    },
    [total, clamp]
  );

  const isFirst = currentIndex === 0;
  const isLast = currentIndex === Math.max(0, total - 1);

  return {
    currentIndex,
    next,
    prev,
    jumpTo,
    isFirst,
    isLast,
  };
}
