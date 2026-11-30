import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { App } from './App';
import { clearWorkspaceCache } from '../hooks/useWorkspace';

beforeEach(() => {
  clearWorkspaceCache();
});

const sampleLearningSession = {
  sessionId: 'session-1',
  studentId: 'demo-student-408',
  state: 'learning',
  currentProfileId: 'profile-1',
  currentLearningPathId: 'path-1',
  currentLearningPack: {
    learningPackId: 'pack-1',
    learningPathNodeId: 'node-1',
    status: 'ready',
    resources: [
      {
        resourceItemId: 'note-1',
        type: 'personalized_note',
        title: '数组薄弱点提示',
        summary: '先补齐顺序表的边界条件。',
        sourceRefs: ['profile:array'],
      },
      {
        resourceItemId: 'card-1',
        type: 'knowledge_card',
        title: '顺序表知识卡',
        summary: '复习插入、删除和查找的复杂度。',
        sourceRefs: ['chapter:linear-list'],
      },
      {
        resourceItemId: 'quiz-1',
        type: 'practice_quiz',
        title: '线性表小测',
        summary: '判断头插和尾插的时间复杂度。',
        sourceRefs: ['quiz:linear-list'],
      },
      {
        resourceItemId: 'lab-1',
        type: 'code_lab',
        title: '实现顺序表插入',
        summary: '提交一个处理越界插入的函数。',
        prompt: '实现 insertAt(list, index, value)。',
        functionSignature:
          'function insertAt(list: number[], index: number, value: number): number[]',
        sourceRefs: ['lab:array-insert'],
      },
    ],
  },
};

const sampleInitialProfilingSession = {
  sessionId: 'session-1',
  studentId: 'demo-student-408',
  state: 'IDLE',
  currentProfileId: null,
  currentLearningPathId: null,
  currentLearningPack: null,
  nextAction: 'submit_profiling',
};

const sampleDiagnosingSession = {
  sessionId: 'session-1',
  studentId: 'demo-student-408',
  state: 'DIAGNOSING',
  currentProfileId: 'profile-1',
  currentLearningPathId: null,
  currentLearningPack: null,
  nextAction: 'submit_diagnosis',
};

function makeWorkspaceResponse(
  session: typeof sampleLearningSession,
  overrides?: Partial<{
    availablePractices: string[];
    canCompleteLearning: boolean;
    canSubmitNodeFeedback: boolean;
    nextAction: string;
  }>,
) {
  const resources = session.currentLearningPack?.resources ?? [];
  const codeLabResource = resources.find((r) => r.type === 'code_lab');
  return {
    session,
    knowledgePanel: {
      currentNodeId: 'node-1',
      cards: resources
        .filter((r) => r.type === 'knowledge_card')
        .map((r) => ({
          resourceItemId: r.resourceItemId,
          title: r.title,
          type: 'knowledge_card' as const,
          concepts: [],
          commonPitfalls: [],
        })),
    },
    resourcePanel: {
      generationSource: 'static' as const,
      fallbackReason: null,
      resources,
    },
    actionState: {
      availablePractices: overrides?.availablePractices ?? ['quiz', 'code_lab'],
      canCompleteLearning: overrides?.canCompleteLearning ?? false,
      canSubmitNodeFeedback: overrides?.canSubmitNodeFeedback ?? false,
      nextAction: overrides?.nextAction ?? 'submit_code_lab',
    },
    nodeSummary: {
      learningPathNodeId: 'node-1',
      title: '二叉树前序遍历',
      module: 'tree_binary_tree',
      status: 'active',
    },
    practicePanel: {
      codeLabs: codeLabResource
        ? [
            {
              resourceItemId: codeLabResource.resourceItemId,
              title: codeLabResource.title,
              prompt: codeLabResource.prompt ?? '',
              functionSignature: codeLabResource.functionSignature ?? '',
              sourceRefs: codeLabResource.sourceRefs,
              latestResult: null,
            },
          ]
        : [],
    },
    feedbackState: {
      canOpenFeedback: overrides?.canSubmitNodeFeedback ?? false,
      summary: {
        nodeTitle: '二叉树前序遍历',
        codeLabTitle: codeLabResource?.title ?? '',
        resultText: '请先完成代码实操后再提交节点反馈。',
      },
    },
  };
}

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

