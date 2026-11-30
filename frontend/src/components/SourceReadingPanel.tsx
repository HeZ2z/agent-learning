"use client";

import { useState, useEffect, useRef } from "react";
import type { StudioCitation, ResourceStudioView } from "../lib/types";
import { Button, eyebrowClass } from "./ui";

interface SourceReadingPanelProps {
  sessionId: string;
  nodeId: string;
  studioView: ResourceStudioView | null;
  activeCitation: StudioCitation | null;
  onClearCitation: () => void;
}

export function SourceReadingPanel({
  studioView,
  activeCitation,
  onClearCitation,
}: SourceReadingPanelProps) {
  const [segments, setSegments] = useState<
    Array<{
      sourceId: string;
      segmentId: string;
      label: string;
      text: string;
    }> | null
  >(null);
  const [viewMode, setViewMode] = useState<"reference" | "none">("none");
  const segmentRefs = useRef<Record<string, HTMLDivElement | null>>({});

  // When a citation is clicked, switch to reference view and highlight
  useEffect(() => {
    if (activeCitation) {
      setViewMode("reference");
      // Scroll to the segment after render
      setTimeout(() => {
        const el = segmentRefs.current[activeCitation.locator.segmentId];
        if (el) {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }, 100);
    }
  }, [activeCitation]);

  // Load source segments from all studio items' citations
  useEffect(() => {
    if (!studioView) return;
    const allSegments: typeof segments = [];
    const seen = new Set<string>();
    for (const item of studioView.items) {
      if (item.currentVersion?.citations) {
        for (const c of item.currentVersion.citations) {
          const key = c.locator.segmentId;
          if (!seen.has(key)) {
            seen.add(key);
            allSegments.push({
              sourceId: c.locator.sourceId,
              segmentId: c.locator.segmentId,
              label: c.label,
              text: c.snippet,
            });
          }
        }
      }
    }
    // Fallback: inject the activeCitation's own segment when it belongs
    // to a historical version whose citations are not present in
    // any item.currentVersion.citations.
    if (activeCitation && !seen.has(activeCitation.locator.segmentId)) {
      allSegments.push({
        sourceId: activeCitation.locator.sourceId,
        segmentId: activeCitation.locator.segmentId,
        label: activeCitation.label,
        text: activeCitation.snippet,
      });
    }
    setSegments(allSegments.length > 0 ? allSegments : null);
  }, [studioView, activeCitation]);

  if (viewMode === "none") {
    return (
      <div className="h-full flex flex-col min-h-0 overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-200 shrink-0">
          <p className={`${eyebrowClass} text-xs`}>来源阅读</p>
          <h3 className="m-0 text-sm font-bold text-text leading-snug">参考原文</h3>
        </div>
        <div className="flex-1 flex flex-col items-center justify-center p-6 text-center text-xs text-slate-400 gap-1.5">
          <p className="m-0 font-bold text-slate-500">等待引用定位</p>
          <p className="m-0 text-[11px]">点击右侧资源中的引用标注后，这里会滚动到对应片段。</p>
        </div>
      </div>
    );
  }

  if (!segments || segments.length === 0) {
    return (
      <div className="h-full flex flex-col min-h-0 overflow-hidden">
        <div className="px-6 py-4 flex justify-between items-center gap-3 shrink-0">
          <h4 className="m-0 text-sm font-bold text-text">参考原文</h4>
          <Button
            onClick={() => {
              setViewMode("none");
              onClearCitation();
            }}
            className="min-h-[26px] px-2.5 py-1 text-[10px]"
            size="sm"
            variant="secondary"
            type="button"
          >
            关闭
          </Button>
        </div>
        <div className="px-6 py-4">
          <p className="m-0 text-xs text-text-muted">暂无来源内容</p>
        </div>
      </div>
    );
  }

  // Check if a snippet matches the segment text for highlighting
  function isHighlighted(segmentText: string): boolean {
    if (!activeCitation) return false;
    // Normalize whitespace for matching
    const normSnippet = activeCitation.snippet.replace(/\s+/g, " ").trim();
    const normText = segmentText.replace(/\s+/g, " ").trim();
    return normText.includes(normSnippet);
  }

  return (
    <div className="h-full flex flex-col min-h-0 overflow-hidden">
      <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between gap-3 shrink-0">
        <div>
          <p className={`${eyebrowClass} text-xs`}>来源阅读</p>
          <h4 className="m-0 text-sm font-bold text-text">参考原文</h4>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-[10px] text-text-muted font-semibold">{segments.length} 段</span>
          <Button
            onClick={() => {
              setViewMode("none");
              onClearCitation();
            }}
            className="min-h-[26px] px-2.5 py-1 text-[10px]"
            size="sm"
            type="button"
            variant="secondary"
          >
            关闭
          </Button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto min-h-0">
        {segments.map(
          (seg: {
            sourceId: string;
            segmentId: string;
            label: string;
            text: string;
          }) => {
            const highlighted = isHighlighted(seg.text);
            return (
              <div
                key={seg.segmentId}
                ref={(el: HTMLDivElement | null) => {
                  segmentRefs.current[seg.segmentId] = el;
                }}
                data-source-id={seg.sourceId}
                data-segment-id={seg.segmentId}
                className={`px-6 py-4 border-b transition-colors ${
                  highlighted
                    ? "border-amber-300 bg-amber-50"
                    : "border-slate-200"
                }`}
              >
                <div className="text-[10px] font-semibold text-text-muted uppercase mb-1">
                  {seg.label}
                </div>
                <div className="text-xs text-text-muted leading-relaxed font-serif">
                  {highlighted ? (
                    <HighlightSnippet
                      text={seg.text}
                      snippet={activeCitation!.snippet}
                    />
                  ) : (
                    seg.text
                  )}
                </div>
              </div>
            );
          },
        )}
      </div>
    </div>
  );
}

// Helper: highlight the matching snippet within text
function HighlightSnippet({
  text,
  snippet,
}: {
  text: string;
  snippet: string;
}) {
  // Normalize whitespace for matching
  const normSnippet = snippet.replace(/\s+/g, " ").trim();
  const normText = text.replace(/\s+/g, " ").trim();

  const idx = normText.indexOf(normSnippet);
  if (idx === -1) {
    // Fallback: show full text without highlighting
    return <>{text}</>;
  }

  // Find the matching range in original text (handle whitespace differences)
  const before = text.substring(0, idx);
  const match = text.substring(idx, idx + normSnippet.length);
  const after = text.substring(idx + normSnippet.length);

  return (
    <>
      {before}
      <mark className="bg-amber-200 rounded px-0.5 text-text">{match}</mark>
      {after}
    </>
  );
}
