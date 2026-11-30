import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { DiagnosisPage } from './DiagnosisPage';
import type { DiagnosisQuestionItem, LearningSessionView } from '../lib/types';

vi.mock('../lib/api/learning', () => {
  return {
    fetchDiagnosisQuestions: vi.fn(),
    submitDiagnosis: vi.fn(),
  };
});

import { fetchDiagnosisQuestions, submitDiagnosis } from '../lib/api/learning';

const mockQuestions: DiagnosisQuestionItem[] = [
  {
    questionId: 'q1',
    module: 'data-structure',
    knowledgePointId: 'kp1',
    questionType: 'single_choice',
    prompt: '关于单链表，以下说法正确的是？',
    difficulty: 'easy',
    options: [
      { value: 'A', label: '可以随机访问任意元素' },
      { value: 'B', label: '插入/删除操作不需要移动元素' },
    ],
    tags: [],
  },
  {
    questionId: 'q2',
    module: 'data-structure',
    knowledgePointId: 'kp2',
    questionType: 'single_choice',
    prompt: '栈和队列的主要区别是？',
    difficulty: 'medium',
    options: [
      { value: 'A', label: '逻辑结构不同' },
      { value: 'B', label: '物理存储方式不同' },
      { value: 'C', label: '插入和删除的规则不同' },
    ],
    tags: [],
  },
];

const mockSession: LearningSessionView = {
  sessionId: 'session-123',
  studentId: 'student-123',
  state: 'diagnosis',
  currentProfileId: null,
  currentLearningPathId: null,
  currentLearningPack: null,
  profilingProvider: 'rule_based',
};

describe('DiagnosisPage Component', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('should render loading state initially', async () => {
    vi.mocked(fetchDiagnosisQuestions).mockReturnValue(new Promise(() => {}));

    render(
      <DiagnosisPage
        learningSession={mockSession}
        onSessionUpdated={() => {}}
      />
    );

    expect(screen.getByText('正在加载诊断题目...')).toBeInTheDocument();
  });

  it('should render questions and allow selection and navigation', async () => {
    vi.mocked(fetchDiagnosisQuestions).mockResolvedValue({
      data: { questions: mockQuestions },
      error: null,
    });

    const onSessionUpdated = vi.fn();

    render(
      <DiagnosisPage
        learningSession={mockSession}
        onSessionUpdated={onSessionUpdated}
      />
    );

    // Wait for the first question to load
    await waitFor(() => {
      expect(screen.getByText('关于单链表，以下说法正确的是？')).toBeInTheDocument();
    });

    // Check header info
    expect(screen.getByText('第 1 / 2 题 — 请完成以下单选题。')).toBeInTheDocument();

    // Upper navigation dots: 1 and 2
    const dot1 = screen.getByRole('button', { name: '第 1 题（当前）（未作答）' });
    const dot2 = screen.getByRole('button', { name: '第 2 题（未作答）' });
    expect(dot1).toBeInTheDocument();
    expect(dot2).toBeInTheDocument();

    // Select option A for question 1
    const optionA = screen.getByText('可以随机访问任意元素');
    fireEvent.click(optionA);

    // Wait and verify the button aria-label updates
    await waitFor(() => {
      expect(screen.getByRole('button', { name: '第 1 题（当前）（已作答）' })).toBeInTheDocument();
    });

    // Click "Next" (下一题)
    const nextButton = screen.getByRole('button', { name: '下一题' });
    fireEvent.click(nextButton);

    // Now on question 2
    await waitFor(() => {
      expect(screen.getByText('栈和队列的主要区别是？')).toBeInTheDocument();
    });
    expect(screen.getByText('中等')).toBeInTheDocument(); // difficulty tag

    // Since we're on last question (2/2) and q2 is unanswered, submit should be disabled, and it should show alert text
    const submitButton = screen.getByRole('button', { name: '提交诊断' });
    expect(submitButton).toBeDisabled();
    expect(screen.getByText('还有 1 道题未作答，请返回补答。')).toBeInTheDocument();

    // Answer question 2
    const optionC = screen.getByText('插入和删除的规则不同');
    fireEvent.click(optionC);

    // Now submit button should be enabled, and alert text should disappear
    await waitFor(() => {
      expect(submitButton).toBeEnabled();
    });
    expect(screen.queryByText('还有 1 道题未作答，请返回补答。')).not.toBeInTheDocument();

    // Submit the form
    vi.mocked(submitDiagnosis).mockResolvedValue({
      data: {
        diagnosisSubmissionId: 'sub-123',
        newProfileId: 'profile-123',
        score: 80,
        session: { ...mockSession, state: 'path_planning' },
      },
      error: null,
    });

    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(submitDiagnosis).toHaveBeenCalledWith('session-123', {
        answers: { q1: 'A', q2: 'C' },
      });
      expect(onSessionUpdated).toHaveBeenCalledWith({
        ...mockSession,
        state: 'path_planning',
      });
    });
  });
});