function identityResumeContextResponse(overrides?: Partial<{
  hasSession: boolean;
  sessionId: string | null;
  nextAction: string | null;
  nextActionTargetNodeId: string | null;
}>) {
  return jsonResponse({
    user: { id: 'user-1', name: 'demo' },
    resumeContext: {
      hasSession: overrides?.hasSession ?? false,
      sessionId: overrides?.sessionId ?? null,
      nextAction: overrides?.nextAction ?? null,
      nextActionTargetNodeId: overrides?.nextActionTargetNodeId ?? null,
    },
  });
}

function isUrlMatch(url: string, suffix: string): boolean {
  return url.endsWith(suffix);
}

function createBaseMock() {
  return vi.fn(
    async (_input: string | URL | Request) => {
      const urlStr =
        typeof _input === 'string'
          ? _input
          : _input instanceof URL
            ? _input.pathname
            : _input.url;

      if (isUrlMatch(urlStr, '/health')) {
        return jsonResponse({ status: 'ok' });
      }

      throw new Error(`Unhandled request ${urlStr}`);
    },
  );
}

beforeEach(() => {
  window.location.hash = '';
  vi.stubGlobal('fetch', createBaseMock());
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('loads the start page at the hash root and shows the inline identity form', async () => {
  render(<App />);

  expect(
    await screen.findByRole('heading', { name: '进入你的备考学习上下文' }),
  ).toBeInTheDocument();
  expect(screen.getByLabelText('姓名')).toBeInTheDocument();
  expect(screen.getByLabelText(/PIN/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '继续' })).toBeInTheDocument();
});

it('routes #/path to the path page with empty state when no session', async () => {
  window.location.hash = '#/path';

  render(<App />);

  expect(
    await screen.findByRole('heading', { name: '学习进度' }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole('heading', { name: '尚无学习进度' }),
  ).toBeInTheDocument();
});

it('starts without any local user and shows the identity form', async () => {
  // No currentUser in localStorage — boot proceeds directly to start page
  localStorage.removeItem('currentUser');
  render(<App />);

  expect(
    await screen.findByRole('heading', { name: '进入你的备考学习上下文' }),
  ).toBeInTheDocument();
  expect(screen.getByLabelText('姓名')).toBeEnabled();
});

it('establishes identity, creates a learning session, and shows path page', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => {
      const urlStr =
        typeof _input === 'string'
          ? _input
          : _input instanceof URL
            ? _input.pathname
            : _input.url;

      if (isUrlMatch(urlStr, '/health')) {
        return jsonResponse({ status: 'ok' });
      }

      if (isUrlMatch(urlStr, '/identity') && _init?.method === 'POST') {
        return identityResumeContextResponse({ hasSession: false });
      }

      if (isUrlMatch(urlStr, '/learning-sessions') && _init?.method === 'POST') {
        return jsonResponse(sampleLearningSession, 201);
      }

      throw new Error(`Unhandled request ${urlStr}`);
    }),
  );

  localStorage.removeItem('currentUser');
  render(<App />);

  // Identity form is shown in the right entry card
  await screen.findByRole('heading', { name: '进入你的备考学习上下文' });

  // Fill and submit the identity form
  fireEvent.change(screen.getByLabelText('姓名'), { target: { value: 'demo' } });
  fireEvent.click(screen.getByRole('button', { name: '继续' }));

  // After identity, app navigates to #/path
  await waitFor(() => {
    expect(window.location.hash).toBe('#/path');
  });

  // Path page shows "开始建档" button (no session yet)
  expect(
    await screen.findByRole('button', { name: '开始建档' }),
  ).toBeInTheDocument();
});

