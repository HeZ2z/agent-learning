import { useState } from 'react';

import { submitNodeFeedback } from '../lib/api/learning';
import type {
  FeedbackStateView,
  LearningSessionView,
  NodeFeedbackRequest,
} from '../lib/types';
import { Dialog } from './Dialog';
import { Button, StatusMessage } from './ui';

type Props = {
  feedbackState: FeedbackStateView;
  learningSession: LearningSessionView;
  onCompleted: () => void;
  onClose: () => void;
};

export function NodeFeedbackModal({
  feedbackState,
  learningSession,
  onCompleted,
  onClose,
}: Props) {
  const [selfAssessedMastery, setSelfAssessedMastery] = useState('');
  const [helpRequest, setHelpRequest] = useState<string | null>(null);
  const [timeSpentMinutes, setTimeSpentMinutes] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);
  const [showSuccess, setShowSuccess] = useState(false);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();

    if (!selfAssessedMastery) return;

    setIsSubmitting(true);
    setErrorText(null);

    const pack = learningSession.currentLearningPack;
    if (!pack) {
      setErrorText('当前学习包缺失，无法提交节点反馈。');
      setIsSubmitting(false);
      return;
    }

    const minutes = timeSpentMinutes ? parseInt(timeSpentMinutes, 10) : 0;
    const payload: NodeFeedbackRequest = {
      learningPathNodeId: pack.learningPathNodeId,
      selfAssessedMastery,
      helpRequest,
      timeSpentSeconds: minutes > 0 ? minutes * 60 : null,
      resourceCompletion: {},
      resourceFeedback: [],
    };

    const result = await submitNodeFeedback(learningSession.sessionId, payload);

    if (result.error) {
      setErrorText(result.error.message);
      setIsSubmitting(false);
      return;
    }

    setShowSuccess(true);

    setTimeout(() => {
      onCompleted();
    }, 1200);
  }

  const { summary } = feedbackState;

  return (
    <Dialog
      open={true}
      onClose={isSubmitting ? () => {} : onClose}
      title="提交节点反馈"
      description="提交反馈后将结束当前学习节点。"
      footer={
        showSuccess ? undefined : (
          <>
            <Button
              type="button"
              disabled={isSubmitting}
              variant="secondary"
              onClick={onClose}
            >
              取消
            </Button>
            <Button
              type="submit"
              form="node-feedback-form"
              disabled={isSubmitting || !selfAssessedMastery}
            >
              {isSubmitting ? '提交中...' : '提交反馈'}
            </Button>
          </>
        )
      }
    >
      {showSuccess ? (
        <div className="px-4 py-8 text-center">
          <p className="m-0 text-xl font-bold text-teal-600">已提交</p>
        </div>
      ) : (
        <>
          <section className="mb-5 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <dl className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">学习节点</dt>
                <dd className="mt-1 text-sm font-medium text-slate-900">{summary.nodeTitle}</dd>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">代码实操</dt>
                <dd className="mt-1 text-sm font-medium text-slate-900">{summary.codeLabTitle}</dd>
              </div>
            </dl>
            <p className="mt-2 text-sm text-slate-500">{summary.resultText}</p>
          </section>

          <form
            id="node-feedback-form"
            className="grid gap-4"
            onSubmit={(e) => {
              void handleSubmit(e);
            }}
          >
            <label className="grid gap-2 text-base font-semibold text-slate-900">
              自评掌握程度
              <select
                className="min-h-11 w-full rounded-md border border-slate-200 bg-white px-3 py-2 text-base font-normal text-slate-900 transition focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20"
                value={selfAssessedMastery}
                onChange={(e) => setSelfAssessedMastery(e.target.value)}
                required
              >
                <option value="">请选择</option>
                <option value="well_understood">已完全掌握</option>
                <option value="mostly_understood">基本掌握</option>
                <option value="needs_more_practice">需要更多练习</option>
                <option value="not_understood">仍未理解</option>
              </select>
            </label>

            <label className="grid gap-2 text-base font-semibold text-slate-900">
              是否需要更多帮助
              <select
                className="min-h-11 w-full rounded-md border border-slate-200 bg-white px-3 py-2 text-base font-normal text-slate-900 transition focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20"
                value={helpRequest ?? ''}
                onChange={(e) => setHelpRequest(e.target.value || null)}
              >
                <option value="">不需要</option>
                <option value="want_more_step_by_step">
                  希望有更详细的步骤讲解
                </option>
                <option value="want_alternative_explanation">
                  希望能用其他方式解释
                </option>
                <option value="other">其他</option>
              </select>
            </label>

            <label className="grid gap-2 text-base font-semibold text-slate-900">
              花费时间（分钟）
              <input
                className="min-h-11 w-full rounded-md border border-slate-200 bg-white px-3 py-2 text-base font-normal text-slate-900 transition focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20"
                type="number"
                min="0"
                value={timeSpentMinutes}
                onChange={(e) => setTimeSpentMinutes(e.target.value)}
              />
            </label>

            {errorText ? (
              <StatusMessage tone="danger">{errorText}</StatusMessage>
            ) : null}
          </form>
        </>
      )}
    </Dialog>
  );
}
