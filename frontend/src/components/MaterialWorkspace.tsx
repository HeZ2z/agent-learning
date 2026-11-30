import type { ReactNode } from 'react';

import type { MaterialSessionView } from '../lib/types';
import { BackflowSignalPanel } from './BackflowSignalPanel';
import { MaterialContentPanel } from './MaterialContentPanel';
import { MaterialQuestionPanel } from './MaterialQuestionPanel';
import { MaterialSummaryPanel } from './MaterialSummaryPanel';
import { SkeletonCard } from './Skeleton';
import { useCitation } from './chat/useCitation';

type MaterialWorkspaceProps = {
  sessionView: MaterialSessionView | null;
  loading: boolean;
  error: string | null;
  sessionId: string | null;
  onClose: () => void;
  onRefresh: () => void;
};

type WorkspacePlaceholderProps = {
  label: string;
  title: string;
  description: string;
};

const resourceStudioItems = [
  '研读提纲',
  '闪卡',
  '自测题',
  '思维导图',
  '薄弱点清单',
  '讲解稿',
];

function WorkspacePlaceholder({
  label,
  title,
  description,
}: WorkspacePlaceholderProps) {
  return (
    <div className="p-8 border border-slate-200 rounded-card bg-surface flex flex-col items-center justify-center gap-4 text-center h-full">
      <div>
        <p className="eyebrow m-0 text-xs text-text-muted mb-1">{label}</p>
        <h3 className="m-0 text-sm font-bold text-text leading-snug mb-2">{title}</h3>
        <p className="m-0 text-xs text-text-muted leading-relaxed">{description}</p>
      </div>
    </div>
  );
}

function ResourceStudioPanel() {
  return (
    <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm shrink-0 flex flex-col gap-2.5">
      <div>
        <p className="eyebrow m-0 text-xs text-text-muted">资源生成</p>
        <h4 className="m-0 text-sm font-bold text-text leading-snug">研读资源</h4>
      </div>
      <div className="grid grid-cols-3 gap-1.5 bg-slate-50/50 p-2 border border-slate-100 rounded-card">
        {resourceStudioItems.map((resource) => (
          <button
            key={resource}
            className="flex flex-col items-center justify-center py-2 px-1 rounded border border-slate-200/60 bg-white/70 text-[10px] font-semibold text-slate-400 opacity-60 text-center select-none cursor-not-allowed"
            disabled
            type="button"
          >
            <span>{resource}</span>
            <span className="text-[8px] text-slate-400/80 font-normal">待上线</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function WorkspaceShell({
  center,
  right,
}: {
  center: ReactNode;
  right: ReactNode;
}) {
  return (
    <>
      <div className="h-full flex flex-col min-h-0 overflow-hidden">{center}</div>
      <aside className="flex flex-col gap-2.5 h-full overflow-y-auto pr-1 min-h-0">{right}</aside>
    </>
  );
}

export function MaterialWorkspace({
  sessionView,
  loading,
  error,
  sessionId,
  onClose,
  onRefresh,
}: MaterialWorkspaceProps) {
  const activeMaterialId = sessionView?.activeMaterial?.materialId ?? null;

  const {
    highlightedSegmentIndex,
    clearHighlight,
    handleCitationClick,
  } = useCitation({ activeMaterialId });

  if (loading) {
    return (
      <WorkspaceShell
        center={
          <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm h-full overflow-hidden flex flex-col gap-2.5">
            <SkeletonCard />
          </div>
        }
        right={
          <>
            <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm flex flex-col gap-2.5">
              <SkeletonCard />
            </div>
            <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm flex flex-col gap-2.5">
              <SkeletonCard />
            </div>
          </>
        }
      />
    );
  }

  if (error) {
    return (
      <WorkspaceShell
        center={
          <WorkspacePlaceholder
            label="加载失败"
            title="加载资料研读空间失败"
            description={error}
          />
        }
        right={
          <>
            <ResourceStudioPanel />
            <BackflowSignalPanel
              sessionId={sessionId ?? ''}
              candidateSignalCount={0}
              onRefresh={onRefresh}
            />
          </>
        }
      />
    );
  }

  if (!sessionId) {
    return (
      <WorkspaceShell
        center={
          <WorkspacePlaceholder
            label="需要学习会话"
            title="需要学习会话"
            description="请先在起始页创建一个学习会话，再使用资料研读功能。"
          />
        }
        right={
          <>
            <ResourceStudioPanel />
            <BackflowSignalPanel
              sessionId=""
              candidateSignalCount={0}
              onRefresh={onRefresh}
            />
          </>
        }
      />
    );
  }

  if (!sessionView) {
    return (
      <WorkspaceShell
        center={
          <WorkspacePlaceholder
            label="数据缺失"
            title="无法加载资料研读空间"
            description="获取资料研读空间数据失败。"
          />
        }
        right={
          <>
            <ResourceStudioPanel />
            <BackflowSignalPanel
              sessionId={sessionId}
              candidateSignalCount={0}
              onRefresh={onRefresh}
            />
          </>
        }
      />
    );
  }

  if (sessionView.status === 'no_active_material') {
    return (
      <WorkspaceShell
        center={
          <WorkspacePlaceholder
            label="未激活材料"
            title="选择一份材料开始研读"
            description="从材料库激活材料后，这里会打开问答、摘要和回流信号工作区。"
          />
        }
        right={
          <>
            <ResourceStudioPanel />
            <BackflowSignalPanel
              sessionId={sessionId}
              candidateSignalCount={0}
              onRefresh={onRefresh}
            />
          </>
        }
      />
    );
  }

  const activeMaterial = sessionView.activeMaterial;

  if (!activeMaterial) {
    return (
      <WorkspaceShell
        center={
          <WorkspacePlaceholder
            label="未激活材料"
            title="选择一份材料开始研读"
            description="从材料库激活材料后，这里会打开问答、摘要和回流信号工作区。"
          />
        }
        right={
          <>
            <ResourceStudioPanel />
            <BackflowSignalPanel
              sessionId={sessionId}
              candidateSignalCount={0}
              onRefresh={onRefresh}
            />
          </>
        }
      />
    );
  }

  return (
    <WorkspaceShell
      center={
        <MaterialQuestionPanel
          sessionId={sessionId}
          qaWindow={sessionView.qaWindow}
          onRefresh={onRefresh}
          onClose={onClose}
          materialTitle={activeMaterial.title}
          onCitationClick={handleCitationClick}
        />
      }
      right={
        <>
          <MaterialContentPanel
            title={activeMaterial.title}
            segments={sessionView.segments}
            highlightedSegmentIndex={highlightedSegmentIndex}
            onHighlightClear={clearHighlight}
          />

          <ResourceStudioPanel />
          <MaterialSummaryPanel
            sessionId={sessionId}
            summary={activeMaterial.summary}
            summaryStatus={activeMaterial.summaryStatus}
            summaryProvider={activeMaterial.summaryProvider}
            onRefresh={onRefresh}
          />

          <BackflowSignalPanel
            sessionId={sessionId}
            candidateSignalCount={sessionView.candidateSignalCount}
            onRefresh={onRefresh}
          />
        </>
      }
    />
  );
}
