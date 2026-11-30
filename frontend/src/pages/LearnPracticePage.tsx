import { useEffect, useState } from 'react';

import { EmptyState } from '../components/EmptyState';
import { ResultList, SourceRefs } from '../components/ResourceHelpers';
import { useCodeLabSubmission } from '../hooks/useCodeLabSubmission';
import { useWorkspace } from '../hooks/useWorkspace';
import type {
  CodeLabPracticeView,
  FeedbackStateView,
  LearningSessionView,
} from '../lib/types';
import { NodeFeedbackModal } from '../components/NodeFeedbackModal';
import {
  Button,
  StatusMessage,
  learningPageClass,
  pageCopyClass,
  pagePanelClass,
} from '../components/ui';

type Props = {
  learningSession: LearningSessionView | null;
  onSessionUpdated: (session: LearningSessionView) => void;
};

export function LearnPracticePage({ learningSession, onSessionUpdated }: Props) {
  const sessionId = learningSession?.sessionId ?? '';
  const { workspace, isLoading, loadError, refresh } = useWorkspace(sessionId);
  const codeLab = useCodeLabSubmission();
  const [showFeedbackModal, setShowFeedbackModal] = useState(false);

  // Guard: redirect if learning has not been completed yet
  useEffect(() => {
    if (workspace?.actionState.canCompleteLearning) {
      window.location.hash = '#/learn';
    }
  }, [workspace]);

  // Sync workspace session to parent
  useEffect(() => {
    if (workspace) {
      onSessionUpdated(workspace.session);
    }
  }, [workspace, onSessionUpdated]);

  async function handleFeedbackCompleted() {
    setShowFeedbackModal(false);
    await refresh();
    window.location.hash = '#/path';
  }

  // ── Render ──

  if (!learningSession) {
    return (
      <EmptyState
        title="没有学习会话"
        description="请先从起始页创建学习会话。"
        label="创建学习会话"
      />
    );
  }

  if (isLoading) {
    return (
      <div className={learningPageClass}>
        <p className={pageCopyClass}>正在加载代码实操...</p>
      </div>
    );
  }

  if (loadError) {
    return (
      <EmptyState
        title="加载练习失败"
        description={loadError}
        label="返回学习页"
      />
    );
  }

  if (!workspace) {
    return (
      <div className={learningPageClass}>
        <EmptyState
          title="暂无练习数据"
          description="无法加载工作台数据。"
          label="返回学习页"
        />
      </div>
    );
  }

  const practicePanel = workspace.practicePanel;
  const feedbackState: FeedbackStateView | null = workspace.feedbackState;

  if (workspace.actionState.canCompleteLearning) {
    return (
      <div className={learningPageClass}>
        <p className={pageCopyClass}>请先完成学习再进入练习。</p>
      </div>
    );
  }

  if (!practicePanel || practicePanel.codeLabs.length === 0) {
    return (
      <div className={learningPageClass}>
        <EmptyState
          title="暂无代码实操"
          description="当前学习包中没有代码实操资源。"
          label="返回学习页"
        />
      </div>
    );
  }

  const codeLabPractice: CodeLabPracticeView = practicePanel.codeLabs[0];

  return (
    <div className={learningPageClass}>
      <header className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <a href="#/learn" className="back-link">
          ← 返回学习页
        </a>
        <h2 className="text-2xl font-semibold text-slate-950">代码实操</h2>
      </header>

      <section className={pagePanelClass}>
        <div className="grid gap-3">
          <h3 className="m-0 text-lg font-semibold text-slate-950">{codeLabPractice.title}</h3>
          {codeLabPractice.prompt ? (
            <p className="m-0 text-sm leading-6 text-slate-600">{codeLabPractice.prompt}</p>
          ) : null}
          {codeLabPractice.functionSignature ? (
            <pre className="overflow-x-auto rounded-lg bg-slate-950 p-3 text-sm text-slate-50">
              <code>{codeLabPractice.functionSignature}</code>
            </pre>
          ) : null}
          <SourceRefs sourceRefs={codeLabPractice.sourceRefs} />
        </div>

        <label className="grid gap-2 text-sm font-semibold text-slate-900">
          <span>提交代码</span>
          <textarea
            className="min-h-44 w-full resize-y rounded-lg border border-slate-300 p-3 font-mono text-[0.95rem] leading-6 text-slate-900 focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20"
            value={codeLab.rawCode}
            rows={12}
            onChange={(e) => codeLab.setRawCode(e.target.value)}
          />
        </label>

        <Button
          className="mt-4"
          disabled={codeLab.isSubmitting || codeLab.rawCode.trim() === ''}
          type="button"
          onClick={() => {
            void codeLab.handleSubmit(
              learningSession.sessionId,
              codeLabPractice.resourceItemId,
              refresh,
            );
          }}
        >
          {codeLab.isSubmitting ? '正在判题...' : '提交 code lab'}
        </Button>

        {codeLab.task && !codeLab.result ? (
          <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700" aria-live="polite">
            <p className="m-0"><span className="pulse-dot" aria-hidden="true" />判题进行中 — {codeLab.task.stage}</p>
          </div>
        ) : null}

        {codeLab.errorText ? (
          <StatusMessage className="mt-4" tone="danger">
            {codeLab.errorText}
          </StatusMessage>
        ) : null}

        {codeLab.result ? (
          <div className="mt-4 grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <h4 className="m-0 text-base font-semibold text-slate-950">判题结果</h4>
            <dl className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">状态</dt>
                <dd className="mt-1 text-sm font-medium text-slate-900">{codeLab.result.status}</dd>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">是否通过</dt>
                <dd className="mt-1 text-sm font-medium text-slate-900">
                  {codeLab.result.passed === null
                    ? '判题服务故障'
                    : codeLab.result.passed
                      ? '通过'
                      : '未通过'}
                </dd>
              </div>
            </dl>
            {codeLab.result.failedCases.length > 0 ? (
              <ResultList label="失败用例" items={codeLab.result.failedCases} />
            ) : null}
            {codeLab.result.errorModeTags.length > 0 ? (
              <ResultList label="错误模式标签" items={codeLab.result.errorModeTags} />
            ) : null}
            {codeLab.result.styleHints.length > 0 ? (
              <ResultList label="风格提示" items={codeLab.result.styleHints} />
            ) : null}
            {codeLab.result.judgeError ? (
              <StatusMessage className="mt-4" tone="danger">
                判题错误：{codeLab.result.judgeError}
              </StatusMessage>
            ) : null}
            <SourceRefs sourceRefs={codeLab.result.sourceRefs} />
          </div>
        ) : null}
      </section>

      {feedbackState?.canOpenFeedback ? (
        <footer className="flex justify-end">
          <Button
            type="button"
            onClick={() => {
              setShowFeedbackModal(true);
            }}
          >
            提交节点反馈
          </Button>
        </footer>
      ) : null}

      {showFeedbackModal && feedbackState && learningSession ? (
        <NodeFeedbackModal
          feedbackState={feedbackState}
          learningSession={learningSession}
          onCompleted={() => {
            void handleFeedbackCompleted();
          }}
          onClose={() => {
            setShowFeedbackModal(false);
          }}
        />
      ) : null}
    </div>
  );
}
