import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { PathNodePracticePage } from './PathNodePracticePage';

// ---------------------------------------------------------------------------
// Mock API module — preserve untouched exports, replace targeted functions
// ---------------------------------------------------------------------------
vi.mock('../lib/api/learning', async () => {
  const actual = await vi.importActual('../lib/api/learning');
  return {
    ...actual,
    getNodePractice: vi.fn(),
    postPracticeRun: vi.fn(),
    submitPractice: vi.fn(),
  };
});

import * as learningApi from '../lib/api/learning';
import type { LearningSessionView } from '../lib/types';

// ---------------------------------------------------------------------------
// Mock data
// ---------------------------------------------------------------------------

const mockPracticeView = {
  nodeId: 'node-1',
  title: '前序遍历',
  items: [
    {
      id: 'quiz_01',
      type: 'practice_quiz' as const,
      maxScore: 30,
      questions: [
        {
          questionId: 'q1',
          prompt: '二叉树前序遍历的访问顺序是？',
          options: [
            { value: 'A', label: '根-左-右' },
            { value: 'B', label: '左-根-右' },
          ],
        },
      ],
    },
    {
      id: 'lab_01',
      type: 'code_lab' as const,
      maxScore: 70,
      prompt: '实现二叉树前序遍历函数。',
      description: '给定一棵二叉树，返回前序遍历序列。',
      languageOptions: ['python'],
      starterCode: 'def preorder_traversal(root):\n    pass',
      examples: [
        {
          name: 'standard_tree',
          input: '[1, 2, 3]',
          expected: '[1, 2, 3]',
          explanation: '标准二叉树的前序遍历。',
        },
        {
          name: 'empty_tree',
          input: '[]',
          expected: '[]',
          explanation: '空树返回空列表。',
        },
      ],
      constraints: ['空树返回 []。'],
      spec: { language: 'python', functionName: 'preorder_traversal' },
    },
    {
      id: 'code_01',
      type: 'code_case' as const,
      maxScore: 60,
      stub: '',
    },
  ],
  passingScore: 60,
};

const mockRunResult = {
  runId: 'run-1',
  status: 'failed' as const,
  durationMs: 234,
  stdout: '',
  stderr: null,
  message: null,
  caseResults: [
    {
      name: 'standard_tree',
      passed: true,
      actual: '[1, 2, 3]',
      expected: '[1, 2, 3]',
      explanation: '标准二叉树的前序遍历。',
    },
    {
      name: 'empty_tree',
      passed: false,
      actual: '[]',
      expected: '[1]',
      explanation: '空树返回空列表。',
    },
  ],
};

const mockSession: LearningSessionView = {
  sessionId: 'session-1',
  studentId: 'demo',
  state: 'learning',
  currentProfileId: 'profile-1',
  currentLearningPathId: 'path-1',
  currentLearningPack: null,
  profilingProvider: null,
  pathNodes: [
    {
      id: 'node-1',
      title: '前序遍历',
      module: 'tree',
      status: 'in_progress',
      accessible: true,
      track: 'mainline',
      bestScore: null,
    },
  ],
};

// ---------------------------------------------------------------------------
// Helper — render the page with fixed test props
// ---------------------------------------------------------------------------

