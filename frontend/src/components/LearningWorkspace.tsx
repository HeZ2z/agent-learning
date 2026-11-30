import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { MessageSquare, Target } from 'lucide-react';

import {
  buildConversationTurnEventsUrl,
  completeLearning,
  createConversationTurn,
  fetchNodeConversationSuggestedPrompts,
  stopConversationTurn,
} from '../lib/api/learning';
import {
  buildAgentRunEventsUrl,
  createResourceStudioVersion,
  fetchResourceStudio,
  isAsyncVersionCreateResponse,
} from '../lib/api/resourceStudio';
import { getAgentRun } from '../lib/api/agentRuntime';
import { generateNodeExplainQuestion } from '../lib/knowledgeStructureTemplates';
import { useNodeConversation } from '../hooks/useNodeConversation';
import { useWorkspace } from '../hooks/useWorkspace';
import type {
  ConversationMessage,
  ConversationTurnEvent,
  LearningSessionView,
  ResourceStudioView,
  StudioCitation,
  KnowledgeStructureContent,
} from '../lib/types';
import { cn } from '../lib/cn';
import { Dialog } from './Dialog';
import { ConversationPanel } from './ConversationPanel';
import { FloatingCompleteButton } from './FloatingCompleteButton';
import { EmptyState } from './EmptyState';
import { KnowledgePanel } from './KnowledgePanel';
import { ResourceStudioPanel } from './ResourceStudioPanel';
import { SourceReadingPanel } from './SourceReadingPanel';

const LazyFullscreenKnowledgeGraph = lazy(
  () => import('./KnowledgeStructureGraph'),
);

type LearningWorkspaceProps = {
  learningSession: LearningSessionView;
  onSessionUpdated: (session: LearningSessionView) => void;
  practiceHref?: string;
  routeNodeId?: string;
};

