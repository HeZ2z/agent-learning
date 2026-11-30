import { useState } from 'react';

import type {
  LearningResourceItem,
  TaskView,
} from '../lib/types';
import {
  fetchCodeLabSubmission,
  fetchTask,
  submitCodeLabSubmission,
} from '../lib/api/learning';
import {
  createInitialCodeLabState,
  delay,
  isTerminalTask,
  resourceTypeLabels,
  type CodeLabState,
  ResultList,
  SourceRefs,
} from './ResourceHelpers';
import { Button, StatusMessage, eyebrowClass } from './ui';

type CodeLabResourceProps = {
  onRefreshWorkspace: () => Promise<void>;
  resource: LearningResourceItem;
  sessionId: string;
};

export function CodeLabResource({
  onRefreshWorkspace,
  resource,
  sessionId,
}: CodeLabResourceProps) {
  const [codeLabState, setCodeLabState] = useState<CodeLabState>(() =>
    createInitialCodeLabState(),
  );

  async function loadTaskResult(taskId: string, acceptedSubmissionId: string) {
    let latestTask: TaskView | null = null;

    for (let attempt = 0; attempt < 12; attempt += 1) {
      const taskResult = await fetchTask(taskId);

      if (taskResult.error !== null) {
        return {
          task: latestTask,
          result: null,
          errorText: taskResult.error.message,
        };
      }

      latestTask = taskResult.data;
      setCodeLabState((currentState) => ({
        ...currentState,
        task: latestTask,
      }));

      if (isTerminalTask(latestTask)) {
        const submissionId =
          latestTask.result?.submissionId ?? acceptedSubmissionId;

        const submissionResult = await fetchCodeLabSubmission(submissionId);

        return {
          task: latestTask,
          result: submissionResult.data,
          errorText: submissionResult.error?.message ?? null,
        };
      }

      await delay(300);
    }

    return {
      task: latestTask,
      result: null,
      errorText: '任务仍在处理中，请稍后重新提交或刷新。',
    };
  }

  async function handleSubmit() {
    setCodeLabState((currentState) => ({
      ...currentState,
      isSubmitting: true,
      task: null,
      result: null,
      errorText: null,
    }));

    const acceptedResult = await submitCodeLabSubmission(sessionId, {
      resourceItemId: resource.resourceItemId,
      rawCode: codeLabState.rawCode,
    });

    if (acceptedResult.error !== null) {
      setCodeLabState((currentState) => ({
        ...currentState,
        isSubmitting: false,
        errorText: acceptedResult.error.message,
      }));
      return;
    }

    setCodeLabState((currentState) => ({
      ...currentState,
      task: {
        taskId: acceptedResult.data.taskId,
        kind: 'code_lab_submission',
        status: acceptedResult.data.status,
        stage: 'queued',
        message: '判题任务已创建。',
        result: {
          submissionId: acceptedResult.data.submissionId,
        },
      },
    }));

    const finalState = await loadTaskResult(
      acceptedResult.data.taskId,
      acceptedResult.data.submissionId,
    );

    let errorText = finalState.errorText;

    if (finalState.result !== null) {
      try {
        await onRefreshWorkspace();
      } catch (error) {
        errorText = error instanceof Error ? error.message : '刷新工作台失败';
      }
    }

    setCodeLabState((currentState) => ({
      ...currentState,
      isSubmitting: false,
      task: finalState.task,
      result: finalState.result,
      errorText,
    }));
  }

  return (
    <article className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      <div className="space-y-2">
        <p className={eyebrowClass}>
          {resourceTypeLabels[resource.type] ?? resource.type}
        </p>
        <h3 className="text-lg font-semibold text-slate-950">{resource.title}</h3>
      </div>
      {resource.summary ? (
        <p className="mt-3 text-sm leading-6 text-slate-600">{resource.summary}</p>
      ) : null}
      {resource.prompt ? (
        <p className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm leading-6 text-slate-700">
          {resource.prompt}
        </p>
      ) : null}
      {resource.functionSignature ? (
        <pre className="mt-4 overflow-x-auto rounded-lg bg-slate-950 p-3 text-sm text-slate-50">
          <code>{resource.functionSignature}</code>
        </pre>
      ) : null}

      <label className="mt-4 grid gap-2 text-sm font-semibold text-slate-900">
        <span>提交代码</span>
        <textarea
          className="min-h-44 w-full resize-y rounded-lg border border-slate-300 p-3 font-mono text-[0.95rem] leading-6 text-slate-900 focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20"
          value={codeLabState.rawCode}
          rows={8}
          onChange={(event) => {
            setCodeLabState((currentState) => ({
              ...currentState,
              rawCode: event.target.value,
            }));
          }}
        />
      </label>

      <Button
        className="mt-4"
        disabled={codeLabState.isSubmitting || codeLabState.rawCode.trim() === ''}
        type="button"
        onClick={() => {
          void handleSubmit();
        }}
      >
        {codeLabState.isSubmitting ? '正在判题...' : '提交 code lab'}
      </Button>

      {codeLabState.task ? (
        <div className="mt-4 grid gap-1 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700" aria-live="polite">
          <p className="m-0">任务状态：{codeLabState.task.status}</p>
          <p className="m-0">阶段：{codeLabState.task.stage}</p>
          <p className="m-0">{codeLabState.task.message}</p>
        </div>
      ) : null}

      {codeLabState.errorText ? (
        <StatusMessage className="mt-4" tone="danger">
          {codeLabState.errorText}
        </StatusMessage>
      ) : null}

      {codeLabState.result ? (
        <div className="mt-4 grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
          <h4 className="m-0 text-base font-semibold text-slate-950">判题结果</h4>
          <dl className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">状态</dt>
              <dd className="mt-1 text-sm font-medium text-slate-900">{codeLabState.result.status}</dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">是否通过</dt>
              <dd className="mt-1 text-sm font-medium text-slate-900">
                {codeLabState.result.passed === null
                  ? '判题服务故障'
                  : codeLabState.result.passed
                    ? '通过'
                    : '未通过'}
              </dd>
            </div>
          </dl>
          {codeLabState.result.failedCases.length > 0 ? (
            <ResultList
              label="失败用例"
              items={codeLabState.result.failedCases}
            />
          ) : null}
          {codeLabState.result.errorModeTags.length > 0 ? (
            <ResultList
              label="错误模式标签"
              items={codeLabState.result.errorModeTags}
            />
          ) : null}
          {codeLabState.result.styleHints.length > 0 ? (
            <ResultList
              label="风格提示"
              items={codeLabState.result.styleHints}
            />
          ) : null}
          {codeLabState.result.judgeError ? (
            <StatusMessage className="mt-4" tone="danger">
              判题错误：{codeLabState.result.judgeError}
            </StatusMessage>
          ) : null}
          <SourceRefs sourceRefs={codeLabState.result.sourceRefs} />
        </div>
      ) : null}

      <SourceRefs sourceRefs={resource.sourceRefs} />
    </article>
  );
}
