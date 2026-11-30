import { useRef, useEffect, useState } from 'react';

import { cn } from '../lib/cn';

type MaterialContentPanelProps = {
  title: string;
  segments: { segmentIndex: number; text: string }[] | null;
  highlightedSegmentIndex?: number | null;
  onHighlightClear?: () => void;
};

export function MaterialContentPanel({
  title,
  segments,
  highlightedSegmentIndex,
  onHighlightClear,
}: MaterialContentPanelProps) {
  const segmentRefs = useRef<Map<number, HTMLParagraphElement>>(new Map());
  const [activeHighlightIndex, setActiveHighlightIndex] = useState<number | null>(null);

  useEffect(() => {
    if (highlightedSegmentIndex === null || highlightedSegmentIndex === undefined) return;

    setActiveHighlightIndex(highlightedSegmentIndex);

    let clearTimer: ReturnType<typeof setTimeout> | undefined;

    const clearHighlight = () => {
      setActiveHighlightIndex(null);
      onHighlightClear?.();
    };

    const scrollAndClear = (target: HTMLElement) => {
      target.scrollIntoView({ behavior: 'smooth', block: 'center' });
      clearTimer = setTimeout(clearHighlight, 2000);
    };

    // Try immediately; if element not found (cross-material), wait briefly.
    const el = segmentRefs.current.get(highlightedSegmentIndex);
    if (el) {
      scrollAndClear(el);
      return () => {
        if (clearTimer) clearTimeout(clearTimer);
      };
    }

    const retryTimer = setTimeout(() => {
      const found = document.querySelector(
        `[data-segment-index="${highlightedSegmentIndex}"]`,
      ) as HTMLElement | null;
      if (!found) {
        clearHighlight();
        return;
      }
      scrollAndClear(found);
    }, 50);

    return () => {
      clearTimeout(retryTimer);
      if (clearTimer) clearTimeout(clearTimer);
    };
  }, [highlightedSegmentIndex, onHighlightClear]);

  function setSegmentRef(index: number) {
    return (el: HTMLParagraphElement | null) => {
      if (el) {
        segmentRefs.current.set(index, el);
      } else {
        segmentRefs.current.delete(index);
      }
    };
  }

  if (!segments || segments.length === 0) {
    return (
      <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm shrink-0 flex flex-col gap-2.5">
        <div className="flex justify-between items-center gap-3">
          <h4 className="m-0 text-sm font-bold text-text">{title}</h4>
        </div>
        <p className="m-0 text-xs text-text-muted">材料内容暂不可用</p>
      </div>
    );
  }

  return (
    <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm shrink-0 flex flex-col gap-2.5">
      <div className="flex justify-between items-center gap-3">
        <h4 className="m-0 text-sm font-bold text-text">{title}</h4>
        <span className="text-[10px] text-text-muted font-semibold">
          {segments.length} 段
        </span>
      </div>
      <div className="flex flex-col gap-2 bg-slate-50/50 p-2.5 border border-slate-100 rounded-card max-h-[320px] overflow-y-auto">
        {segments.map((seg) => {
          const isHighlighted = activeHighlightIndex === seg.segmentIndex;

          return (
            <p
              key={seg.segmentIndex}
              ref={setSegmentRef(seg.segmentIndex)}
              id={`segment-${seg.segmentIndex}`}
              className={cn(
                'm-0 rounded-btn border-l-3 p-1.5 indent-6 font-serif text-xs leading-relaxed text-text-muted transition duration-150 hover:bg-slate-100/50 hover:text-text',
                isHighlighted
                  ? 'border-primary bg-primary/10'
                  : 'border-transparent',
              )}
              data-segment-index={seg.segmentIndex}
            >
              {seg.text}
            </p>
          );
        })}
      </div>
    </div>
  );
}
