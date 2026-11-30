import { useRef, useEffect } from 'react';

import type { ConversationMessage } from '../lib/types';
import { AssistantAnswerCard } from './chat/AssistantAnswerCard';
import { ChatBubble } from './chat/ChatBubble';
import { ChatComposer } from './chat/ChatComposer';
import { ChatPanelShell } from './chat/ChatPanelShell';
import { ChatQuickActions } from './chat/ChatQuickActions';
import { Button } from './ui';

type ConversationPanelProps = {
  messages: ConversationMessage[];
  onSendMessage: (message: string) => Promise<void>;
  streamingTurn?: {
    turnId: string;
    userMessage: ConversationMessage;
    assistantMessage: ConversationMessage & {
      answerStatus?: 'completed' | 'partial' | 'failed' | 'loading';
    };
    statusLabel: string;
  } | null;
  onStopGenerating?: () => void;
  onSaveAssistantMessage?: (messageId: string) => Promise<void>;
  savingAssistantMessageId?: string | null;
  isSendingMessage: boolean;
  isConversationUnavailable?: boolean;
  suggestedPrompts?: string[];
  suggestedPromptsLoading?: boolean;
};

export function ConversationPanel({
  messages,
  onSendMessage,
  streamingTurn,
  onStopGenerating,
  onSaveAssistantMessage,
  savingAssistantMessageId,
  isSendingMessage,
  isConversationUnavailable = false,
  suggestedPrompts = [],
  suggestedPromptsLoading = false,
}: ConversationPanelProps) {
  const threadEndRef = useRef<HTMLDivElement>(null);
  const hasThread = messages.length > 0 || Boolean(streamingTurn);

  useEffect(() => {
    if (threadEndRef.current && typeof threadEndRef.current.scrollIntoView === 'function') {
      threadEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, streamingTurn, isSendingMessage]);

  async function handleSend(message: string) {
    await onSendMessage(message);
  }

  async function handleSuggestedPrompt(message: string) {
    if (isSendingMessage) return;
    await onSendMessage(message);
  }

  return (
    <div className="h-full flex flex-col min-h-0 overflow-hidden">
      <ChatPanelShell
        eyebrow="学习对话"
        title="AI 学习向导"
      >
        <div className="flex-1 flex flex-col gap-4 overflow-y-auto px-6 py-4 min-h-[150px]" role="log" aria-live="polite">
          {!hasThread ? (
            <div className="m-auto flex max-w-[360px] flex-col items-center gap-4 text-center text-xs text-slate-500">
              <div className="space-y-1">
                <p className="m-0 text-sm font-bold text-text">从当前学习节点开始提问</p>
                <p className="m-0 leading-relaxed">优先围绕知识卡片、易错点和练习前准备追问。</p>
              </div>
              <ChatQuickActions
                label={suggestedPromptsLoading ? "正在生成推荐提问" : "推荐提问"}
                prompts={suggestedPrompts}
                disabled={isSendingMessage || isConversationUnavailable}
                variant="empty"
                onSelect={(prompt) => {
                  void handleSuggestedPrompt(prompt);
                }}
              />
            </div>
          ) : (
            <>
              {messages.map((msg) =>
                msg.role === 'assistant' ? (
                  <AssistantAnswerCard
                    key={msg.id}
                    content={msg.content}
                    sourceLabel="参考资源"
                    answerStatus={msg.status === 'stopped' ? 'partial' : msg.status === 'failed' ? 'failed' : undefined}
                    finishReasonLabel={msg.finishReason === 'user_stopped' ? '用户主动停止' : undefined}
                    footerAction={
                      msg.status === 'completed' && onSaveAssistantMessage ? (
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          className="px-2.5 py-1 text-[11px]"
                          disabled={savingAssistantMessageId === msg.id}
                          onClick={() => {
                            void onSaveAssistantMessage(msg.id);
                          }}
                        >
                          {savingAssistantMessageId === msg.id ? '保存中...' : '保存为补充讲解卡'}
                        </Button>
                      ) : undefined
                    }
                  />
                ) : (
                  <ChatBubble key={msg.id} role="user">
                    {msg.content}
                  </ChatBubble>
                ),
              )}
              {streamingTurn ? (
                <>
                  <ChatBubble key={streamingTurn.userMessage.id} role="user">
                    {streamingTurn.userMessage.content}
                  </ChatBubble>
                  <AssistantAnswerCard
                    key={streamingTurn.assistantMessage.id}
                    answerStatus={streamingTurn.assistantMessage.answerStatus ?? 'loading'}
                    statusLabel={streamingTurn.statusLabel}
                    finishReasonLabel={
                      streamingTurn.assistantMessage.finishReason === 'user_stopped'
                        ? '用户主动停止'
                        : undefined
                    }
                    content={
                      streamingTurn.assistantMessage.content ||
                      '正在结合当前学习节点和学习包资源生成回答...'
                    }
                  />
                </>
              ) : null}
            </>
          )}
          {isSendingMessage && !streamingTurn ? (
            <AssistantAnswerCard
              answerStatus="loading"
              statusLabel="组织回答中"
              content="正在结合当前学习节点和学习包资源生成回答..."
            />
          ) : null}
          <div ref={threadEndRef} />
        </div>

        {hasThread ? (
          <ChatQuickActions
            label={suggestedPromptsLoading ? "正在生成快捷追问" : "快捷追问"}
            prompts={suggestedPrompts}
            disabled={isSendingMessage || isConversationUnavailable}
            onSelect={(prompt) => {
              void handleSuggestedPrompt(prompt);
            }}
          />
        ) : null}

        <ChatComposer
          onSubmit={handleSend}
          placeholder="输入与当前学习节点相关的问题..."
          disabled={isSendingMessage || isConversationUnavailable}
          onStop={streamingTurn ? onStopGenerating : undefined}
          submitLabel="发送"
          submittingLabel="发送中"
          isSubmitting={isSendingMessage}
        />
      </ChatPanelShell>
    </div>
  );
}
