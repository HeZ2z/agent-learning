import type {
  CodeLabSubmissionResult,
  LearningResourceItem,
  SourceRef,
  TaskView,
} from '../lib/types';

export interface CodeLabState {
  rawCode: string;
  isSubmitting: boolean;
  task: TaskView | null;
  result: CodeLabSubmissionResult | null;
  errorText: string | null;
}

export const defaultCodeLabBody = `result = []

def dfs(node):
    if node is None:
        return
    result.append(node.val)
    dfs(node.left)
    dfs(node.right)

dfs(root)
return result`;

export const resourceTypeLabels: Record<LearningResourceItem['type'], string> = {
  personalized_note: '个性化提示',
  knowledge_card: '知识卡片',
  practice_quiz: '练习小测',
  code_lab: 'Code lab',
  code_case: '代码案例',
  mistake_analysis: '错题卡点解析',
};

export function formatSourceRef(sourceRef: SourceRef) {
  if (typeof sourceRef === 'string') {
    return sourceRef;
  }
  return sourceRef.title ?? sourceRef.label ?? sourceRef.url ?? '未命名来源';
}

export function delay(ms: number) {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

export function isTerminalTask(task: TaskView) {
  const status = task.status.toLowerCase();
  return (
    Boolean(task.result?.submissionId) ||
    status.includes('success') ||
    status.includes('complete') ||
    status.includes('failed') ||
    status.includes('error')
  );
}

export function createInitialCodeLabState(): CodeLabState {
  return {
    rawCode: defaultCodeLabBody,
    isSubmitting: false,
    task: null,
    result: null,
    errorText: null,
  };
}

export function SourceRefs({ sourceRefs }: { sourceRefs: SourceRef[] }) {
  if (sourceRefs.length === 0) {
    return null;
  }

  return (
    <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">来源</p>
      <ul className="mt-2 space-y-1 text-sm text-slate-600">
        {sourceRefs.map((sourceRef, index) => (
          <li key={`${formatSourceRef(sourceRef)}-${index}`}>
            {formatSourceRef(sourceRef)}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ResultList({
  label,
  items,
}: {
  label: string;
  items: string[];
}) {
  return (
    <section className="space-y-2" aria-label={label}>
      <h5 className="text-sm font-semibold text-slate-900">{label}</h5>
      <ul className="space-y-1 text-sm text-slate-700">
        {items.map((item) => (
          <li className="rounded-md bg-slate-50 px-3 py-2" key={item}>
            {item}
          </li>
        ))}
      </ul>
    </section>
  );
}
