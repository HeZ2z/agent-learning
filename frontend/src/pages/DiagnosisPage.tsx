import * as RadioGroup from '@radix-ui/react-radio-group';

import { useDiagnosis } from '../hooks/useDiagnosis';
import { useQuestionStepper } from '../hooks/useQuestionStepper';
import type {
  DiagnosisQuestionItem,
  LearningSessionView,
} from '../lib/types';

type DiagnosisPageProps = {
  learningSession: LearningSessionView;
  onSessionUpdated: (learningSession: LearningSessionView) => void;
};

// ── Question card ──

function QuestionCard({
  question,
  selectedValue,
  onChange,
}: {
  question: DiagnosisQuestionItem;
  selectedValue: string | null;
  onChange: (value: string) => void;
}) {
  return (
    <fieldset className="border-0 p-0 m-0">
      <legend className="mb-4">
        <span className="text-[var(--font-size-lg)] font-bold text-text leading-tight">{question.prompt}</span>
        {question.difficulty !== 'easy' ? (
          <span
            className={`ml-2 px-2 py-0.5 text-xs font-bold rounded-pill inline-block ${
              question.difficulty === 'medium'
                ? 'bg-[var(--color-primary-soft)] text-primary'
                : 'bg-[var(--color-danger-soft)] text-[var(--color-danger)]'
            }`}
          >
            {question.difficulty === 'medium' ? '中等' : '较难'}
          </span>
        ) : null}
      </legend>
      <RadioGroup.Root
        className="flex flex-col gap-3"
        value={selectedValue || ''}
        onValueChange={onChange}
        aria-label="选项列表"
      >
        {question.options.map((opt) => {
          const isSelected = selectedValue === opt.value;
          return (
            <div key={opt.value} className="flex items-center">
              <RadioGroup.Item
                value={opt.value}
                id={`opt-${question.questionId}-${opt.value}`}
                aria-label={`${opt.value}. ${opt.label}`}
                className={`
                  w-full flex items-center gap-3 p-4 min-h-[44px] rounded-card border text-left cursor-pointer transition-all duration-fast outline-none
                  focus-visible:ring-2 focus-visible:ring-primary/20 focus-visible:border-primary
                  ${
                    isSelected
                      ? 'bg-[var(--color-primary-soft)] border-primary'
                      : 'bg-surface border-border hover:bg-[var(--color-surface-muted)]'
                  }
                `}
              >
                <div className="flex items-center justify-center w-5 h-5 rounded-full border border-border bg-white shrink-0">
                  <RadioGroup.Indicator className="w-2.5 h-2.5 rounded-full bg-primary" />
                </div>
                <span className="font-semibold text-text">{opt.value}.</span>
                <span className="text-text">{opt.label}</span>
              </RadioGroup.Item>
            </div>
          );
        })}
      </RadioGroup.Root>
    </fieldset>
  );
}

// ── Question tracker dots ──

function QuestionTracker({
  questions,
  currentIndex,
  answers,
  onJump,
}: {
  questions: DiagnosisQuestionItem[];
  currentIndex: number;
  answers: Record<string, string>;
  onJump: (index: number) => void;
}) {
  return (
    <nav className="flex flex-wrap gap-2" aria-label="题目导航">
      {questions.map((trackerQuestion, i) => {
        const isAnswered = Boolean(answers[trackerQuestion.questionId]);
        const isCurrent = i === currentIndex;

        let dotClass: string;
        if (isCurrent) {
          dotClass = 'bg-primary text-white border-primary';
        } else if (isAnswered) {
          dotClass = 'bg-[var(--color-surface-muted)] text-text border-transparent';
        } else {
          dotClass = 'bg-transparent text-[var(--color-amber)] border-dashed border-[var(--color-amber)]';
        }

        let label = `第 ${i + 1} 题`;
        if (isCurrent) {
          label += '（当前）';
        }
        if (isAnswered) {
          label += '（已作答）';
        } else {
          label += '（未作答）';
        }

        return (
          <button
            key={trackerQuestion.questionId}
            className={`
              w-11 h-11 flex items-center justify-center border text-sm font-semibold rounded-pill cursor-pointer transition-all duration-fast shrink-0 outline-none focus-visible:ring-2 focus-visible:ring-primary/20
              ${dotClass}
            `}
            type="button"
            aria-label={label}
            aria-current={isCurrent ? 'step' : undefined}
            onClick={() => onJump(i)}
          >
            {i + 1}
          </button>
        );
      })}
    </nav>
  );
}

// ── DiagnosisPage ──

