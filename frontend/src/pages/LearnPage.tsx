import { EmptyState } from '../components/EmptyState';
import { LearningWorkspace } from '../components/LearningWorkspace';
import {
  eyebrowClass,
  learningPageClass,
  pageClass,
  pageLeadClass,
} from '../components/ui';
import { profilingProviderLabels, sessionStateLabels } from '../lib/labels';
import type { LearningSessionView } from '../lib/types';

type LearnPageProps = {
  learningSession: LearningSessionView | null;
  onSessionUpdated: (learningSession: LearningSessionView) => void;
};

export function LearnPage({
  learningSession,
  onSessionUpdated,
}: LearnPageProps) {
  if (!learningSession) {
    return (
      <section className={pageClass}>
        <div className={pageLeadClass}>
          <p className={eyebrowClass}>学习页</p>
          <h2 className="m-0 text-xl font-bold text-text">学习页</h2>
        </div>
        <EmptyState
          label="尚未创建学习会话"
          title="尚未创建学习会话"
          description="请先在起始页创建演示学习会话，再进入当前学习包。"
        />
      </section>
    );
  }

  return (
    <section className={learningPageClass}>
      <div className="grid gap-4 border-b border-slate-200 px-6 py-4 sm:grid-cols-[1fr_auto] sm:items-start">
        <div>
          <p className={eyebrowClass}>学习页</p>
          <h2 className="m-0 text-xl font-bold text-text">学习页</h2>
        </div>
        <dl className="grid gap-3 text-sm sm:grid-cols-2" aria-label="当前学习会话">
          <div className="rounded bg-slate-50 px-3 py-2">
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">状态</dt>
            <dd className="mt-1 font-medium text-slate-900">
              {sessionStateLabels[learningSession.state] ?? learningSession.state}
            </dd>
          </div>
          <div className="rounded bg-slate-50 px-3 py-2">
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">画像来源</dt>
            <dd className="mt-1 font-medium text-slate-900">
              {learningSession.profilingProvider
                ? profilingProviderLabels[learningSession.profilingProvider]
                : '暂无'}
            </dd>
          </div>
        </dl>
      </div>

      <LearningWorkspace
        learningSession={learningSession}
        onSessionUpdated={onSessionUpdated}
      />

      <details className="tech-info">
        <summary>技术信息</summary>
        <dl>
          <dt>会话 ID</dt>
          <dd>{learningSession.sessionId}</dd>
          <dt>状态码</dt>
          <dd>{learningSession.state}</dd>
        </dl>
      </details>
    </section>
  );
}
