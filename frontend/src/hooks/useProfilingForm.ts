import { useState } from 'react';

import { submitProfiling } from '../lib/api/learning';
import type { LearningSessionView, ProfilingSubmissionRequest } from '../lib/types';

export const MAIN_PATH_MODULE_OPTIONS = [
  { value: 'tree_binary_tree', label: '树与二叉树', available: true },
  { value: 'linear_list', label: '线性表', available: false },
  { value: 'stack_queue', label: '栈与队列', available: false },
  { value: 'string', label: '字符串', available: false },
  { value: 'sorting', label: '排序', available: false },
] as const;

export const STUCK_POINT_TYPE_OPTIONS = [
  { value: 'code_implementation', label: '代码实现困难' },
  { value: 'recursion_understanding', label: '递归理解困难' },
  { value: 'step_derivation', label: '步骤推导困难' },
] as const;

export const RESOURCE_TYPE_OPTIONS = [
  { value: 'knowledge_card', label: '知识结构卡' },
  { value: 'code_lab', label: '代码实操案例' },
  { value: 'personalized_note', label: '个性化讲义' },
  { value: 'practice_quiz', label: '练习题' },
] as const;

export const PACE_OPTIONS = [
  { value: 'relaxed', label: '轻松' },
  { value: 'normal', label: '正常' },
  { value: 'intensive', label: '集中' },
] as const;

export const EXPLANATION_STYLE_OPTIONS = [
  { value: 'step_by_step', label: '逐步推导' },
  { value: 'concept_first', label: '概念先行' },
  { value: 'example_driven', label: '实例驱动' },
] as const;

type SubmitState = {
  isSubmitting: boolean;
  errorText: string | null;
};

export interface UseProfilingFormReturn {
  weakModules: string[];
  comfortableModules: string[];
  stuckPointTypes: string[];
  preferredResourceTypes: string[];
  pace: string;
  explanationStyle: string;
  dailyMinutes: number | null;
  notes: string;
  isSubmitting: boolean;
  errorText: string | null;
  setWeakModules: React.Dispatch<React.SetStateAction<string[]>>;
  setComfortableModules: React.Dispatch<React.SetStateAction<string[]>>;
  setStuckPointTypes: React.Dispatch<React.SetStateAction<string[]>>;
  setPreferredResourceTypes: React.Dispatch<React.SetStateAction<string[]>>;
  setPace: React.Dispatch<React.SetStateAction<string>>;
  setExplanationStyle: React.Dispatch<React.SetStateAction<string>>;
  setDailyMinutes: React.Dispatch<React.SetStateAction<number | null>>;
  setNotes: React.Dispatch<React.SetStateAction<string>>;
  handleSubmit: (sessionId: string, onSuccess: (session: LearningSessionView) => void) => Promise<void>;
}

export function useProfilingForm(): UseProfilingFormReturn {
  const [weakModules, setWeakModules] = useState<string[]>(['tree_binary_tree']);
  const [comfortableModules, setComfortableModules] = useState<string[]>([]);
  const [stuckPointTypes, setStuckPointTypes] = useState<string[]>(['code_implementation']);
  const [preferredResourceTypes, setPreferredResourceTypes] = useState<string[]>(['knowledge_card', 'code_lab']);
  const [pace, setPace] = useState<string>('normal');
  const [explanationStyle, setExplanationStyle] = useState<string>('step_by_step');
  const [dailyMinutes, setDailyMinutes] = useState<number | null>(45);
  const [notes, setNotes] = useState<string>('');
  const [submitState, setSubmitState] = useState<SubmitState>({
    isSubmitting: false,
    errorText: null,
  });

  async function handleSubmit(
    sessionId: string,
    onSuccess: (session: LearningSessionView) => void,
  ) {
    setSubmitState({ isSubmitting: true, errorText: null });

    const body: ProfilingSubmissionRequest = {
      goal: {
        exam: '408',
        targetStage: 'data_structure_review',
        targetDate: null,
      },
      selfAssessment: {
        weakModules,
        comfortableModules,
        stuckPointTypes,
      },
      preferences: {
        preferredResourceTypes,
        pace,
        explanationStyle,
      },
      constraints: {
        dailyMinutes,
      },
      notes,
    };

    const result = await submitProfiling(sessionId, body);

    if (result.error !== null) {
      setSubmitState({
        isSubmitting: false,
        errorText: result.error.message ?? '建档提交失败。',
      });
      return;
    }

    setSubmitState({ isSubmitting: false, errorText: null });
    onSuccess(result.data.session);
  }

  return {
    weakModules,
    comfortableModules,
    stuckPointTypes,
    preferredResourceTypes,
    pace,
    explanationStyle,
    dailyMinutes,
    notes,
    isSubmitting: submitState.isSubmitting,
    errorText: submitState.errorText,
    setWeakModules,
    setComfortableModules,
    setStuckPointTypes,
    setPreferredResourceTypes,
    setPace,
    setExplanationStyle,
    setDailyMinutes,
    setNotes,
    handleSubmit,
  };
}
