import { useState } from 'react';

import { submitNodeFeedback } from '../lib/api/learning';
import type { LearningSessionView, NodeFeedbackRequest } from '../lib/types';
import { Button, StatusMessage } from './ui';

type NodeFeedbackFormProps = {
  learningSession: LearningSessionView;
  onCompleted: () => Promise<void>;
};

export function NodeFeedbackForm({
  learningSession,
  onCompleted,
}: NodeFeedbackFormProps) {
  const [selfAssessedMastery, setSelfAssessedMastery] = useState('');
  const [helpRequest, setHelpRequest] = useState('none');
  const [timeSpentMinutes, setTimeSpentMinutes] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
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
      selfAssessedMastery: selfAssessedMastery,
      helpRequest: helpRequest || null,
      timeSpentSeconds: minutes > 0 ? minutes * 60 : null,
      resourceCompletion: {},
      resourceFeedback: [],
    };

    const result = await submitNodeFeedback(learningSession.sessionId, payload);

    if (result.error) {
      setErrorText(result.error.message);
      setIsSubmitting(false);
    } else {
      try {
        await onCompleted();
      } catch (error) {
        setErrorText(error instanceof Error ? error.message : '刷新学习会话失败');
      } finally {
        setIsSubmitting(false);
      }
    }
  }

  return (
    <form
      className="node-feedback-form"
      onSubmit={(e) => {
        void handleSubmit(e);
      }}
    >
      <h3>节点反馈</h3>

      <label>
        自评掌握程度
        <select
          value={selfAssessedMastery}
          onChange={(e) => {
            setSelfAssessedMastery(e.target.value);
          }}
        >
          <option value="">请选择</option>
          <option value="well_understood">已完全掌握</option>
          <option value="mostly_understood">基本掌握</option>
          <option value="needs_more_practice">需要更多练习</option>
          <option value="not_understood">仍未理解</option>
        </select>
      </label>

      <label>
        是否需要更多帮助
        <select
          value={helpRequest}
          onChange={(e) => {
            setHelpRequest(e.target.value);
          }}
        >
          <option value="none">不需要</option>
          <option value="want_more_step_by_step">
            希望有更详细的步骤讲解
          </option>
          <option value="want_alternative_explanation">
            希望能用其他方式解释
          </option>
          <option value="other">其他</option>
        </select>
      </label>

      <label>
        花费时间（分钟）
        <input
          type="number"
          min="0"
          value={timeSpentMinutes}
          onChange={(e) => {
            setTimeSpentMinutes(e.target.value);
          }}
        />
      </label>

      {errorText ? (
        <StatusMessage tone="danger">{errorText}</StatusMessage>
      ) : null}
      <Button
        type="submit"
        disabled={isSubmitting || !selfAssessedMastery}
      >
        {isSubmitting ? '提交中...' : '提交反馈'}
      </Button>
    </form>
  );
}
