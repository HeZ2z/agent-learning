import { useState, useCallback, useEffect } from 'react';

import { confirmBackflowSignal, getBackflowSignals } from '../lib/api/learning';
import type { BackflowSignalCandidate } from '../lib/types';
import { Button } from './ui';

type BackflowSignalPanelProps = {
  sessionId: string;
  candidateSignalCount: number;
  onRefresh: () => void;
};

export function BackflowSignalPanel({
  sessionId,
  candidateSignalCount,
  onRefresh,
}: BackflowSignalPanelProps) {
  const [expanded, setExpanded] = useState(false);
  const [candidates, setCandidates] = useState<BackflowSignalCandidate[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);

  const fetchCandidates = useCallback(async () => {
    if (!expanded || candidateSignalCount === 0) return;

    setLoading(true);
    setError(null);

    const result = await getBackflowSignals(sessionId);
    if (result.data) {
      setCandidates(result.data.candidates);
    } else {
      setError(result.error?.message ?? '获取回流信号失败');
    }

    setLoading(false);
  }, [sessionId, expanded, candidateSignalCount]);

  useEffect(() => {
    if (expanded) {
      void fetchCandidates();
    }
  }, [expanded, fetchCandidates, candidateSignalCount]);

  const handleToggle = useCallback(() => {
    setExpanded((prev) => !prev);
  }, []);

  const handleConfirm = useCallback(
    async (signalId: string) => {
      setConfirmingId(signalId);
      const result = await confirmBackflowSignal(sessionId, signalId);

      if (result.data) {
        setCandidates((prev) => prev.filter((c) => c.signalId !== signalId));
        onRefresh();
      }
      setConfirmingId(null);
    },
    [sessionId, onRefresh],
  );

  return (
    <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm shrink-0 flex flex-col gap-2.5">
      <div className="flex justify-between items-center gap-3">
        <h4 className="m-0 text-sm font-bold text-text">回流信号</h4>
        {candidateSignalCount > 0 ? (
          <button
            className="text-[9px] font-bold px-2 py-0.5 rounded-pill bg-amber-500 text-white cursor-pointer hover:bg-amber-600 transition"
            type="button"
            onClick={handleToggle}
            aria-expanded={expanded}
          >
            {candidateSignalCount} 个候选
          </button>
        ) : (
          <span className="text-[9px] font-normal px-2 py-0.5 rounded-pill bg-slate-100 text-slate-400 select-none">
            暂无候选
          </span>
        )}
      </div>

      {candidateSignalCount === 0 ? (
        <p className="m-0 text-xs text-text-muted leading-relaxed">
          研读问答产生可确认的薄弱信号后，会在这里回流到学生画像。
        </p>
      ) : expanded ? (
        <div className="flex flex-col gap-2.5">
          {loading ? (
            <p className="m-0 text-xs text-slate-400">加载中...</p>
          ) : error ? (
            <p aria-live="polite" className="p-3 border border-red-200 bg-red-50 text-red-600 rounded text-xs font-medium m-0 shrink-0">
              {error}
            </p>
          ) : candidates.length === 0 ? (
            <p className="m-0 text-xs text-text-muted leading-relaxed">暂无可确认的回流信号</p>
          ) : (
            candidates.map((candidate) => (
              <div key={candidate.signalId} className="p-3 bg-slate-50/50 border border-slate-100 rounded-card flex flex-col gap-2">
                <span className="inline-flex text-[9px] font-bold uppercase tracking-wider text-primary">
                  {candidate.signalType}
                </span>
                <p className="m-0 text-[11px] text-text-muted leading-relaxed font-medium">
                  {candidate.reasonText}
                </p>
                {candidate.confirmable ? (
                  <div className="flex justify-end mt-1">
                    <Button
                      className="min-h-[26px] px-2.5 py-1 text-[10px]"
                      disabled={confirmingId === candidate.signalId}
                      size="sm"
                      variant="secondary"
                      type="button"
                      onClick={() => {
                        void handleConfirm(candidate.signalId);
                      }}
                    >
                      {confirmingId === candidate.signalId ? '确认中...' : '确认'}
                    </Button>
                  </div>
                ) : null}
              </div>
            ))
          )}
        </div>
      ) : null}
    </div>
  );
}