it('routes identity through profiling and diagnosis before showing path page', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => {
      const urlStr =
        typeof _input === 'string'
          ? _input
          : _input instanceof URL
            ? _input.pathname
            : _input.url;
      const method = _init?.method ?? 'GET';

      if (isUrlMatch(urlStr, '/health')) {
        return jsonResponse({ status: 'ok' });
      }

      if (isUrlMatch(urlStr, '/identity') && method === 'POST') {
        return identityResumeContextResponse({ hasSession: false });
      }

      if (isUrlMatch(urlStr, 'workspace')) {
        return jsonResponse(makeWorkspaceResponse(sampleLearningSession));
      }

      if (isUrlMatch(urlStr, '/learning-sessions') && method === 'POST') {
        return jsonResponse(sampleInitialProfilingSession, 201);
      }

      if (
        isUrlMatch(urlStr, '/profiling-submissions') &&
        method === 'POST'
      ) {
        const body = JSON.parse(String(_init?.body));
        expect(body.selfAssessment.weakModules).toEqual(['tree_binary_tree']);
        expect(body.goal.targetStage).toBe('data_structure_review');

        return jsonResponse(
          {
            profilingSubmissionId: 'profiling-1',
            newProfileId: 'profile-1',
            session: sampleDiagnosingSession,
          },
          201,
        );
      }

      if (isUrlMatch(urlStr, '/diagnosis-questions') && method === 'GET') {
        return jsonResponse({
          questions: [
            {
              questionId: 'DQ_tree_001',
              module: 'tree_binary_tree',
              knowledgePointId: 'KB/recursion/base_case',
              questionType: 'single_choice',
              prompt: '以下关于递归基例的描述，哪项是正确的？',
              options: [
                { value: 'A', label: '基例是递归函数中最复杂的部分' },
                { value: 'B', label: '基例是递归终止的条件' },
              ],
              tags: ['recursion', 'base_case'],
              difficulty: 'easy',
            },
          ],
        });
      }

      if (
        isUrlMatch(urlStr, '/diagnosis-submissions') &&
        method === 'POST'
      ) {
        const body = JSON.parse(String(_init?.body));
        expect(body.answers).toEqual({ DQ_tree_001: 'B' });

        return jsonResponse(
          {
            diagnosisSubmissionId: 'diagnosis-1',
            newProfileId: 'profile-2',
            score: 1,
            session: sampleLearningSession,
          },
          201,
        );
      }

      throw new Error(`Unhandled request ${urlStr}`);
    }),
  );

  localStorage.removeItem('currentUser');
  render(<App />);

  // Identity form
  await screen.findByRole('heading', { name: '进入你的备考学习上下文' });
  fireEvent.change(screen.getByLabelText('姓名'), { target: { value: 'demo' } });
  fireEvent.click(screen.getByRole('button', { name: '继续' }));

  // Navigates to #/path with no session → shows "开始建档"
  const startBtn = await screen.findByRole('button', { name: '开始建档' });
  fireEvent.click(startBtn);

  // After creating session, PathPage shows ProfilingWizard
  expect(
    await screen.findByRole('heading', { name: '学习画像初始化' }),
  ).toBeInTheDocument();

  // Navigate through 4-step profiling wizard
  fireEvent.click(screen.getByRole('button', { name: '下一步' }));
  fireEvent.click(screen.getByRole('button', { name: '下一步' }));
  fireEvent.click(screen.getByRole('button', { name: '下一步' }));
  fireEvent.click(screen.getByRole('button', { name: '提交建档' }));

  expect(
    await screen.findByRole('heading', { name: '能力摸底' }),
  ).toBeInTheDocument();
  expect(
    await screen.findByText('以下关于递归基例的描述，哪项是正确的？'),
  ).toBeInTheDocument();

  const diagnosisSubmit = screen.getByRole('button', { name: '提交诊断' });
  expect(diagnosisSubmit).toBeDisabled();

  fireEvent.click(screen.getByRole('radio', { name: /基例是递归终止的条件/ }));
  expect(diagnosisSubmit).toBeEnabled();
  fireEvent.click(diagnosisSubmit);

  // After diagnosis, path page is shown (with empty path nodes)
  expect(
    await screen.findByRole('heading', { name: '学习进度' }),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole('heading', { name: '学习画像初始化' }),
  ).toBeNull();
  expect(screen.queryByRole('heading', { name: '能力摸底' })).toBeNull();
});

