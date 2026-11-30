import { CircleAlert, CircleCheck, LoaderCircle } from 'lucide-react';
import type { ReactNode } from 'react';

import { MarkdownText } from '../MarkdownText';
import { CitationFootnotes, type CitationTarget } from './InlineCitations';
import { cn } from '../../lib/cn';

type AssistantAnswerCardProps = {
  content?: string;
  children?: ReactNode;
  statusLabel?: string;
  answerStatus?: 'completed' | 'partial' | 'failed' | 'loading';
  finishReasonLabel?: string;
  sourceLabel?: string;
  sourceRefs?: string[];
  onCitationClick?: (target: CitationTarget) => void;
  footerAction?: ReactNode;
};

function statusTone(answerStatus: AssistantAnswerCardProps['answerStatus']) {
  if (answerStatus === 'failed') return 'border-danger/20 bg-danger-soft text-danger';
  if (answerStatus === 'partial') return 'border-amber-200 bg-amber-50 text-amber-700';
  if (answerStatus === 'loading') return 'border-primary/20 bg-primary/5 text-primary';
  return 'border-teal-200 bg-teal-50 text-teal-700';
}

function StatusIcon({ answerStatus }: { answerStatus: AssistantAnswerCardProps['answerStatus'] }) {
  if (answerStatus === 'failed') return <CircleAlert className="h-3.5 w-3.5" aria-hidden="true" />;
  if (answerStatus === 'loading') return <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />;
  return <CircleCheck className="h-3.5 w-3.5" aria-hidden="true" />;
}

export function AssistantAnswerCard({
  content,
  children,
  statusLabel,
  answerStatus = 'completed',
  finishReasonLabel,
  sourceLabel,
  sourceRefs = [],
  onCitationClick,
  footerAction,
}: AssistantAnswerCardProps) {
  const showSources = sourceRefs.length > 0 && onCitationClick;
  const showStatus = statusLabel || finishReasonLabel || answerStatus !== 'completed';

  return (
    <div className="flex w-full justify-start">
      <article className="w-full max-w-[92%] rounded border border-slate-200 bg-white">
        {showStatus ? (
          <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-3.5 py-2.5">
            <span
              className={cn(
                'inline-flex items-center gap-1.5 rounded-full border px-2 py-1 text-[11px] font-semibold',
                statusTone(answerStatus),
              )}
            >
              <StatusIcon answerStatus={answerStatus} />
              {statusLabel ?? (answerStatus === 'loading' ? '生成回答中' : '回答完成')}
            </span>
            {finishReasonLabel ? (
              <span className="text-[11px] font-semibold text-slate-500">{finishReasonLabel}</span>
            ) : null}
          </div>
        ) : null}

        <div className="px-4 py-3.5 text-sm leading-relaxed text-text">
          {content !== undefined ? <MarkdownText text={content} /> : children}
        </div>

        {showSources ? (
          <div className="border-t border-slate-100 px-4 py-3">
            {sourceLabel ? (
              <p className="m-0 mb-2 text-[11px] font-bold uppercase tracking-wide text-slate-500">
                {sourceLabel}
              </p>
            ) : null}
            <CitationFootnotes sourceRefs={sourceRefs} onCitationClick={onCitationClick} />
          </div>
        ) : null}
        {footerAction ? (
          <div className="border-t border-slate-100 px-4 py-2.5 flex justify-end">
            {footerAction}
          </div>
        ) : null}
      </article>
    </div>
  );
}
