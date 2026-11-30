/**
 * GovernanceTimeline — 治理审阅时间线
 *
 * 学生层：只显示进度文案。
 * 摘要层：显示 Agent 级协作摘要。
 * 管理层：显示完整时间线和事件类型。
 */

import {
  FileText,
  Search,
  CheckCircle2,
  Users,
  Shield,
  Clock,
} from 'lucide-react';
import { cn } from '../../lib/cn';
import { governanceTimelineLabels } from '../../lib/labels';
import type { GovernanceTimelineEvent } from '../../lib/types';

interface GovernanceTimelineProps {
  events: GovernanceTimelineEvent[];
  visibility?: 'student' | 'summary' | 'admin';
  className?: string;
}

const eventIcons: Record<string, typeof FileText> = {
  review_created: FileText,
  critic_task_created: Search,
  critic_task_completed: CheckCircle2,
  council_task_created: Users,
  council_task_completed: Users,
  review_completed: Shield,
};

const eventColors: Record<string, string> = {
  review_created: 'text-gray-500 bg-gray-100',
  critic_task_created: 'text-blue-600 bg-blue-50',
  critic_task_completed: 'text-emerald-600 bg-emerald-50',
  council_task_created: 'text-purple-600 bg-purple-50',
  council_task_completed: 'text-purple-600 bg-purple-50',
  review_completed: 'text-emerald-600 bg-emerald-50',
};

function formatRelativeTime(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const seconds = Math.floor(diff / 1000);
  if (seconds < 60) return '刚刚';
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  return `${Math.floor(hours / 24)} 天前`;
}

export function GovernanceTimeline({
  events,
  visibility = 'summary',
  className,
}: GovernanceTimelineProps) {
  if (events.length === 0) return null;

  return (
    <div className={cn('grid gap-0', className)}>
      {events.map((event, i) => {
        const Icon = eventIcons[event.eventType] ?? Clock;
        const colorClass = eventColors[event.eventType] ?? 'text-gray-500 bg-gray-100';
        const label =
          governanceTimelineLabels[event.eventType] ?? event.eventType;
        const isLast = i === events.length - 1;

        return (
          <div key={`${event.eventType}-${i}`} className="flex gap-3">
            {/* Vertical connector line */}
            <div className="flex flex-col items-center">
              <div
                className={cn(
                  'grid h-7 w-7 shrink-0 place-items-center rounded-full',
                  colorClass,
                )}
              >
                <Icon aria-hidden="true" className="h-3.5 w-3.5" />
              </div>
              {!isLast && (
                <div className="w-px flex-1 bg-gray-200" />
              )}
            </div>

            {/* Content */}
            <div className={cn('pb-4 min-w-0', isLast && 'pb-0')}>
              <div className="flex items-baseline gap-2">
                <span className="text-xs font-bold text-gray-800">
                  {label}
                </span>
                <span className="text-[10px] text-gray-400">
                  {formatRelativeTime(event.createdAt)}
                </span>
              </div>
              {/* Student layer: skip message detail */}
              {visibility !== 'student' && (
                <p className="m-0 mt-0.5 text-xs leading-relaxed text-gray-500">
                  {event.summary}
                </p>
              )}
              {/* Admin layer: show event type */}
              {visibility === 'admin' && (
                <span className="font-mono text-[10px] text-gray-400">
                  {event.eventType}
                </span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
