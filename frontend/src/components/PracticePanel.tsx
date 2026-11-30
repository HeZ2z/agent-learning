import type { LearningResourceItem } from '../lib/types';
import { CodeLabResource } from './CodeLabResource';
import { EmptyState } from './EmptyState';
import { eyebrowClass } from './ui';

type PracticePanelProps = {
  isLearningCompleted: boolean;
  onRefreshWorkspace: () => Promise<void>;
  resources: LearningResourceItem[];
  sessionId: string;
};

export function PracticePanel({
  isLearningCompleted,
  onRefreshWorkspace,
  resources,
  sessionId,
}: PracticePanelProps) {
  const codeLabs = resources.filter((resource) => resource.type === 'code_lab');

  if (!isLearningCompleted) {
    return null;
  }

  return (
    <section className="col-start-2 col-end-[-1] grid min-w-0 gap-2.5 max-lg:col-start-1" aria-label="代码实操练习">
      <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-sm">
        <p className={eyebrowClass}>练习</p>
        <h3 className="m-0 text-base font-semibold text-slate-950">代码实操</h3>
      </div>
      {codeLabs.length === 0 ? (
        <EmptyState
          label="暂无代码练习"
          title="暂无代码练习"
          description="当前学习包没有 code lab 练习。"
        />
      ) : (
        <div className="grid gap-2.5">
          {codeLabs.map((resource) => (
            <CodeLabResource
              key={resource.resourceItemId}
              onRefreshWorkspace={onRefreshWorkspace}
              resource={resource}
              sessionId={sessionId}
            />
          ))}
        </div>
      )}
    </section>
  );
}
