/**
 * GovernanceStatusBadge — 治理审阅状态徽章
 *
 * 学生层展示：只显示进度文案，不暴露技术枚举值。
 * 管理层展示：可额外显示原始状态。
 */

import { cn } from '../../lib/cn';
import { governanceStatusLabels } from '../../lib/labels';
import type { GovernanceStatus } from '../../lib/types';

interface GovernanceStatusBadgeProps {
  status: GovernanceStatus;
  /** 管理层模式：显示原始枚举值 */
  showRaw?: boolean;
  className?: string;
}

const statusStyles: Record<GovernanceStatus, string> = {
  draft: 'bg-gray-100 text-gray-600 border-gray-200',
  review_pending: 'bg-blue-50 text-blue-700 border-blue-200',
  revision_required: 'bg-amber-50 text-amber-700 border-amber-200',
  council_pending: 'bg-purple-50 text-purple-700 border-purple-200',
  active: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  critic_unavailable: 'bg-orange-50 text-orange-700 border-orange-200',
  governance_blocked: 'bg-red-50 text-red-700 border-red-200',
};

/** 活跃状态脉冲指示 */
const pulseStatuses: GovernanceStatus[] = [
  'review_pending',
  'council_pending',
];

export function GovernanceStatusBadge({
  status,
  showRaw = false,
  className,
}: GovernanceStatusBadgeProps) {
  const label = governanceStatusLabels[status] ?? status;
  const hasPulse = pulseStatuses.includes(status);

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5',
        'text-xs font-semibold leading-tight transition-colors',
        statusStyles[status],
        className,
      )}
    >
      {hasPulse && (
        <span
          className="h-1.5 w-1.5 rounded-full bg-current"
          style={{
            animation: 'pulse 2s ease-in-out infinite',
          }}
        />
      )}
      <span>{label}</span>
      {showRaw && (
        <span className="ml-1 opacity-50 text-[10px]">({status})</span>
      )}
    </span>
  );
}