export function LearningWorkspace({
  learningSession,
  onSessionUpdated,
  practiceHref,
  routeNodeId,
}: LearningWorkspaceProps) {
  const workspaceScopeKey = routeNodeId ?? learningSession.currentLearningPack?.learningPathNodeId ?? null;
  const { workspace, isLoading, loadError, refresh } = useWorkspace(learningSession.sessionId, workspaceScopeKey);
  const [isSendingMessage, setIsSendingMessage] = useState(false);
  const [streamingTurn, setStreamingTurn] = useState<{
    turnId: string;
    userMessage: ConversationMessage;
    assistantMessage: ConversationMessage & {
      answerStatus?: 'completed' | 'partial' | 'failed' | 'loading';
    };
    statusLabel: string;
  } | null>(null);
  const [isCompletingLearning, setIsCompletingLearning] = useState(false);
  const [activeCitation, setActiveCitation] = useState<StudioCitation | null>(null);
  const [studioView, setStudioView] = useState<ResourceStudioView | null>(null);
  const [isStudioLoading, setIsStudioLoading] = useState(false);
  const [studioError, setStudioError] = useState<string | null>(null);
  const [savingAssistantMessageId, setSavingAssistantMessageId] = useState<string | null>(null);
  const [centerTab, setCenterTab] = useState<'learning_conversation' | 'special_practice'>('learning_conversation');
  const [fullscreenKnowledgeContent, setFullscreenKnowledgeContent] = useState<KnowledgeStructureContent | null>(null);
  const [suggestedPrompts, setSuggestedPrompts] = useState<string[]>([]);
  const [suggestedPromptsLoading, setSuggestedPromptsLoading] = useState(false);
  const eventSourceRef = useRef<EventSource | null>(null);
  const conversationBusyRef = useRef(false);

  const nodeId = workspace?.knowledgePanel.currentNodeId ?? routeNodeId ?? null;
  const {
    conversation,
    isLoading: isConversationLoading,
    loadError: conversationLoadError,
    refresh: refreshConversation,
  } = useNodeConversation(learningSession.sessionId, nodeId);

  const loadStudioView = useCallback(async () => {
    if (!learningSession.sessionId || !nodeId) {
      setStudioView(null);
      setStudioError(null);
      return;
    }

    setIsStudioLoading(true);
    const result = await fetchResourceStudio(learningSession.sessionId, nodeId);
    if (result.data) {
      setStudioView(result.data);
      setStudioError(null);
    } else {
      setStudioError(result.error?.message ?? '加载资源工作台失败');
    }
    setIsStudioLoading(false);
  }, [learningSession.sessionId, nodeId]);

  // Fetch resource studio view once and share it with both side panels.
  useEffect(() => {
    void loadStudioView();
  }, [loadStudioView]);

  // Sync workspace session to parent
  useEffect(() => {
    if (workspace) {
      onSessionUpdated(workspace.session);
    }
  }, [workspace, onSessionUpdated]);

  useEffect(() => {
    return () => {
      eventSourceRef.current?.close();
    };
  }, []);

  useEffect(() => {
    eventSourceRef.current?.close();
    eventSourceRef.current = null;
    conversationBusyRef.current = false;
    setFullscreenKnowledgeContent(null);
    setStreamingTurn(null);
    setIsSendingMessage(false);
    setSuggestedPrompts([]);
    setSuggestedPromptsLoading(false);
  }, [learningSession.sessionId, nodeId]);

  useEffect(() => {
    if (!learningSession.sessionId || !nodeId) {
      setSuggestedPrompts([]);
      setSuggestedPromptsLoading(false);
      return;
    }

    let cancelled = false;
    setSuggestedPromptsLoading(true);
    void fetchNodeConversationSuggestedPrompts(learningSession.sessionId, nodeId).then((result) => {
      if (cancelled) return;
      setSuggestedPrompts(result.data?.prompts ?? []);
      setSuggestedPromptsLoading(false);
    });

    return () => {
      cancelled = true;
    };
  }, [conversation?.messages.length, learningSession.sessionId, nodeId]);

  const handleSendMessage = useCallback(async (message: string) => {
    if (!workspace || !nodeId) return;
    if (conversationBusyRef.current) return;

    conversationBusyRef.current = true;
    setIsSendingMessage(true);

    const result = await createConversationTurn(learningSession.sessionId, nodeId, {
      message,
    });
    const now = new Date().toISOString();

    if (result.error) {
      setStreamingTurn({
        turnId: `failed-${Date.now()}`,
        userMessage: {
          id: `local-user-${Date.now()}`,
          role: 'user',
          content: message,
          status: 'completed',
          finishReason: null,
          sourceRefs: [],
          agentRunId: null,
          createdAt: now,
        },
        assistantMessage: {
          id: `local-assistant-${Date.now()}`,
          role: 'assistant',
          content: result.error.message,
          status: 'failed',
          finishReason: 'upstream_error',
          sourceRefs: [],
          agentRunId: null,
          createdAt: now,
          answerStatus: 'failed',
        },
        statusLabel: '发送失败',
      });
      conversationBusyRef.current = false;
      setIsSendingMessage(false);
      return;
    }

    const turn = result.data;
    setStreamingTurn({
      turnId: turn.turnId,
      userMessage: {
        id: `local-user-${turn.turnId}`,
        role: 'user',
        content: message,
        status: 'completed',
        finishReason: null,
        sourceRefs: [],
        agentRunId: null,
        createdAt: now,
      },
      assistantMessage: {
        id: `local-assistant-${turn.turnId}`,
        role: 'assistant',
        content: '',
        status: 'streaming',
        finishReason: null,
        sourceRefs: [],
        agentRunId: null,
        createdAt: now,
        answerStatus: 'loading',
      },
      statusLabel: '生成回答中',
    });

    eventSourceRef.current?.close();
    const eventSource = new EventSource(buildConversationTurnEventsUrl(turn.eventsUrl));
    eventSourceRef.current = eventSource;

    eventSource.addEventListener('turn.created', () => {
      setStreamingTurn((current) =>
        current?.turnId === turn.turnId ? { ...current, statusLabel: '思考中' } : current,
      );
    });

    eventSource.addEventListener('turn.stage', (event) => {
      const payload = parseConversationTurnEvent(event);
      setStreamingTurn((current) =>
        current?.turnId === turn.turnId
          ? { ...current, statusLabel: payload?.stage === 'answering' ? '生成回答中' : '处理中' }
          : current,
      );
    });

    eventSource.addEventListener('message.delta', (event) => {
      const payload = parseConversationTurnEvent(event);
      const delta = payload?.contentDelta ?? '';
      if (!delta) return;
      setStreamingTurn((current) =>
        current?.turnId === turn.turnId
          ? {
              ...current,
              statusLabel: '生成回答中',
              assistantMessage: {
                ...current.assistantMessage,
                content: `${current.assistantMessage.content}${delta}`,
                answerStatus: 'loading',
              },
            }
          : current,
      );
    });

    eventSource.addEventListener('turn.completed', () => {
      eventSource.close();
      if (eventSourceRef.current === eventSource) {
        eventSourceRef.current = null;
      }
      conversationBusyRef.current = false;
      void refreshConversation().finally(() => {
        setStreamingTurn(null);
        setIsSendingMessage(false);
      });
    });

    eventSource.addEventListener('turn.partial', (event) => {
      const payload = parseConversationTurnEvent(event);
      eventSource.close();
      if (eventSourceRef.current === eventSource) {
        eventSourceRef.current = null;
      }
      conversationBusyRef.current = false;
      setStreamingTurn((current) =>
        current?.turnId === turn.turnId
          ? {
              ...current,
              statusLabel: '已停止',
              assistantMessage: {
                ...current.assistantMessage,
                answerStatus: 'partial',
                finishReason: payload?.finishReason ?? 'user_stopped',
              },
            }
          : current,
      );
      void refreshConversation().finally(() => {
        setStreamingTurn(null);
        setIsSendingMessage(false);
      });
    });

    eventSource.addEventListener('turn.failed', (event) => {
      const payload = parseConversationTurnEvent(event);
      eventSource.close();
      if (eventSourceRef.current === eventSource) {
        eventSourceRef.current = null;
      }
      conversationBusyRef.current = false;
      setStreamingTurn((current) =>
        current?.turnId === turn.turnId
          ? {
              ...current,
              statusLabel: '生成失败',
              assistantMessage: {
                ...current.assistantMessage,
                content:
                  current.assistantMessage.content ||
                  ((payload as ConversationTurnEvent & { message?: string } | null)?.message ??
                    '回答生成失败，请稍后重试。'),
                answerStatus: 'failed',
                finishReason: 'upstream_error',
              },
            }
          : current,
      );
      setIsSendingMessage(false);
    });

    eventSource.onerror = () => {
      eventSource.close();
      if (eventSourceRef.current === eventSource) {
        eventSourceRef.current = null;
      }
      conversationBusyRef.current = false;
      setStreamingTurn((current) =>
        current?.turnId === turn.turnId
          ? {
              ...current,
              statusLabel: '连接中断',
              assistantMessage: {
                ...current.assistantMessage,
                content: current.assistantMessage.content || '流式连接中断，请重试。',
                answerStatus: 'failed',
                finishReason: 'upstream_error',
              },
            }
          : current,
      );
      setIsSendingMessage(false);
    };
  }, [workspace, nodeId, learningSession.sessionId, refreshConversation]);

  async function handleStopGenerating() {
    if (!streamingTurn || !nodeId) return;
    setStreamingTurn((current) =>
      current ? { ...current, statusLabel: '停止中' } : current,
    );
    const result = await stopConversationTurn(learningSession.sessionId, nodeId, streamingTurn.turnId);
    if (result.error) {
      setStreamingTurn((current) =>
        current?.turnId === streamingTurn.turnId
          ? { ...current, statusLabel: '停止失败，仍在生成' }
          : current,
      );
    }
  }

  const handleExplainNode = useCallback(
    async (node: { id: string; kind: string; label: string }) => {
      if (!workspace || !nodeId) return;
      if (conversationBusyRef.current) return;
      // Generate visible student message from template
      const message = generateNodeExplainQuestion(node.kind, node.label);
      // Close fullscreen if open
      setFullscreenKnowledgeContent(null);
      // Switch to conversation tab
      setCenterTab('learning_conversation');
      // Send the message using existing flow
      await handleSendMessage(message);
    },
    [workspace, nodeId, handleSendMessage],
  );

  const isGenerating = isSendingMessage || streamingTurn?.assistantMessage.answerStatus === 'loading';

  async function handleSaveAssistantMessage(messageId: string) {
    if (!nodeId || savingAssistantMessageId) return;
    setSavingAssistantMessageId(messageId);
    setStudioError(null);
    try {
      const result = await createResourceStudioVersion(
        learningSession.sessionId,
        nodeId,
        'concept_explanation',
        { sourceMessageId: messageId },
      );
      if (result.error) {
        setStudioError(result.error.message);
      } else if (isAsyncVersionCreateResponse(result.data)) {
        await followAgentRunAndRefreshStudio(result.data.eventsUrl);
      } else {
        await loadStudioView();
      }
    } catch (error) {
      setStudioError(error instanceof Error ? error.message : '保存补充讲解卡失败');
    } finally {
      setSavingAssistantMessageId(null);
    }
  }

  async function followAgentRunAndRefreshStudio(eventsUrl: string) {
    await new Promise<void>((resolve, reject) => {
      const eventSource = new EventSource(buildAgentRunEventsUrl(eventsUrl));
      const timeout = window.setTimeout(() => {
        eventSource.close();
        reject(new Error('补充讲解卡生成超时，请确认 Celery worker 已启动后重试'));
      }, 120000);

      let settled = false;

      const complete = () => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timeout);
        eventSource.close();
        void loadStudioView().finally(resolve);
      };
      const fail = (message: string) => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timeout);
        eventSource.close();
        reject(new Error(message));
      };
      eventSource.addEventListener('artifact_created', complete);
      eventSource.addEventListener('turn_completed', complete);
      eventSource.addEventListener('turn_failed', (event) => {
        fail(parseAgentRunEventMessage(event) ?? '补充讲解卡生成失败，可重试');
      });
      eventSource.addEventListener('turn_stopped', () => {
        fail('补充讲解卡生成已停止，可重试');
      });
      eventSource.onerror = () => {
        if (settled) return;
        eventSource.close();
        void pollAgentRunUntilTerminal(eventsUrl).then(complete, (error: Error) => {
          fail(error.message);
        });
      };
    });
  }

  async function pollAgentRunUntilTerminal(eventsUrl: string) {
    const match = eventsUrl.match(/agent-runs\/([^/]+)/);
    if (!match) {
      throw new Error('无法识别 Agent run，补充讲解卡生成状态未知');
    }

    for (let attempt = 0; attempt < 30; attempt += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 2000));
      const result = await getAgentRun(match[1]);
      if (result.error) {
        throw new Error(result.error.message);
      }
      switch (result.data.status) {
        case 'completed':
          return;
        case 'failed':
          throw new Error(result.data.failureSummary || '补充讲解卡生成失败，可重试');
        case 'cancelled':
          throw new Error('补充讲解卡生成已停止，可重试');
        case 'expired':
          throw new Error('补充讲解卡生成已过期，请重试');
      }
    }

    throw new Error('补充讲解卡仍在排队，请确认 Celery worker 已启动');
  }

  async function handleCompleteLearning() {
    if (!workspace) return;

    const pack = learningSession.currentLearningPack;
    if (!pack) return;

    setIsCompletingLearning(true);

    const result = await completeLearning(learningSession.sessionId, {
      learningPathNodeId: pack.learningPathNodeId,
    });

    if (result.error) {
      setIsCompletingLearning(false);
      return;
    }

    await refresh();
    setIsCompletingLearning(false);
    window.location.hash = practiceHref ?? '#/learn/practice';
  }

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-slate-500">
        <p className="m-0">加载学习工作台...</p>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <EmptyState
          label="加载失败"
          title="加载学习工作台失败"
          description={loadError}
        />
      </div>
    );
  }

  if (!workspace) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <EmptyState
          label="数据缺失"
          title="无法获取学习工作台数据"
          description="后端未返回学习工作台数据。"
        />
      </div>
    );
  }

  const conversationMessages: ConversationMessage[] = conversation?.messages ?? [];
  const isConversationUnavailable = isConversationLoading || Boolean(conversationLoadError);
  const canEnterPractice =
    !workspace.actionState.canCompleteLearning &&
    workspace.actionState.availablePractices.includes('code_lab') &&
    workspace.actionState.nextAction !== 'demo_loop_completed';

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      <div className="grid flex-1 grid-cols-[1.1fr_1.5fr_1.2fr] items-stretch overflow-hidden">
        {activeCitation ? (
          <SourceReadingPanel
            sessionId={learningSession.sessionId}
            nodeId={nodeId ?? ''}
            studioView={studioView}
            activeCitation={activeCitation}
            onClearCitation={() => setActiveCitation(null)}
          />
        ) : (
          <KnowledgePanel
            data={workspace.knowledgePanel}
            resources={workspace.resourcePanel.resources}
          />
        )}

        <div className="flex flex-col min-h-0 overflow-hidden">
          {/* ── 中心栏 Tab 栏 ── */}
          <div className="flex shrink-0 border-b border-slate-200" role="tablist" aria-label="学习区切换">
            <button
              role="tab"
              aria-selected={centerTab === 'learning_conversation'}
              className={cn(
                'flex items-center gap-1.5 px-6 py-3 text-xs font-semibold transition-colors border-b-2 -mb-px',
                centerTab === 'learning_conversation'
                  ? 'border-primary text-primary'
                  : 'border-transparent text-text-muted hover:text-text',
              )}
              type="button"
              onClick={() => setCenterTab('learning_conversation')}
            >
              <MessageSquare className="h-3.5 w-3.5" aria-hidden="true" />
              学习对话
            </button>
            <button
              role="tab"
              aria-selected={centerTab === 'special_practice'}
              className={cn(
                'flex items-center gap-1.5 px-6 py-3 text-xs font-semibold transition-colors border-b-2 -mb-px',
                centerTab === 'special_practice'
                  ? 'border-primary text-primary'
                  : 'border-transparent text-text-muted hover:text-text',
              )}
              type="button"
              onClick={() => setCenterTab('special_practice')}
            >
              <Target className="h-3.5 w-3.5" aria-hidden="true" />
              专项练习
            </button>
          </div>

          {/* Tab 内容 */}
          <div className="flex-1 min-h-0 overflow-hidden" role="tabpanel">
            {centerTab === 'learning_conversation' ? (
              <ConversationPanel
                messages={conversationMessages}
                onSendMessage={handleSendMessage}
                streamingTurn={streamingTurn}
                onStopGenerating={() => {
                  void handleStopGenerating();
                }}
                onSaveAssistantMessage={handleSaveAssistantMessage}
                savingAssistantMessageId={savingAssistantMessageId}
                isSendingMessage={isSendingMessage}
                isConversationUnavailable={isConversationUnavailable}
                suggestedPrompts={suggestedPrompts}
                suggestedPromptsLoading={suggestedPromptsLoading}
              />
            ) : (
              <SpecialPracticeTab
                studioView={studioView}
              />
            )}
          </div>
        </div>

        {nodeId ? (
          <ResourceStudioPanel
            sessionId={learningSession.sessionId}
            nodeId={nodeId}
            studioView={studioView}
            loading={isStudioLoading}
            error={studioError}
            onReload={loadStudioView}
            onCitationClick={(citation) => setActiveCitation(citation)}
            onExplainNode={handleExplainNode}
            isGenerating={isGenerating}
            onOpenKnowledgeFullscreen={(content) => {
              setFullscreenKnowledgeContent(content);
            }}
          />
        ) : (
          <div className="px-6 py-4 text-sm text-gray-400 flex items-center justify-center h-full">
            暂无学习节点
          </div>
        )}
      </div>

      {/* ── 悬浮主操作按钮：完成学习 / 进入练习 ── */}
      <FloatingCompleteButton
        canCompleteLearning={
          workspace.actionState.canCompleteLearning && !isCompletingLearning
        }
        onCompleteLearning={handleCompleteLearning}
        canEnterPractice={canEnterPractice}
        practiceHref={practiceHref}
        isSendingMessage={isSendingMessage}
      />

      {/* ── Fullscreen Knowledge Structure Dialog ── */}
      <Dialog
        open={Boolean(fullscreenKnowledgeContent)}
        onClose={() => setFullscreenKnowledgeContent(null)}
        title="知识结构视图"
        width="fullscreen"
      >
        {fullscreenKnowledgeContent && (
          <div className="flex-1 min-h-0" style={{ height: 'calc(95vh - 120px)' }}>
            <Suspense
              fallback={
                <div className="flex items-center justify-center h-full text-slate-400 text-sm">
                  加载图谱中...
                </div>
              }
            >
              <LazyFullscreenKnowledgeGraph
                content={fullscreenKnowledgeContent}
                mode="fullscreen"
                onExplainNode={handleExplainNode}
                isGenerating={isGenerating}
              />
            </Suspense>
          </div>
        )}
      </Dialog>
    </div>
  );
}

