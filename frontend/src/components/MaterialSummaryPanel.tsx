import { useState, useCallback } from 'react';

import { generateMaterialSummary } from '../lib/api/learning';
import { MarkdownText } from './MarkdownText';
import { Button } from './ui';

type MaterialSummaryPanelProps = {
  sessionId: string;
  summary: string;
  summaryStatus: string;
  summaryProvider: string | null;
  onRefresh: () => void;
};

const summaryStatusLabels: Record<string, string> = {
  not_generated: '尚未生成',
  ready: '摘要已就绪',
  generating: '生成中',
};

export function MaterialSummaryPanel({
  sessionId,
  summary,
  summaryStatus,
  summaryProvider,
  onRefresh,
}: MaterialSummaryPanelProps) {
  const [isGenerating, setIsGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleGenerate = useCallback(async () => {
    setIsGenerating(true);
    setError(null);

    const result = await generateMaterialSummary(sessionId);

    if (result.error) {
      setError(result.error.message);
    } else {
      onRefresh();
    }

    setIsGenerating(false);
  }, [sessionId, onRefresh]);

  return (
    <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm shrink-0 flex flex-col gap-2.5">
      <div className="flex justify-between items-center gap-3">
        <h4 className="m-0 text-sm font-bold text-text">摘要</h4>
        <span className="text-[10px] text-text-muted font-semibold">
          {summaryStatusLabels[summaryStatus] ?? summaryStatus}
        </span>
      </div>

      {summaryStatus === 'ready' && summary ? (
        <div className="text-xs text-text-muted leading-relaxed bg-slate-50/50 p-2.5 border border-slate-100 rounded-card max-h-[160px] overflow-y-auto">
          <MarkdownText text={summary} />
        </div>
      ) : null}


      {summaryStatus === 'not_generated' ? (
        <div>
          <Button
            className="min-h-[26px] px-2.5 py-1 text-[10px]"
            disabled={isGenerating}
            size="sm"
            variant="secondary"
            type="button"
            onClick={() => {
              void handleGenerate();
            }}
          >
            {isGenerating ? '正在生成...' : '生成摘要'}
          </Button>
        </div>
      ) : null}

      {summaryProvider ? (
        <p className="text-[9px] text-slate-400 m-0 mt-0.5 font-medium">
          来源：{summaryProvider === 'llm' ? '智能生成' : summaryProvider === 'rule_fallback' ? '规则摘要' : summaryProvider}
        </p>
      ) : null}

      {error ? (
        <p aria-live="polite" className="p-3 border border-red-200 bg-red-50 text-red-600 rounded text-xs font-medium m-0 shrink-0">
          {error}
        </p>
      ) : null}
    </div>
  );
}
