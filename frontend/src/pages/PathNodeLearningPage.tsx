import { useCallback, useEffect, useRef, useState } from 'react';

import { LearningWorkspace } from '../components/LearningWorkspace';
import {
  Button,
  StatusMessage,
  buttonVariants,
  eyebrowClass,
  pageClass,
  pageCopyClass,
  pageLeadClass,
  pagePanelClass,
} from '../components/ui';
import { cn } from '../lib/cn';
import { openPathNode } from '../lib/api/learning';
import type { LearningSessionView } from '../lib/types';

type PathNodeLearningPageProps = {
  learningSession: LearningSessionView | null;
  nodeId: string;
  onSessionUpdated: (session: LearningSessionView) => void;
};

type OpenState =
  | { status: 'idle' }
  | { status: 'opening' }
  | { status: 'opened' }
  | { status: 'error'; httpStatus: number; message: string };

export function PathNodeLearningPage({
  learningSession,
  nodeId,
  onSessionUpdated,
}: PathNodeLearningPageProps) {
  const [openState, setOpenState] = useState<OpenState>({ status: 'idle' });
  const openedKeyRef = useRef<string | null>(null);

  // The node is normally opened by PathPage before navigating here.
  // This useEffect exists as a fallback for direct URL access or page refresh.
  // The backend's open_path_node is idempotent — if already in_progress, it's a no-op.

  const tryOpen = useCallback(async () => {
    if (!learningSession) return;
    setOpenState({ status: 'opening' });
    const result = await openPathNode(learningSession.sessionId, nodeId);

    if (result.error) {
      setOpenState({
        status: 'error',
        httpStatus: result.error.status ?? 0,
        message: result.error.message,
      });
      return;
    }

    onSessionUpdated(result.data.session);
    setOpenState({ status: 'opened' });
  }, [learningSession, nodeId, onSessionUpdated]);

  useEffect(() => {
    if (!learningSession) return;

    const key = `${learningSession.sessionId}:${nodeId}`;

    // Guard against StrictMode double-call for same sessionId+nodeId combo
    if (openedKeyRef.current === key) return;
    openedKeyRef.current = key;

    tryOpen();
  }, [learningSession?.sessionId, nodeId, tryOpen, learningSession]);

  // --- Error states ---

  if (openState.status === 'error') {
    const is404 = openState.httpStatus === 404;
    const is409 = openState.httpStatus === 409;

    return (
      <section className={pageClass}>
        <div className={pageLeadClass}>
          <p className={eyebrowClass}>学习节点</p>
          <h2 className="m-0 text-xl font-bold text-text">节点学习</h2>
        </div>
        <div className={pagePanelClass}>
          <StatusMessage tone="danger">
            {is404
              ? '节点不存在'
              : is409
                ? '节点不可访问'
                : openState.message}
          </StatusMessage>
          <div className="mt-4 flex flex-wrap gap-3">
            <Button
              onClick={() => {
                openedKeyRef.current = '';
                tryOpen();
              }}
            >
              重试打开
            </Button>
            <a className={cn(buttonVariants(), 'no-underline')} href="#/path">
              返回路径页
            </a>
          </div>
        </div>
      </section>
    );
  }

  // --- No session ---

  if (!learningSession) {
    return (
      <section className={pageClass}>
        <div className={pageLeadClass}>
          <p className={eyebrowClass}>学习节点</p>
          <h2 className="m-0 text-xl font-bold text-text">节点学习</h2>
        </div>
        <div className={pagePanelClass}>
          <StatusMessage tone="danger">
            无学习会话，请先创建会话。
          </StatusMessage>
          <a className={cn(buttonVariants(), 'mt-4 no-underline')} href="#/">
            返回起始页
          </a>
        </div>
      </section>
    );
  }

  // --- Loading ---

  if (openState.status !== 'opened') {
    return (
      <section className={pageClass}>
        <div className={pageLeadClass}>
          <p className={eyebrowClass}>学习节点</p>
          <h2 className="m-0 text-xl font-bold text-text">节点学习</h2>
          <p className={pageCopyClass}>正在打开学习节点...</p>
        </div>
      </section>
    );
  }

  // --- Workspace ---

  const practiceHref = `#/path/${encodeURIComponent(nodeId)}/practice`;

  return (
    <section className={cn('h-full min-h-0 grid grid-rows-[auto_minmax(0,1fr)_auto] gap-0')}>
      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
        <div className="grid gap-1">
          <a className="w-fit text-xs font-semibold text-text-muted transition-colors hover:text-primary" href="#/path">
            ← 返回路径页
          </a>
          <div>
            <p className={`${eyebrowClass} mb-1`}>学习节点</p>
            <h2 className="m-0 text-xl font-bold text-text">节点学习</h2>
          </div>
        </div>
        <span className="border border-indigo-100 bg-indigo-50 px-2.5 py-1 text-[10px] font-bold text-indigo-600">
          进行中
        </span>
      </header>

      <LearningWorkspace
        learningSession={learningSession}
        onSessionUpdated={onSessionUpdated}
        practiceHref={practiceHref}
        routeNodeId={nodeId}
      />

      {learningSession.capabilities?.node_feedback_available ? (
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <p className={pageCopyClass}>节点反馈可选入口（待实现）</p>
        </div>
      ) : null}
    </section>
  );
}
