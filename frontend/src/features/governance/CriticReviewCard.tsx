/**
 * CriticReviewCard — 质量审阅 Agent 审阅结果卡片
 *
 * 学生层：显示审阅状态摘要和发现数量。
 * 摘要层：展开每个视角的详细发现。
 * 管理层：显示置信度、失败等级和修订决策。
 */

import { Shield, AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import { cn } from '../../lib/cn';
import { criticPerspectiveLabels, failureLevelLabels, revisionDecisionLabels } from '../../lib/labels';
import type { CriticReviewResult, CriticFinding } from '../../lib/types';

interface CriticReviewCardProps {
  review: CriticReviewResult;
  /** 层级控制：'student' | 'summary' | 'admin' */
  visibility?: 'student' | 'summary' | 'admin';
  className?: string;
}

const severityConfig: Record<
  CriticFinding['severity'],
  { icon: typeof Shield; color: string; bg: string }
> = {
  info: { icon: Info, color: 'text-blue-600', bg: 'bg-blue-50' },
  warning: { icon: AlertTriangle, color: 'text-amber-600', bg: 'bg-amber-50' },
  error: { icon: AlertTriangle, color: 'text-red-600', bg: 'bg-red-50' },
};

function formatConfidence(value: number): string {
  return `${Math.round(value * 100)}%`;
}

export function CriticReviewCard({
  review,
  visibility = 'summary',
  className,
}: CriticReviewCardProps) {
  const perspectiveLabel =
    criticPerspectiveLabels[review.perspective] ?? review.perspective;
  const passed = review.revisionDecision === 'pass';
  const findingCount = review.findings.length;
  const warningCount = review.findings.filter((f) => f.severity === 'warning').length;
  const errorCount = review.findings.filter((f) => f.severity === 'error').length;

  return (
    <div
      className={cn(
        'rounded-lg border p-4 transition-colors',
        passed
          ? 'border-emerald-200 bg-emerald-50/50'
          : 'border-amber-200 bg-amber-50/50',
        className,
      )}
    >
      {/* Header */}
      <div className="mb-3 flex items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          {passed ? (
            <CheckCircle2
              aria-hidden="true"
              className="h-4 w-4 shrink-0 text-emerald-600"
            />
          ) : (
            <AlertTriangle
              aria-hidden="true"
              className="h-4 w-4 shrink-0 text-amber-600"
            />
          )}
          <h4 className="m-0 text-sm font-bold leading-tight text-gray-900">
            {perspectiveLabel}
          </h4>
        </div>
        {visibility === 'admin' && (
          <span className="shrink-0 rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-bold text-gray-500">
            置信度 {formatConfidence(review.confidence)}
          </span>
        )}
      </div>

      {/* Check results row */}
      <div className="mb-3 flex flex-wrap gap-2">
        <CheckItem label="硬约束" passed={review.hardConstraintResult === 'passed'} />
        <CheckItem label="事实准确" passed={review.factAccuracy === 'passed'} />
        <CheckItem label="资源质量" passed={review.resourceQuality === 'passed'} />
        <CheckItem label="学生适配" passed={review.studentFit === 'passed'} />
      </div>

      {/* Findings — summary and admin layers */}
      {visibility !== 'student' && findingCount > 0 && (
        <div className="grid gap-1.5">
          {review.findings.map((finding, i) => {
            const config = severityConfig[finding.severity];
            const Icon = config.icon;
            return (
              <div
                key={`${review.perspective}-finding-${i}`}
                className={cn(
                  'flex items-start gap-2 rounded-md px-2.5 py-1.5 text-xs leading-relaxed',
                  config.bg,
                )}
              >
                <Icon
                  aria-hidden="true"
                  className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', config.color)}
                />
                <span className="text-gray-700">{finding.message}</span>
              </div>
            );
          })}
        </div>
      )}

      {/* Student layer: finding count summary */}
      {visibility === 'student' && findingCount > 0 && (
        <p className="m-0 text-xs text-gray-500">
          发现 {warningCount > 0 ? `${warningCount} 处建议` : ''}
          {warningCount > 0 && errorCount > 0 ? '、' : ''}
          {errorCount > 0 ? `${errorCount} 处问题` : ''}
        </p>
      )}

      {/* Admin layer: failure level and decision */}
      {visibility === 'admin' && (
        <div className="mt-3 flex flex-wrap gap-3 border-t border-gray-200 pt-3 text-xs text-gray-500">
          {review.failureLevel && (
            <span>
              失败等级：
              <strong className="text-gray-700">
                {failureLevelLabels[review.failureLevel] ?? review.failureLevel}
              </strong>
            </span>
          )}
          <span>
            修订决策：
            <strong className="text-gray-700">
              {revisionDecisionLabels[review.revisionDecision] ?? review.revisionDecision}
            </strong>
          </span>
          {review.needsCouncil && (
            <span className="font-bold text-purple-600">需方案协商</span>
          )}
        </div>
      )}
    </div>
  );
}

/* ── Internal ── */

function CheckItem({
  label,
  passed,
}: {
  label: string;
  passed: boolean;
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold',
        passed
          ? 'bg-emerald-100 text-emerald-700'
          : 'bg-amber-100 text-amber-700',
      )}
    >
      {passed ? '✓' : '⚠'}
      {label}
    </span>
  );
}