export function DiagnosisPage({
  learningSession,
  onSessionUpdated,
}: DiagnosisPageProps) {
  const sessionId = learningSession.sessionId;

  const {
    pageState,
    answers,
    isSubmitting,
    errorText,
    setAnswer,
    handleSubmit,
  } = useDiagnosis(sessionId);

  const questions = pageState.status === 'ready' ? pageState.questions : [];
  const total = questions.length;

  const {
    currentIndex,
    next,
    prev,
    jumpTo,
    isFirst,
    isLast,
  } = useQuestionStepper(total);

  if (pageState.status === 'loading') {
    return (
      <section className="grid gap-4">
        <div className="p-4 border border-border rounded-card bg-[var(--color-surface-muted)] grid gap-3">
          <p className="m-0 text-[var(--color-text-muted)] text-[var(--font-size-base)] font-semibold">快速诊断</p>
          <h2 className="text-xl font-bold text-text m-0">能力摸底</h2>
        </div>
        <p className="m-0 text-[var(--color-text-muted)]">正在加载诊断题目...</p>
      </section>
    );
  }

  if (pageState.status === 'error') {
    return (
      <section className="grid gap-4">
        <div className="p-4 border border-border rounded-card bg-[var(--color-surface-muted)] grid gap-3">
          <p className="m-0 text-[var(--color-text-muted)] text-[var(--font-size-base)] font-semibold">快速诊断</p>
          <h2 className="text-xl font-bold text-text m-0">能力摸底</h2>
        </div>
        <p aria-live="polite" className="p-4 border border-[var(--color-danger)] rounded-card bg-[var(--color-danger-soft)] text-[var(--color-danger)] m-0">
          {pageState.errorText}
        </p>
      </section>
    );
  }

  const question = questions[currentIndex];
  const unansweredCount = questions.filter(
    (q) => answers[q.questionId] == null || answers[q.questionId] === '',
  ).length;
  const hasUnanswered = unansweredCount > 0;

  return (
    <section className="grid gap-4">
      <div className="p-4 border border-border rounded-card bg-[var(--color-surface-muted)] grid gap-3">
        <p className="m-0 text-[var(--color-text-muted)] text-[var(--font-size-base)] font-semibold">快速诊断</p>
        <h2 className="text-xl font-bold text-text m-0">能力摸底</h2>
        <p className="m-0 text-[var(--color-text-muted)]">
          第 {currentIndex + 1} / {total} 题 — 请完成以下单选题。
        </p>
      </div>

      {/* ── Question tracker ── */}
      <QuestionTracker
        questions={questions}
        currentIndex={currentIndex}
        answers={answers}
        onJump={jumpTo}
      />

      {/* ── Progress bar ── */}
      <div className="h-1.5 w-full bg-border rounded-pill overflow-hidden">
        <div
          className="h-full bg-primary origin-left transition-transform duration-normal"
          style={{ transform: `scaleX(${(currentIndex + 1) / total})` }}
        />
      </div>

      {/* ── Current question ── */}
      <div className="p-4 border border-border rounded-card bg-surface grid gap-4">
        <QuestionCard
          key={question.questionId}
          question={question}
          selectedValue={answers[question.questionId] ?? null}
          onChange={(value) => setAnswer(question.questionId, value)}
        />

        <div className="flex flex-col gap-2 mt-2">
          <div className="flex items-center justify-between gap-4">
            <button
              className="min-h-9 px-3.5 py-1.5 border border-[var(--color-border-strong)] rounded-btn text-text bg-white font-semibold cursor-pointer transition-all duration-fast hover:bg-[var(--color-surface-muted)] disabled:text-[var(--color-disabled)] disabled:border-border disabled:cursor-not-allowed"
              disabled={isFirst}
              type="button"
              onClick={prev}
            >
              上一题
            </button>

            {isLast ? (
              <button
                className="min-h-10 px-3.5 py-2 border border-primary rounded-btn text-white bg-primary font-semibold cursor-pointer transition-all duration-fast hover:bg-primary-hover active:scale-[0.98] disabled:bg-[var(--color-disabled)] disabled:border-[var(--color-disabled)] disabled:cursor-not-allowed disabled:transform-none disabled:shadow-none shadow-[0_4px_14px_rgba(36,87,214,0.25)]"
                disabled={isSubmitting || hasUnanswered}
                type="button"
                onClick={() => {
                  void handleSubmit(sessionId, onSessionUpdated);
                }}
              >
                {isSubmitting ? '正在提交...' : '提交诊断'}
              </button>
            ) : (
              <button
                className="min-h-10 px-3.5 py-2 border border-primary rounded-btn text-white bg-primary font-semibold cursor-pointer transition-all duration-fast hover:bg-primary-hover active:scale-[0.98] shadow-[0_4px_14px_rgba(36,87,214,0.25)]"
                type="button"
                onClick={next}
              >
                下一题
              </button>
            )}
          </div>
          {isLast && hasUnanswered ? (
            <p className="m-0 text-xs text-[var(--color-danger)] text-right">
              还有 {unansweredCount} 道题未作答，请返回补答。
            </p>
          ) : null}
        </div>
      </div>

      {errorText ? (
        <p aria-live="polite" className="p-4 border border-[var(--color-danger)] rounded-card bg-[var(--color-danger-soft)] text-[var(--color-danger)] m-0">
          {errorText}
        </p>
      ) : null}
    </section>
  );
}
