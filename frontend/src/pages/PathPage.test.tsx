import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { PathPage } from './PathPage';
import type { LearningSessionView } from '../lib/types';

vi.mock('../lib/api/learning', () => ({
  createLearningSession: vi.fn(),
  openPathNode: vi.fn(),
}));

const unsafeWeakModuleId = '原始标签"]\\[data-break="x';

const sessionWithUnsafeWeakAnchor: LearningSessionView = {
  sessionId: 'session-1',
  studentId: 'student-1',
  state: 'AWAITING_FEEDBACK',
  currentProfileId: 'profile-1',
  currentLearningPathId: 'path-1',
  currentLearningPack: null,
  nextAction: 'open_learning_node',
  nextActionTargetNodeId: 'node-searching-1',
  pathNodes: [
    {
      id: 'node-searching-1',
      title: '折半查找判定树',
      module: 'searching',
      status: 'available',
      accessible: true,
      track: 'mainline',
      bestScore: null,
      position: 1,
      rationale: '先补查找模块的判定树基础。',
    },
    {
      id: 'node-sorting-1',
      title: '直接插入排序',
      module: 'sorting',
      status: 'locked',
      accessible: false,
      track: 'mainline',
      bestScore: null,
      position: 2,
    },
  ],
  profileSignals: {
    weakModules: [
      { id: unsafeWeakModuleId, label: '非 slug 弱项' },
    ],
    stuckPointTypes: [],
  },
  pathWeaknessAnchors: [
    {
      weakModuleId: unsafeWeakModuleId,
      anchorPathNodeId: 'node-searching-1',
      relatedPathNodeIds: ['node-searching-1'],
      anchorStatus: 'active',
      reasonCode: 'first_accessible_unfinished_node',
      reason: '该 weakModuleId 包含 selector 特殊字符。',
    },
  ],
  profilingProvider: 'rule_based',
};

describe('PathPage', () => {
  it('renders and selects a weak anchor whose module id is not selector-safe', () => {
    const onSessionUpdated = vi.fn();

    expect(() => {
      render(
        <PathPage
          learningSession={sessionWithUnsafeWeakAnchor}
          onSessionUpdated={onSessionUpdated}
        />,
      );
    }).not.toThrow();

    expect(screen.getAllByText('折半查找判定树')).toHaveLength(2);
    expect(screen.getByText('查找')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /非 slug 弱项/ }));

    expect(screen.getByRole('heading', { name: '非 slug 弱项' })).toBeInTheDocument();
    expect(screen.getByText('该 weakModuleId 包含 selector 特殊字符。')).toBeInTheDocument();
  });

  it('shows node-scoped next action text for a non-target detail node', () => {
    render(
      <PathPage
        learningSession={sessionWithUnsafeWeakAnchor}
        onSessionUpdated={vi.fn()}
      />,
    );

    expect(screen.getByText('打开推荐学习节点')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /直接插入排序/ }));

    expect(screen.getAllByRole('heading', { name: '直接插入排序' })).toHaveLength(2);
    expect(screen.getByText('非当前推荐节点：待解锁')).toBeInTheDocument();
    expect(screen.queryByText('打开推荐学习节点')).not.toBeInTheDocument();
  });
});
