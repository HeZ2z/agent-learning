/**
 * Governance components — 单元测试
 */

import { describe, it, expect } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';

import { GovernanceStatusBadge } from './GovernanceStatusBadge';
import { CriticReviewCard } from './CriticReviewCard';
import { CouncilDecisionCard } from './CouncilDecisionCard';
import { GovernanceTimeline } from './GovernanceTimeline';
import { GovernancePanel } from './GovernancePanel';
import type {
  CriticReviewResult,
  CouncilDecision,
  GovernanceTimelineEvent,
} from '../../lib/types';

// ── GovernanceStatusBadge ──

describe('GovernanceStatusBadge', () => {
  it('renders student-facing label for review_pending', () => {
    render(<GovernanceStatusBadge status="review_pending" />);
    expect(screen.getByText('质量审阅中')).toBeDefined();
  });

  it('shows raw status when showRaw=true', () => {
    render(<GovernanceStatusBadge status="active" showRaw />);
    expect(screen.getByText('(active)')).toBeDefined();
  });

  it('renders all seven governance statuses', () => {
    const statuses = [
      'draft',
      'review_pending',
      'revision_required',
      'council_pending',
      'active',
      'critic_unavailable',
      'governance_blocked',
    ] as const;

    for (const status of statuses) {
      const { unmount } = render(
        <GovernanceStatusBadge status={status} />,
      );
      // Each should render a non-empty badge
      const badge = screen.getByText(
        status === 'draft'
          ? '草稿'
          : status === 'review_pending'
            ? '质量审阅中'
            : status === 'revision_required'
              ? '待修订'
              : status === 'council_pending'
                ? '方案协商中'
                : status === 'active'
                  ? '审阅通过'
                  : status === 'critic_unavailable'
                    ? '审阅暂不可用'
                    : '审阅阻断',
      );
      expect(badge).toBeDefined();
      unmount();
    }
  });
});

// ── CriticReviewCard ──

const mockCriticReview: CriticReviewResult = {
  perspective: 'fact_consistency',
  hardConstraintResult: 'passed',
  factAccuracy: 'warning',
  resourceQuality: 'passed',
  studentFit: 'passed',
  confidence: 0.89,
  findings: [
    {
      category: '事实准确性',
      severity: 'warning',
      message: '表述不够严谨',
    },
  ],
  failureLevel: 'minor',
  revisionDecision: 'pass',
  needsCouncil: false,
};

describe('CriticReviewCard', () => {
  it('renders perspective label', () => {
    render(<CriticReviewCard review={mockCriticReview} />);
    expect(screen.getByText('事实与知识节点一致性')).toBeDefined();
  });

  it('hides findings in student visibility', () => {
    render(
      <CriticReviewCard
        review={mockCriticReview}
        visibility="student"
      />,
    );
    // Student layer shows finding count, not the finding message
    // Text is split across elements: "发现 " + "1 处建议"
    expect(screen.getByText(/处建议/)).toBeDefined();
    expect(screen.queryByText('表述不够严谨')).toBeNull();
  });

  it('shows findings in summary visibility', () => {
    render(
      <CriticReviewCard
        review={mockCriticReview}
        visibility="summary"
      />,
    );
    expect(screen.getByText('表述不够严谨')).toBeDefined();
  });

  it('shows confidence in admin visibility', () => {
    render(
      <CriticReviewCard
        review={mockCriticReview}
        visibility="admin"
      />,
    );
    expect(screen.getByText('置信度 89%')).toBeDefined();
  });
});

// ── CouncilDecisionCard ──

const mockCouncilDecision: CouncilDecision = {
  decision: 'owner_revision',
  triggerCode: 'critic_conclusion_conflict',
  reasonSummary: '两个审阅视角存在分歧',
  confidence: 0.84,
};

describe('CouncilDecisionCard', () => {
  it('renders council label', () => {
    render(<CouncilDecisionCard decision={mockCouncilDecision} />);
    expect(screen.getByText('方案协商组')).toBeDefined();
  });

  it('renders reason summary', () => {
    render(<CouncilDecisionCard decision={mockCouncilDecision} />);
    expect(screen.getByText('两个审阅视角存在分歧')).toBeDefined();
    // decision=owner_revision should display '建议修订'
    expect(screen.getByText('建议修订')).toBeDefined();
  });

  it('shows trigger code in admin visibility', () => {
    render(
      <CouncilDecisionCard
        decision={mockCouncilDecision}
        visibility="admin"
      />,
    );
    expect(screen.getByText('审阅结论冲突')).toBeDefined();
    expect(screen.getByText('84%')).toBeDefined();
  });
});

// ── GovernanceTimeline ──

const mockTimeline: GovernanceTimelineEvent[] = [
  {
    eventType: 'review_created',
    agent: 'governance_coordinator',
    action: '创建审阅',
    summary: '第 1 轮治理审阅开始',
    createdAt: new Date(Date.now() - 60_000).toISOString(),
  },
  {
    eventType: 'critic_task_created',
    agent: 'critic_agent',
    action: '审阅 (事实一致性)',
    summary: 'Critic 审阅视角: 事实一致性',
    createdAt: new Date(Date.now() - 30_000).toISOString(),
  },
];

describe('GovernanceTimeline', () => {
  it('renders timeline events', () => {
    render(<GovernanceTimeline events={mockTimeline} />);
    // Labels from governanceTimelineLabels are shown
    expect(screen.getAllByText('审阅已创建').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Critic 审阅已启动').length).toBeGreaterThanOrEqual(1);
    // Summary text is also shown
    expect(screen.getAllByText('第 1 轮治理审阅开始').length).toBeGreaterThanOrEqual(1);
  });

  it('hides messages in student visibility', () => {
    render(
      <GovernanceTimeline
        events={mockTimeline}
        visibility="student"
      />,
    );
    // Labels are shown, but summary/detail is not
    expect(screen.getByText('审阅已创建')).toBeDefined();
    expect(screen.queryByText('第 1 轮治理审阅开始')).toBeNull();
  });

  it('returns null for empty events', () => {
    const { container } = render(
      <GovernanceTimeline events={[]} />,
    );
    expect(container.innerHTML).toBe('');
  });
});

// ── GovernancePanel (fixture mode) ──

describe('GovernancePanel', () => {
  it('renders loading state then fixture data', async () => {
    render(
      <GovernancePanel resourceVersionId="ver-demo-001" />,
    );

    // Initially shows loading skeleton
    expect(screen.getAllByRole('generic').length).toBeGreaterThan(0);

    // Wait for fixture data to load
    await waitFor(() => {
      expect(screen.getByText('治理审阅')).toBeDefined();
    });
  });

  it('renders student layer with progress copy', async () => {
    render(
      <GovernancePanel
        resourceVersionId="ver-demo-001"
        visibility="student"
      />,
    );

    await waitFor(() => {
      expect(
        screen.getByText(
          '质量审阅 Agent 正在检查知识准确性和备考适配性',
        ),
      ).toBeDefined();
    });
  });

  it('renders admin layer with revision count', async () => {
    render(
      <GovernancePanel
        resourceVersionId="ver-demo-001"
        visibility="admin"
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('治理审阅')).toBeDefined();
      expect(screen.getByText('修订次数：0/2')).toBeDefined();
    });
  });
});
