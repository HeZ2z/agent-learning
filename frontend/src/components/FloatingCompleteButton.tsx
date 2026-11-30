import { ArrowRight } from 'lucide-react';

import { cn } from '../lib/cn';
import { Button } from './ui';

type FloatingCompleteButtonProps = {
  /** Whether the user can complete the current learning node */
  canCompleteLearning: boolean;
  /** Callback when the user clicks to complete learning */
  onCompleteLearning: () => Promise<void>;
  /** Whether the user can enter practice mode */
  canEnterPractice?: boolean;
  /** Link target when entering practice */
  practiceHref?: string;
  /** Whether a message is currently being sent (disables the button) */
  isSendingMessage: boolean;
};

/**
 * 固定悬浮在页面右下角的主操作按钮。
 *
 * 复用项目原有 Button 组件样式，仅位置改为 fixed 右下角。
 * 桌面端固定在右下角，移动端缩小间距以避免遮挡输入框。
 */
export function FloatingCompleteButton({
  canCompleteLearning,
  onCompleteLearning,
  canEnterPractice = false,
  practiceHref = '#/learn/practice',
  isSendingMessage,
}: FloatingCompleteButtonProps) {
  if (!canCompleteLearning && !canEnterPractice) return null;

  return (
    <div
      className={cn(
        'fixed z-40',
        'bottom-6 right-6',
        'max-sm:bottom-4 max-sm:right-4',
      )}
    >
      {canCompleteLearning ? (
        <Button
          type="button"
          size="sm"
          className="group rounded-lg bg-blue-600 px-4 py-2 text-xs !text-white shadow-md shadow-blue-100 hover:bg-blue-700"
          disabled={isSendingMessage}
          onClick={() => {
            void onCompleteLearning();
          }}
        >
          <span className="text-white">完成学习，进入练习</span>
          <ArrowRight
            aria-hidden="true"
            className="h-3.5 w-3.5 text-white transition-transform duration-200 group-hover:translate-x-1"
          />
        </Button>
      ) : (
        <a
          className="group inline-flex min-h-8 items-center justify-center gap-2 rounded-lg border border-blue-600 bg-blue-600 px-4 py-2 text-xs font-semibold !text-white shadow-md shadow-blue-100 transition-all duration-fast hover:border-blue-700 hover:bg-blue-700"
          href={practiceHref}
        >
          进入练习
          <ArrowRight
            aria-hidden="true"
            className="h-3.5 w-3.5 text-white transition-transform duration-200 group-hover:translate-x-1"
          />
        </a>
      )}
    </div>
  );
}
