import { useState } from 'react';

import {
  fetchCodeLabSubmission,
  fetchTask,
  submitCodeLabSubmission,
} from '../lib/api/learning';
import type { CodeLabSubmissionResult, TaskView } from '../lib/types';

function isTerminalTask(task: TaskView): boolean {
  const status = task.status.toLowerCase();
  return (
    Boolean(task.result?.submissionId) ||
    status.includes('success') ||
    status.includes('complete') ||
    status.includes('failed') ||
    status.includes('error')
  );
}

async function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export interface UseCodeLabSubmissionReturn {
  rawCode: string;
  isSubmitting: boolean;
  task: TaskView | null;
  result: CodeLabSubmissionResult | null;
  errorText: string | null;
  setRawCode: (code: string) => void;
  handleSubmit: (
    sessionId: string,
    resourceItemId: string,
    onWorkspaceRefresh?: () => Promise<void>,
  ) => Promise<void>;
}

type InternalState = {
  rawCode: string;
  isSubmitting: boolean;
  task: TaskView | null;
  result: CodeLabSubmissionResult | null;
  errorText: string | null;
};

const initialState = (): InternalState => ({
  rawCode: '',
  isSubmitting: false,
  task: null,
  result: null,
  errorText: null,
});

export function useCodeLabSubmission(): UseCodeLabSubmissionReturn {
  const [state, setState] = useState<InternalState>(initialState);

  function setRawCode(code: string) {
    setState((s) => ({ ...s, rawCode: code }));
  }

  async function handleSubmit(
    sessionId: string,
    resourceItemId: string,
    onWorkspaceRefresh?: () => Promise<void>,
  ) {
    setState((s) => ({
      ...s,
      isSubmitting: true,
      task: null,
      result: null,
      errorText: null,
    }));

    const accepted = await submitCodeLabSubmission(sessionId, {
      resourceItemId,
      rawCode: state.rawCode,
    });

    if (accepted.error !== null) {
      setState((s) => ({
        ...s,
        isSubmitting: false,
        errorText: accepted.error.message,
      }));
      return;
    }

    setState((s) => ({
      ...s,
      task: {
        taskId: accepted.data.taskId,
        kind: 'code_lab_submission',
        status: accepted.data.status,
        stage: 'queued',
        message: '判题任务已创建。',
        result: { submissionId: accepted.data.submissionId },
      },
    }));

    // Poll up to 12 times (300ms each = 3.6s max)
    let latestTask: TaskView | null = null;
    let finalResult: CodeLabSubmissionResult | null = null;
    let finalError: string | null = null;

    for (let attempt = 0; attempt < 12; attempt += 1) {
      const taskResult = await fetchTask(accepted.data.taskId);
      if (taskResult.error !== null) {
        finalError = taskResult.error.message;
        break;
      }

      latestTask = taskResult.data;
      setState((s) => ({ ...s, task: latestTask }));

      if (isTerminalTask(latestTask)) {
        const submissionId = latestTask.result?.submissionId ?? accepted.data.submissionId;
        const submissionResult = await fetchCodeLabSubmission(submissionId);
        finalResult = submissionResult.data;
        finalError = submissionResult.error?.message ?? null;
        break;
      }

      await delay(300);
    }

    if (finalResult === null && finalError === null) {
      finalError = '任务仍在处理中，请稍后重新提交或刷新。';
    }

    // Refresh workspace if callback provided
    if (onWorkspaceRefresh) {
      try {
        await onWorkspaceRefresh();
      } catch (err) {
        if (!finalError) {
          finalError = err instanceof Error ? err.message : '刷新工作台失败';
        }
      }
    }

    setState((s) => ({
      ...s,
      isSubmitting: false,
      task: latestTask,
      result: finalResult,
      errorText: finalError,
    }));
  }

  return {
    rawCode: state.rawCode,
    isSubmitting: state.isSubmitting,
    task: state.task,
    result: state.result,
    errorText: state.errorText,
    setRawCode,
    handleSubmit,
  };
}