function parseAgentRunEventMessage(event: Event) {
  if (!(event instanceof MessageEvent)) return null;
  try {
    const payload = JSON.parse(event.data) as { message?: string };
    return payload.message ?? null;
  } catch {
    return null;
  }
}

function parseConversationTurnEvent(event: Event): ConversationTurnEvent | null {
  const messageEvent = event as MessageEvent<string>;
  try {
    return JSON.parse(messageEvent.data) as ConversationTurnEvent;
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Special Practice Tab — 专项练习
// ---------------------------------------------------------------------------

function SpecialPracticeTab({
  studioView,
}: {
  studioView: ResourceStudioView | null;
}) {
  // Find the weakness_list item and extract weakness points for display
  const weaknessItem = studioView?.items.find((i) => i.type === 'weakness_list');
  const weaknessPoints = extractWeaknessPoints(weaknessItem?.currentVersion?.content);

  return (
    <div className="h-full flex flex-col min-h-0 overflow-y-auto">
      <div className="flex-1 px-6 py-4 flex flex-col gap-4">
        {/* Header */}
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded bg-emerald-50 border border-emerald-100">
            <Target className="h-4.5 w-4.5 text-emerald-600" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <h3 className="m-0 text-sm font-bold text-text leading-snug">专项练习</h3>
            <p className="m-0 text-xs text-text-muted leading-relaxed mt-0.5">
              基于薄弱点清单匹配已审核题源，生成针对性补强练习
            </p>
          </div>
        </div>

        {/* Content */}
        {weaknessPoints.length > 0 ? (
          <div className="flex flex-col gap-3">
            <p className="m-0 text-xs text-text-muted">
              从薄弱点清单中识别 {weaknessPoints.length} 个补强方向（以下为诊断摘要，非可执行练习）：
            </p>
            {weaknessPoints.map((wp, i) => (
              <div
                key={wp.weaknessPointId ?? i}
                className="rounded border border-slate-100 bg-white p-3 flex flex-col gap-1.5"
              >
                <div className="flex items-center gap-2">
                  {wp.severity && (
                    <span
                      className={`shrink-0 text-[10px] px-1.5 py-0.5 rounded-full font-semibold ${
                        wp.severity === 'high'
                          ? 'bg-red-100 text-red-700'
                          : wp.severity === 'medium'
                            ? 'bg-amber-100 text-amber-700'
                            : 'bg-slate-100 text-slate-500'
                      }`}
                    >
                      {wp.severity === 'high' ? '高' : wp.severity === 'medium' ? '中' : '低'}
                    </span>
                  )}
                  <span className="text-xs font-bold text-text">{wp.point}</span>
                </div>
                {wp.knowledgeTags && wp.knowledgeTags.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {wp.knowledgeTags.map((tag) => (
                      <span key={tag} className="text-[9px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-600 font-mono leading-none">
                        {tag.replace(/^KB\//, '')}
                      </span>
                    ))}
                    {wp.patternTags && wp.patternTags.length > 0 && wp.patternTags.map((tag) => (
                      <span key={tag} className="text-[9px] px-1.5 py-0.5 rounded bg-violet-50 text-violet-600 font-mono leading-none">
                        {tag.replace(/^PATTERN\//, '')}
                      </span>
                    ))}
                  </div>
                )}
                {wp.suggestion && (
                  <p className="m-0 text-[11px] text-text-muted leading-relaxed">{wp.suggestion}</p>
                )}
              </div>
            ))}
            <div className="rounded border border-dashed border-slate-200 bg-slate-50/50 p-4 text-center">
              <p className="m-0 text-xs text-text-muted">
                专项练习 API 上线后，系统将根据以上薄弱点自动匹配已审核题源并生成补强练习任务。
              </p>
            </div>
          </div>
        ) : (
          <div className="flex-1 flex flex-col items-center justify-center text-center py-12">
            <div className="flex h-12 w-12 items-center justify-center rounded-lg bg-slate-100 mb-3">
              <Target className="h-6 w-6 text-slate-400" aria-hidden="true" />
            </div>
            <p className="m-0 text-sm font-bold text-text mb-1">暂无专项练习</p>
            <p className="m-0 text-xs text-text-muted leading-relaxed max-w-[280px]">
              生成薄弱点清单后，系统将基于诊断结果匹配已审核题源，生成针对性补强练习。
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Weakness point extraction helper (shared between panel hint and tab)
// ---------------------------------------------------------------------------

interface WeaknessPointData {
  weaknessPointId?: string;
  point: string;
  severity?: string;
  suggestion?: string;
  knowledgeTags?: string[];
  patternTags?: string[];
}

function extractWeaknessPoints(
  content: Record<string, unknown> | undefined,
): WeaknessPointData[] {
  if (!content) return [];
  const raw = (content.weaknessPoints ?? content.weaknesses) as
    | Array<Record<string, unknown>>
    | undefined;
  if (!raw?.length) return [];
  return raw.map((w) => ({
    weaknessPointId: (w.weaknessPointId as string | undefined) ?? undefined,
    point: (w.point as string) ?? '',
    severity: (w.severity as string | undefined) ?? undefined,
    suggestion: (w.suggestion as string | undefined) ?? undefined,
    knowledgeTags: Array.isArray(w.knowledgeTags) ? (w.knowledgeTags as string[]) : undefined,
    patternTags: Array.isArray(w.patternTags) ? (w.patternTags as string[]) : undefined,
  }));
}
