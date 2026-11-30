/**
 * CouncilDecisionCard — 方案协商组裁决卡片
 *
 * 学生层：显示"方案协商已完成"和裁决摘要。
 * 摘要层：显示触发原因和置信度。
 * 管理层：显示触发码、置信度和原始决策。
 */

import { Users, CheckCircle2, XCircle, AlertTriangle } from 'lucide-react';
import { cn } from '../../lib/cn';
import { councilTriggerLabels } from '../../lib/labels';
import type { CouncilDecision, CouncilDecisionValue } from '../../lib/types';

interface CouncilDecisionCardProps {
  decision: CouncilDecision;
  visibility?: 'student' | 'summary' | 'admin';
  className?: string;
}

const decisionStyles: Record<
  CouncilDecisionValue,
  { icon: typeof CheckCircle2; color: string; border: string; bg: string }
> = {
  pass: {
    icon: CheckCircle2,
    color: 'text-emerald-600',
    border: 'border-emerald-200',
    bg: 'bg-emerald-50/60',
  },
  owner_revision: {
    icon: AlertTriangle,
    color: 'text-amber-600',
    border: 'border-amber-200',
    bg: 'bg-amber-50/60',
  },
  partial_regenerate: {
    icon: AlertTriangle,
    color: 'text-amber-600',
    border: 'border-amber-200',
    bg: 'bg-amber-50/60',
  },
  block: {
    icon: XCircle,
    color: 'text-red-600',
    border: 'border-red-200',
    bg: 'bg-red-50/60',
  },
};

const decisionLabels: Record<CouncilDecisionValue, string> = {
  pass: '协商通过',
  owner_revision: '建议修订',
  partial_regenerate: '需局部重生成',
  block: '协商阻断',
};

export function CouncilDecisionCard({
  decision,
  visibility = 'summary',
  className,
}: CouncilDecisionCardProps) {
  const config = decisionStyles[decision.decision];
  const Icon = config.icon;
  const triggerLabel =
    councilTriggerLabels[decision.triggerCode] ?? decision.triggerCode;

  return (
    <div
      className={cn(
        'rounded-lg border p-4 transition-colors',
        config.border,
        config.bg,
        className,
      )}
    >
      {/* Header */}
      <div className="mb-2 flex items-center gap-2">
        <Users aria-hidden="true" className={cn('h-4 w-4 shrink-0', config.color)} />
        <h4 className="m-0 text-sm font-bold leading-tight text-gray-900">
          方案协商组
        </h4>
        <span
          className={cn(
            'ml-auto inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold',
            config.color,
          )}
        >
          <Icon aria-hidden="true" className="h-3 w-3" />
          {decisionLabels[decision.decision]}
        </span>
      </div>

      {/* Reason — student and summary layers */}
      <p className="m-0 text-sm leading-relaxed text-gray-700">
        {decision.reasonSummary}
      </p>

      {/* Admin layer: trigger code and confidence */}
      {visibility === 'admin' && (
        <div className="mt-3 flex flex-wrap gap-3 border-t border-gray-200/60 pt-3 text-xs text-gray-500">
          <span>
            触发原因：
            <strong className="text-gray-700">{triggerLabel}</strong>
          </span>
          <span>
            置信度：
            <strong className="text-gray-700">
              {Math.round(decision.confidence * 100)}%
            </strong>
          </span>
          <span className="font-mono text-[10px] text-gray-400">
            {decision.triggerCode}
          </span>
        </div>
      )}
    </div>
  );
}