function renderPage() {
  return render(
    <PathNodePracticePage
      learningSession={mockSession}
      nodeId="node-1"
      onSessionUpdated={vi.fn()}
    />,
  );
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('PathNodePracticePage — code_lab UI', () => {
  beforeEach(() => {
    vi.mocked(learningApi.getNodePractice).mockResolvedValue({
      data: mockPracticeView,
      error: null,
    });
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  // -----------------------------------------------------------------------
  // Test 1 — code_lab renders prompt, description, constraints, examples,
  //          and initialises textarea with starterCode
  // -----------------------------------------------------------------------
  it('renders code_lab prompt, description, constraints, and examples', async () => {
    renderPage();

    // Wait for the practice view to load
    expect(
      await screen.findByText('实现二叉树前序遍历函数。'),
    ).toBeInTheDocument();

    // Description
    expect(
      screen.getByText('给定一棵二叉树，返回前序遍历序列。'),
    ).toBeInTheDocument();

    // Constraints
    expect(screen.getByText('空树返回 []。')).toBeInTheDocument();

    // Examples — names, inputs and expected values
    expect(screen.getByText('standard_tree')).toBeInTheDocument();
    expect(screen.getByText(/input: \[1, 2, 3\]/)).toBeInTheDocument();
    expect(screen.getByText(/expected: \[1, 2, 3\]/)).toBeInTheDocument();

    expect(screen.getByText('empty_tree')).toBeInTheDocument();
    expect(screen.getByText(/input: \[\]/)).toBeInTheDocument();
    expect(screen.getByText(/expected: \[\]/)).toBeInTheDocument();

    // Starter code as initial textarea value
    const textareas = screen.getAllByRole('textbox');
    const codeLabTextarea = textareas[0] as HTMLTextAreaElement;
    expect(codeLabTextarea.value).toBe(
      'def preorder_traversal(root):\n    pass',
    );
  });

  // -----------------------------------------------------------------------
  // Test 2 — "运行样例" button exists for code_lab but not for code_case
  // -----------------------------------------------------------------------
  it('shows "运行样例" button for code_lab but not for code_case', async () => {
    renderPage();

    await screen.findByText('实现二叉树前序遍历函数。');

    // Only the code_lab item has a "运行样例" button
    const runButtons = screen.getAllByRole('button', { name: '运行样例' });
    expect(runButtons).toHaveLength(1);
  });

  // -----------------------------------------------------------------------
  // Test 3 — clicking "运行样例" calls postPracticeRun and displays results
  // -----------------------------------------------------------------------
  it('clicking "运行样例" calls practice-runs and displays results', async () => {
    vi.mocked(learningApi.postPracticeRun).mockResolvedValue({
      data: mockRunResult,
      error: null,
    });

    renderPage();

    await screen.findByText('实现二叉树前序遍历函数。');

    // Fill in code
    const textareas = screen.getAllByRole('textbox');
    fireEvent.change(textareas[0], {
      target: { value: 'def preorder_traversal(root):\n    return []' },
    });

    // Click "运行样例"
    fireEvent.click(screen.getByRole('button', { name: '运行样例' }));

    // Assert API call
    await waitFor(() => {
      expect(learningApi.postPracticeRun).toHaveBeenCalledWith(
        'session-1',
        'node-1',
        {
          practiceItemId: 'lab_01',
          code: 'def preorder_traversal(root):\n    return []',
        },
      );
    });

    // Results — passed case: "actual:" rows are unique to run results
    await screen.findByText('standard_tree');
    expect(screen.getByText(/actual: \[1, 2, 3\]/)).toBeInTheDocument();
    expect(screen.getByText('通过')).toBeInTheDocument();

    // Results — failed case: "expected: [1]" only from run result (examples use "[]")
    expect(screen.getByText('empty_tree')).toBeInTheDocument();
    expect(screen.getByText(/expected: \[1\]/)).toBeInTheDocument();
    expect(screen.getByText(/actual: \[\]/)).toBeInTheDocument();
    expect(screen.getByText('未通过')).toBeInTheDocument();
  });

  // -----------------------------------------------------------------------
  // Test 4 — "运行样例" disabled when code is empty, enabled after typing
  // -----------------------------------------------------------------------
  it('"运行样例" button disabled when code is empty', async () => {
    renderPage();

    await screen.findByText('实现二叉树前序遍历函数。');

    const runButton = screen.getByRole('button', { name: '运行样例' });

    // Initially code is starter code (non-empty), so button is enabled
    // We need to clear the textarea first
    const textareas = screen.getAllByRole('textbox');
    fireEvent.change(textareas[0], { target: { value: '' } });
    expect(runButton).toBeDisabled();

    // Fill in code
    fireEvent.change(textareas[0], {
      target: { value: 'def preorder_traversal(root):\n    pass' },
    });
    expect(runButton).toBeEnabled();
  });

  // -----------------------------------------------------------------------
  // Test 5 — run result clears on retry
  // -----------------------------------------------------------------------
  it('run result clears on retry', async () => {
    vi.mocked(learningApi.postPracticeRun).mockResolvedValue({
      data: mockRunResult,
      error: null,
    });
    vi.mocked(learningApi.submitPractice).mockResolvedValue({
      data: {
        submissionId: 'sub-1',
        status: 'completed',
        totalScore: 30,
        breakdown: [],
        nextAction: 'open_next_node',
        nextActionTargetNodeId: null,
        session: mockSession,
      },
      error: null,
    });

    renderPage();

    await screen.findByText('实现二叉树前序遍历函数。');

    // Fill quiz answer (radio button)
    fireEvent.click(screen.getByLabelText('根-左-右'));

    // Fill both textareas so "提交考试" becomes enabled
    const textareas = screen.getAllByRole('textbox');
    fireEvent.change(textareas[0], {
      target: { value: 'def preorder_traversal(root):\n    pass' },
    });
    fireEvent.change(textareas[1], {
      target: { value: 'def solve():\n    pass' },
    });

    // Run code lab
    fireEvent.click(screen.getByRole('button', { name: '运行样例' }));

    // Wait for run results to appear
    expect(await screen.findByText('standard_tree')).toBeInTheDocument();

    // Submit the practice so "重新考试" button appears
    fireEvent.click(screen.getByRole('button', { name: '提交考试' }));

    expect(await screen.findByText('未达标：30 分')).toBeInTheDocument();

    // Click "重新考试"
    const retryButton = screen.getByRole('button', { name: '重新考试' });
    expect(retryButton).toBeInTheDocument();
    fireEvent.click(retryButton);

    // Run results should be cleared — "actual:" rows only appear in
    // run case results, not in the static examples section
    await waitFor(() => {
      expect(screen.queryByText(/actual: \[1, 2, 3\]/)).toBeNull();
      expect(screen.queryByText(/actual: \[\]/)).toBeNull();
    });

    // Pass/fail text indicators also gone
    expect(screen.queryByText('通过')).toBeNull();
    expect(screen.queryByText('未通过')).toBeNull();
  });
});