it('shows #/user route with identity prompt when no current user', () => {
  localStorage.removeItem('currentUser');
  window.location.hash = '#/user';

  render(<App />);

  expect(
    screen.getByRole('heading', { name: '恢复设置' }),
  ).toBeInTheDocument();
  expect(
    screen.getByText('请先在起始页创建或恢复身份。'),
  ).toBeInTheDocument();
});

it('shows #/material-study route when session exists', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => {
      const urlStr =
        typeof _input === 'string'
          ? _input
          : _input instanceof URL
            ? _input.pathname
            : _input.url;

      if (isUrlMatch(urlStr, '/health')) {
        return jsonResponse({ status: 'ok' });
      }
      if (isUrlMatch(urlStr, '/identity') && _init?.method === 'POST') {
        return identityResumeContextResponse({ hasSession: false });
      }
      if (isUrlMatch(urlStr, '/material-session') || isUrlMatch(urlStr, 'material-session')) {
        return jsonResponse({ status: 'no_active_material', activeMaterial: null });
      }
      if (isUrlMatch(urlStr, '/learning-sessions') && _init?.method === 'POST') {
        return jsonResponse(sampleLearningSession, 201);
      }
      if (isUrlMatch(urlStr, '/materials')) {
        return jsonResponse({ materials: [] });
      }

      throw new Error(`Unhandled request ${urlStr}`);
    }),
  );

  localStorage.removeItem('currentUser');
  window.location.hash = '#/';
  render(<App />);

  // Fill identity and submit
  await screen.findByRole('heading', { name: '进入你的备考学习上下文' });
  fireEvent.change(screen.getByLabelText('姓名'), { target: { value: 'demo' } });
  fireEvent.click(screen.getByRole('button', { name: '继续' }));

  await waitFor(() => {
    expect(window.location.hash).toBe('#/path');
  });

  // Click "开始建档" to create session
  fireEvent.click(await screen.findByRole('button', { name: '开始建档' }));

  // Navigate to material study
  window.location.hash = '#/material-study';
  act(() => {
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  });

  await screen.findByRole('heading', { name: '资料研读' });
});

it('navigates topbar nav items correctly when session exists', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => {
      const urlStr =
        typeof _input === 'string'
          ? _input
          : _input instanceof URL
            ? _input.pathname
            : _input.url;

      if (isUrlMatch(urlStr, '/health')) {
        return jsonResponse({ status: 'ok' });
      }

      if (isUrlMatch(urlStr, '/identity') && _init?.method === 'POST') {
        return identityResumeContextResponse({ hasSession: false });
      }

      if (isUrlMatch(urlStr, '/learning-sessions') && _init?.method === 'POST') {
        return jsonResponse(sampleLearningSession, 201);
      }

      throw new Error(`Unhandled request ${urlStr}`);
    }),
  );

  localStorage.removeItem('currentUser');
  render(<App />);

  // Topbar nav should not show without a session
  expect(screen.queryByRole('navigation', { name: '主导航' })).toBeNull();

  // Establish identity
  await screen.findByRole('heading', { name: '进入你的备考学习上下文' });
  fireEvent.change(screen.getByLabelText('姓名'), { target: { value: 'demo' } });
  fireEvent.click(screen.getByRole('button', { name: '继续' }));

  await waitFor(() => {
    expect(window.location.hash).toBe('#/path');
  });

  // Create session via "开始建档"
  fireEvent.click(await screen.findByRole('button', { name: '开始建档' }));

  // Topbar nav should now show with three items
  const nav = await screen.findByRole('navigation', { name: '主导航' });
  expect(within(nav).getByText('路径页')).toBeInTheDocument();
  expect(within(nav).getByText('用户页')).toBeInTheDocument();
  expect(within(nav).getByText('资料研读')).toBeInTheDocument();
  expect(within(nav).queryByText('起始页')).toBeNull();
});

