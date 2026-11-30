import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useQuestionStepper } from './useQuestionStepper';

describe('useQuestionStepper', () => {
  it('should initialize with index 0 and correct flags', () => {
    const { result } = renderHook(() => useQuestionStepper(3));
    expect(result.current.currentIndex).toBe(0);
    expect(result.current.isFirst).toBe(true);
    expect(result.current.isLast).toBe(false);
  });

  it('should navigate next and prev correctly', () => {
    const { result } = renderHook(() => useQuestionStepper(3));

    act(() => {
      result.current.next();
    });
    expect(result.current.currentIndex).toBe(1);
    expect(result.current.isFirst).toBe(false);
    expect(result.current.isLast).toBe(false);

    act(() => {
      result.current.next();
    });
    expect(result.current.currentIndex).toBe(2);
    expect(result.current.isFirst).toBe(false);
    expect(result.current.isLast).toBe(true);

    // Should clamp on next
    act(() => {
      result.current.next();
    });
    expect(result.current.currentIndex).toBe(2);

    act(() => {
      result.current.prev();
    });
    expect(result.current.currentIndex).toBe(1);

    act(() => {
      result.current.prev();
    });
    expect(result.current.currentIndex).toBe(0);

    // Should clamp on prev
    act(() => {
      result.current.prev();
    });
    expect(result.current.currentIndex).toBe(0);
  });

  it('should jumpTo correctly within bounds', () => {
    const { result } = renderHook(() => useQuestionStepper(5));

    act(() => {
      result.current.jumpTo(3);
    });
    expect(result.current.currentIndex).toBe(3);

    // Out of bounds high
    act(() => {
      result.current.jumpTo(10);
    });
    expect(result.current.currentIndex).toBe(4);

    // Out of bounds low
    act(() => {
      result.current.jumpTo(-2);
    });
    expect(result.current.currentIndex).toBe(0);
  });

  it('should clamp index when total decreases', () => {
    const total = 5;
    const { result, rerender } = renderHook(({ t }) => useQuestionStepper(t), {
      initialProps: { t: total },
    });

    act(() => {
      result.current.jumpTo(4);
    });
    expect(result.current.currentIndex).toBe(4);

    rerender({ t: 3 });
    expect(result.current.currentIndex).toBe(2);
  });
});
