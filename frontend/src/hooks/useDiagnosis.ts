import { useCallback, useEffect, useState } from 'react';

import { fetchDiagnosisQuestions, submitDiagnosis } from '../lib/api/learning';
import type {
  DiagnosisQuestionItem,
  DiagnosisSubmissionResponse,
  LearningSessionView,
} from '../lib/types';

type PageState =
  | { status: 'loading' }
  | { status: 'ready'; questions: DiagnosisQuestionItem[] }
  | { status: 'error'; errorText: string };

export interface UseDiagnosisReturn {
  pageState: PageState;
  answers: Record<string, string>;
  isSubmitting: boolean;
  errorText: string | null;
  setAnswer: (questionId: string, value: string) => void;
  handleSubmit: (sessionId: string, onSuccess: (session: LearningSessionView) => void) => Promise<void>;
}

export function useDiagnosis(sessionId: string): UseDiagnosisReturn {
  const [pageState, setPageState] = useState<PageState>({ status: 'loading' });
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();

    async function loadQuestions() {
      const result = await fetchDiagnosisQuestions(sessionId, {
        signal: controller.signal,
      });

      if (controller.signal.aborted) return;

      if (result.error !== null) {
        setPageState({ status: 'error', errorText: result.error.message });
        return;
      }

      if (result.data === null || result.data.questions.length === 0) {
        setPageState({ status: 'error', errorText: '当前模块暂无诊断题目。' });
        return;
      }

      setPageState({ status: 'ready', questions: result.data.questions });
    }

    void loadQuestions();
    return () => controller.abort();
  }, [sessionId]);

  const setAnswer = useCallback((questionId: string, value: string) => {
    setAnswers((current) => ({ ...current, [questionId]: value }));
  }, []);

  async function handleSubmit(
    sessionId: string,
    onSuccess: (session: LearningSessionView) => void,
  ) {
    setIsSubmitting(true);
    setErrorText(null);

    const result = await submitDiagnosis(sessionId, { answers });

    if (result.error !== null) {
      setErrorText(result.error.message);
      setIsSubmitting(false);
      return;
    }

    setIsSubmitting(false);
    const data: DiagnosisSubmissionResponse = result.data;
    onSuccess(data.session);
  }

  return {
    pageState,
    answers,
    isSubmitting,
    errorText,
    setAnswer,
    handleSubmit,
  };
}
