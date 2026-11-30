import { useState, useCallback, useRef, useEffect } from 'react';

import { askMaterialQuestion, fetchMaterialSuggestedPrompts } from '../lib/api/learning';
import type { MaterialQAItem } from '../lib/types';
import { AssistantAnswerCard } from './chat/AssistantAnswerCard';
import { ChatBubble } from './chat/ChatBubble';
import { ChatComposer } from './chat/ChatComposer';
import { ChatPanelShell } from './chat/ChatPanelShell';
import { ChatQuickActions } from './chat/ChatQuickActions';
import type { CitationTarget } from './chat/InlineCitations';
import { Button, StatusMessage } from './ui';

type MaterialQuestionPanelProps = {
  sessionId: string;
  qaWindow: { total: number; recent: MaterialQAItem[] };
  onRefresh: () => void;
  onClose: () => void;
  materialTitle: string;
  onCitationClick?: (target: CitationTarget) => void;
};

function renderAnswerText(answerStatus: string, answer: string): string {
  if (answerStatus === 'answered' && answer) return answer;
  if (answer === '') return '当前材料中没有足够依据回答这个问题。';
  return answer;
}

function answerStatusLabel(answerStatus: string): string | undefined {
  if (answerStatus === 'answered') return undefined;
  if (answerStatus === 'insufficient_source') return '来源不足';
  if (answerStatus === 'question_too_broad') return '问题过宽';
  if (answerStatus === 'material_too_short') return '材料不足';
  return '未形成完整回答';
}

export function MaterialQuestionPanel({
  sessionId,
  qaWindow,
  onRefresh,
  onClose,
  materialTitle,
  onCitationClick,
}: MaterialQuestionPanelProps) {
  const [isAsking, setIsAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [suggestedQuestions, setSuggestedQuestions] = useState<string[]>([]);
  const [suggestedQuestionsLoading, setSuggestedQuestionsLoading] = useState(false);
  const threadEndRef = useRef<HTMLDivElement>(null);

  function handleCitation(target: CitationTarget) {
    onCitationClick?.(target);
  }

  const recentItems = qaWindow.recent;

  useEffect(() => {
    if (threadEndRef.current && typeof threadEndRef.current.scrollIntoView === 'function') {
      threadEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [recentItems, isAsking]);

  useEffect(() => {
    let cancelled = false;
    setSuggestedQuestionsLoading(true);
    void fetchMaterialSuggestedPrompts(sessionId).then((result) => {
      if (cancelled) return;
      setSuggestedQuestions(result.data?.prompts ?? []);
      setSuggestedQuestionsLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [recentItems.length, sessionId]);

  const handleAsk = useCallback(async (message: string) => {
    const trimmed = message.trim();
    if (!trimmed) return;

    setIsAsking(true);
    setError(null);

    const result = await askMaterialQuestion(sessionId, { question: trimmed });

    if (result.error) {
      setError(result.error.message);
    } else {
      onRefresh();
    }

    setIsAsking(false);
  }, [sessionId, onRefresh]);

  return (
    <ChatPanelShell
      eyebrow="材料对话"
      title="AI 研读助手"
      subtitle={materialTitle}
      actions={
        <Button
          type="button"
          className="min-h-7 px-2.5 py-1 text-[11px]"
          size="sm"
          variant="secondary"
          onClick={onClose}
        >
          关闭材料
        </Button>
      }
    >
      <div className="flex-1 flex flex-col gap-4 overflow-y-auto p-4.5 min-h-[150px] bg-slate-50/20" role="log" aria-live="polite">
        {recentItems.length === 0 ? (
          <div className="m-auto flex max-w-[360px] flex-col items-center gap-4 text-center text-xs text-slate-500">
            <div className="space-y-1">
              <p className="m-0 text-sm font-bold text-text">围绕当前材料开始研读</p>
              <p className="m-0 leading-relaxed">回答会优先绑定当前材料片段；材料依据可点击定位。</p>
            </div>
            <ChatQuickActions
              label={suggestedQuestionsLoading ? "正在生成推荐提问" : "推荐提问"}
              prompts={suggestedQuestions}
              disabled={isAsking}
              variant="empty"
              onSelect={(suggestion) => void handleAsk(suggestion)}
            />
          </div>
        ) : (
          recentItems.map((item, i) => (
            <div key={i} className="flex flex-col gap-3.5">
              <ChatBubble role="user">{item.question}</ChatBubble>
              <AssistantAnswerCard
                content={renderAnswerText(item.answerStatus, item.answer)}
                statusLabel={answerStatusLabel(item.answerStatus)}
                answerStatus={item.answerStatus === 'answered' ? 'completed' : 'failed'}
                sourceLabel="材料依据"
                sourceRefs={item.sourceRefs}
                onCitationClick={(target: CitationTarget) => {
                  handleCitation(target);
                }}
              />
            </div>
          ))

        )}
        {isAsking ? (
          <AssistantAnswerCard
            answerStatus="loading"
            statusLabel="检索材料中"
            content="正在从当前材料中检索依据并组织回答..."
          />
        ) : null}
        <div ref={threadEndRef} />
      </div>

      {recentItems.length > 0 ? (
        <ChatQuickActions
          label={suggestedQuestionsLoading ? "正在生成快捷追问" : "快捷追问"}
          prompts={suggestedQuestions}
          disabled={isAsking}
          onSelect={(suggestion) => void handleAsk(suggestion)}
        />
      ) : null}

      {error ? (
        <StatusMessage className="shrink-0 rounded-none border-x-0 border-b-0" tone="danger">
          {error}
        </StatusMessage>
      ) : null}

      <ChatComposer
        onSubmit={handleAsk}
        placeholder="输入与当前材料相关的问题..."
        disabled={isAsking}
        submitLabel="提问"
        submittingLabel="提问中"
        isSubmitting={isAsking}
      />
    </ChatPanelShell>
  );
}