it('does not return to the current learning page when a passing practice response targets the current node', async () => {
  const sessionWithPath = {
    ...sampleLearningSession,
    nextAction: 'continue_node_practice',
    nextActionTargetNodeId: 'node-1',
    pathNodes: [
      {
        id: 'node-1',
        title: '二叉树前序遍历',
        module: 'tree_binary_tree',
        status: 'in_progress',
        accessible: true,
        track: 'mainline',
        bestScore: null,
        position: 1,
        rationale: '先掌握前序遍历的访问顺序。',
      },
    ],
    profilingProvider: 'rule_based',
  };

  vi.stubGlobal(
    'fetch',
    vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => {
      const urlStr =
        typeof _input === 'string'
          ? _input
          : _input instanceof URL
            ? _input.pathname
            : _input.url;
      const method = _init?.method ?? 'GET';

      if (isUrlMatch(urlStr, '/health')) {
        return jsonResponse({ status: 'ok' });
      }

      if (isUrlMatch(urlStr, '/identity') && method === 'POST') {
        return identityResumeContextResponse({ hasSession: false });
      }

      if (isUrlMatch(urlStr, '/learning-sessions') && method === 'POST') {
        return jsonResponse(sessionWithPath, 201);
      }

      if (isUrlMatch(urlStr, '/practice') && method === 'GET') {
        return jsonResponse(
          {
            nodeId: 'node-1',
            title: '二叉树前序遍历',
            items: [
              {
                id: 'quiz_01',
                type: 'practice_quiz',
                maxScore: 30,
                questions: [
                  {
                    questionId: 'q1',
                    prompt: '二叉树前序遍历的访问顺序是？',
                    options: [
                      { value: 'A', label: '先访问根节点，再遍历左子树，最后遍历右子树' },
                      { value: 'B', label: '先遍历左子树，再访问根节点，最后遍历右子树' },
                      { value: 'C', label: '先遍历左子树，再遍历右子树，最后访问根节点' },
                    ],
                  },
                ],
              },
              {
                id: 'lab_01',
                type: 'code_lab',
                maxScore: 70,
                spec: { language: 'python', function_name: 'preorder_traversal' },
              },
            ],
            passingScore: 60,
          },
          200,
        );
      }

      if (isUrlMatch(urlStr, '/practice-submissions') && method === 'POST') {
        const body = JSON.parse(String(_init?.body));
        expect(body.items).toHaveLength(2);

        return jsonResponse(
          {
            submissionId: 'practice-1',
            status: 'completed',
            totalScore: 100,
            breakdown: [],
            nextAction: 'path_completed',
            nextActionTargetNodeId: 'node-1',
            session: {
              ...sessionWithPath,
              nextAction: 'path_completed',
              nextActionTargetNodeId: null,
              pathNodes: sessionWithPath.pathNodes.map((node) => ({
                ...node,
                status: 'completed',
                bestScore: 100,
              })),
            },
          },
          201,
        );
      }

      throw new Error(`Unhandled request ${urlStr}`);
    }),
  );

  localStorage.removeItem('currentUser');
  render(<App />);

  // Identity
  await screen.findByRole('heading', { name: '进入你的备考学习上下文' });
  fireEvent.change(screen.getByLabelText('姓名'), { target: { value: 'demo' } });
  fireEvent.click(screen.getByRole('button', { name: '继续' }));

  await waitFor(() => {
    expect(window.location.hash).toBe('#/path');
  });

  // Create session
  fireEvent.click(await screen.findByRole('button', { name: '开始建档' }));

  act(() => {
    window.location.hash = '#/path/node-1/practice';
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  });

  expect(
    await screen.findByRole('heading', { name: '二叉树前序遍历考试' }),
  ).toBeInTheDocument();

  fireEvent.click(screen.getByLabelText(/先访问根节点/));
  fireEvent.change(screen.getByLabelText('代码实现'), {
    target: { value: '空节点直接返回。' },
  });
  fireEvent.click(screen.getByRole('button', { name: '提交考试' }));

  expect(await screen.findByText(/已达标：100 分/)).toBeInTheDocument();

  await waitFor(
    () => {
      expect(window.location.hash).toBe('#/path');
    },
    { timeout: 1500 },
  );
});

it('falls back to start page for unknown routes when no session', () => {
  localStorage.removeItem('currentUser');
  window.location.hash = '#/unknown-route';

  render(<App />);

  expect(
    screen.getByRole('heading', { name: '进入你的备考学习上下文' }),
  ).toBeInTheDocument();
});
