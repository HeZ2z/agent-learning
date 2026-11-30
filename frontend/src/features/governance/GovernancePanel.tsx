/**
 * GovernancePanel — 治理审阅状态聚合面板
 *
 * 三层可见性架构（§11.2）：
 * - student: 学生默认层 — 质量审阅进度文案
 * - summary: Agent 摘要层 — 质量审阅 Agent、方案协商组、发现数量、修订动作和结论摘要
 * - admin: 管理审阅层 — 审阅轮次、失败等级、版本链、触发码和重试次数
 *
 * 使用后端 API 契约（GET /agent-team/governance/resource-versions/{version_id}），
 * 不在浏览器另造业务状态机。
 */

import { useState, useEffect, useCallback } from 'react';
import { Shield, ChevronDown, ChevronRight, RefreshCw } from 'lucide-react';
import { cn } from '../../lib/cn';
import { governanceStatusLabels } from '../../lib/labels';
import type { GovernanceStateResponse, GovernanceStatus } from '../../lib/types';

const MAX_REVISIONS = 2;
import { fetchGovernanceState } from '../../lib/api/governance';
import { GovernanceStatusBadge } from './GovernanceStatusBadge';
import { CriticReviewCard } from './CriticReviewCard';
import { CouncilDecisionCard } from './CouncilDecisionCard';
import { GovernanceTimeline } from './GovernanceTimeline';

/* ── Student-facing status copy ── */

const studentStatusCopy: Partial<Record<GovernanceStatus, string>> = {
  draft: '资源已生成，等待质量审阅',
  review_pending: '质量审阅 Agent 正在检查知识准确性和备考适配性',
  revision_required: '审阅发现问题，资源正在修订中',
  council_pending: '方案协商组正在综合多个审阅视角',
  active: '质量审阅通过，资源可正常使用',
  critic_unavailable: '质量审阅暂不可用，系统将自动重试',
  governance_blocked: '审阅发现严重问题，资源暂不可用',
};

/* ── Props ── */

interface GovernancePanelProps {
  /** 资源版本 ID */
  resourceVersionId: string;
  /** 可见性层级 */
  visibility?: 'student' | 'summary' | 'admin';
  /** 额外 CSS */
  className?: string;
}

export function GovernancePanel({
  resourceVersionId,
  visibility = 'summary',
  className,
}: GovernancePanelProps) {
  const [state, setState] = useState<GovernanceStateResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [timelineExpanded, setTimelineExpanded] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const result = await fetchGovernanceState(resourceVersionId);
    if (result.error) {
      setError(result.error.message);
    } else if (result.data) {
      setState(result.data);
    }
    setLoading(false);
  }, [resourceVersionId]);

  useEffect(() => {
    load();
  }, [load]);

  /* ── Loading skeleton ── */
  if (loading) {
    return (
      <div
        className={cn(
          'rounded-lg border border-gray-200 bg-white p-4',
          className,
        )}
      >
        <div className="flex items-center gap-2">
          <div className="h-4 w-4 animate-pulse rounded-full bg-gray-200" />
          <div className="h-4 w-24 animate-pulse rounded bg-gray-200" />
        </div>
        <div className="mt-3 space-y-2">
          <div className="h-3 w-full animate-pulse rounded bg-gray-100" />
          <div className="h-3 w-3/4 animate-pulse rounded bg-gray-100" />
        </div>
      </div>
    );
  }

  /* ── Error state ── */
  if (error || !state) {
    return (
      <div
        className={cn(
          'rounded-lg border border-red-200 bg-red-50/50 p-4',
          className,
        )}
      >
        <p className="m-0 text-sm text-red-600">
          {error ?? '无法获取治理审阅状态'}
        </p>
        <button
          type="button"
          onClick={load}
          className="mt-2 inline-flex items-center gap-1 rounded-md border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-600 transition-colors hover:bg-red-50"
        >
          <RefreshCw aria-hidden="true" className="h-3 w-3" />
          重试
        </button>
      </div>
    );
  }

  const status = state.governanceStatus;
  const review = state.latestReview;
  const hasCriticReviews = review && review.criticReviews.length > 0;
  const hasCouncilDecision = review?.councilDecision != null;

  /* ── Student layer: simple progress text ── */
  if (visibility === 'student') {
    const copy = studentStatusCopy[status];
    if (!copy && status === 'active') return null;

    return (
      <div
        className={cn(
          'flex items-center gap-2 rounded-lg border px-3 py-2.5 text-sm',
          status === 'active'
            ? 'border-emerald-200 bg-emerald-50/60 text-emerald-700'
            : status === 'governance_blocked'
              ? 'border-red-200 bg-red-50/60 text-red-700'
              : 'border-blue-200 bg-blue-50/60 text-blue-700',
          className,
        )}
      >
        <Shield aria-hidden="true" className="h-4 w-4 shrink-0" />
        <span className="font-semibold">{copy ?? governanceStatusLabels[status]}</span>
        {status !== 'active' && status !== 'governance_blocked' && (
          <span
            className="ml-1 h-2 w-2 rounded-full bg-current"
            style={{ animation: 'pulse 2s ease-in-out infinite' }}
          />
        )}
      </div>
    );
  }

  /* ── Summary / Admin layer ── */
  return (
    <div
      className={cn(
        'rounded-lg border border-gray-200 bg-white p-4 shadow-sm',
        className,
      )}
    >
      {/* Header */}
      <div className="mb-3 flex items-center gap-2">
        <Shield aria-hidden="true" className="h-4 w-4 text-blue-600" />
        <h3 className="m-0 text-sm font-bold text-gray-900">治理审阅</h3>
        <GovernanceStatusBadge
          status={status}
          showRaw={visibility === 'admin'}
          className="ml-auto"
        />
      </div>

      {/* Revision progress — admin layer */}
      {visibility === 'admin' && (
        <div className="mb-3 flex items-center gap-2 text-xs text-gray-500">
          <span>
            修订次数：{state.revisionNumber}/{MAX_REVISIONS}
          </span>
          {review && (
            <>
              <span className="text-gray-300">|</span>
              <span>
                审阅轮次：第 {review.attempt} 轮
              </span>
            </>
          )}
        </div>
      )}

      {/* Critic review cards */}
      {hasCriticReviews && (
        <div className="mb-3 grid gap-2">
          {review!.criticReviews.map((criticReview) => (
            <CriticReviewCard
              key={criticReview.perspective}
              review={criticReview}
              visibility={visibility}
            />
          ))}
        </div>
      )}

      {/* Council decision */}
      {hasCouncilDecision && (
        <div className="mb-3">
          <CouncilDecisionCard
            decision={review!.councilDecision!}
            visibility={visibility}
          />
        </div>
      )}

      {/* Timeline — collapsible */}
      {state.timeline.length > 0 && (
        <div className="mt-3 border-t border-gray-100 pt-3">
          <button
            type="button"
            onClick={() => setTimelineExpanded((v) => !v)}
            className="flex items-center gap-1.5 border-none bg-transparent p-0 text-xs font-semibold text-gray-500 transition-colors hover:text-gray-700"
          >
            {timelineExpanded ? (
              <ChevronDown aria-hidden="true" className="h-3 w-3" />
            ) : (
              <ChevronRight aria-hidden="true" className="h-3 w-3" />
            )}
            协作时间线
          </button>
          {timelineExpanded && (
            <div className="mt-3">
              <GovernanceTimeline
                events={state.timeline}
                visibility={visibility}
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
