import { useState } from 'react';

import {
  EXPLANATION_STYLE_OPTIONS,
  MAIN_PATH_MODULE_OPTIONS,
  PACE_OPTIONS,
  RESOURCE_TYPE_OPTIONS,
  STUCK_POINT_TYPE_OPTIONS,
  useProfilingForm,
} from '../hooks/useProfilingForm';
import type { LearningSessionView } from '../lib/types';
import { Button } from './ui';

type Props = {
  learningSession: LearningSessionView;
  onSessionUpdated: (session: LearningSessionView) => void;
};

const STEP_LABELS = ['知识模块', '学习卡点', '学习偏好', '补充确认'] as const;

export function ProfilingWizard({ learningSession, onSessionUpdated }: Props) {
  const sessionId = learningSession.sessionId;

  const {
    weakModules,
    comfortableModules,
    stuckPointTypes,
    preferredResourceTypes,
    pace,
    explanationStyle,
    dailyMinutes,
    notes,
    isSubmitting,
    errorText,
    setWeakModules,
    setComfortableModules,
    setStuckPointTypes,
    setPreferredResourceTypes,
    setPace,
    setExplanationStyle,
    setDailyMinutes,
    setNotes,
    handleSubmit,
  } = useProfilingForm();

  const [step, setStep] = useState(1);

  function toggleArray(
    setter: React.Dispatch<React.SetStateAction<string[]>>,
    value: string,
  ) {
    setter((current) =>
      current.includes(value)
        ? current.filter((item) => item !== value)
        : [...current, value],
    );
  }

  function toModuleLabels(values: string[]): string {
    return values
      .map((v) => MAIN_PATH_MODULE_OPTIONS.find((o) => o.value === v)?.label ?? v)
      .join('、') || '未选择';
  }

  function toStuckPointLabels(values: string[]): string {
    return values
      .map((v) => STUCK_POINT_TYPE_OPTIONS.find((o) => o.value === v)?.label ?? v)
      .join('、') || '未选择';
  }

  function toResourceLabels(values: string[]): string {
    return values
      .map((v) => RESOURCE_TYPE_OPTIONS.find((o) => o.value === v)?.label ?? v)
      .join('、') || '未选择';
  }

  function canProceed(): boolean {
    switch (step) {
      case 1:
        return weakModules.length > 0;
      case 2:
        return true; // 卡点类型和资源偏好都是可选的
      case 3:
        return true;
      default:
        return true;
    }
  }

  return (
    <section className="grid gap-6 max-w-2xl mx-auto w-full">
      {/* ── Page Header ── */}
      <div className="p-6 border border-border rounded-card bg-surface-muted grid gap-3">
        <p className="m-0 text-text-muted text-sm font-semibold tracking-wider uppercase">建档</p>
        <h2 className="text-xl font-bold text-text m-0">学习画像初始化</h2>
        <p className="m-0 text-text-muted text-sm leading-relaxed">
          请完成以下问卷，帮助系统了解当前备考状态，生成初始学习画像。
        </p>
      </div>

      {/* ── Step progress ── */}
      <nav className="flex items-center justify-between border border-border rounded-card bg-surface p-4" aria-label="建档步骤">
        {STEP_LABELS.map((label, i) => {
          const s = i + 1;
          const isActive = s === step;
          const isDone = s < step;
          return (
            <div
              key={s}
              className="flex items-center gap-2"
              aria-current={isActive ? 'step' : undefined}
            >
              <span
                className={`
                  flex items-center justify-center w-6 h-6 rounded-full text-xs font-bold transition-all duration-fast
                  ${
                    isActive
                      ? 'bg-primary text-white scale-110 shadow-sm font-extrabold'
                      : isDone
                        ? 'bg-primary-soft text-primary'
                        : 'bg-surface-muted border border-border text-text-muted'
                  }
                `}
              >
                {isDone ? '✓' : s}
              </span>
              <span
                className={`
                  text-sm font-semibold hidden sm:inline
                  ${isActive ? 'text-text' : 'text-text-muted'}
                `}
              >
                {label}
              </span>
            </div>
          );
        })}
      </nav>

      {/* ── Step Content ── */}
      <div className="p-6 border border-border rounded-card bg-surface grid gap-6">
        {/* ── Step 1: Knowledge modules with Segmented Controls ── */}
        {step === 1 && (
          <fieldset className="border-0 p-0 m-0 grid gap-4">
            <legend className="text-base font-bold text-text mb-1">知识模块掌握度</legend>
            <p className="text-sm text-text-muted m-0">请评估你对各知识模块的掌握情况。系统将依据此评估生成初始学习画像。</p>
            <div className="grid gap-3 mt-2">
              {MAIN_PATH_MODULE_OPTIONS.map((opt) => {
                const isWeak = weakModules.includes(opt.value);
                const isComfort = comfortableModules.includes(opt.value);
                const currentStatus = isWeak ? 'weak' : isComfort ? 'comfort' : 'normal';

                return (
                  <div
                    key={opt.value}
                    className={`
                      flex flex-col sm:flex-row sm:items-center justify-between p-4 rounded-card border transition-all duration-fast gap-4
                      ${
                        isWeak
                          ? 'border-primary/30 bg-primary-soft/10'
                          : isComfort
                            ? 'border-teal/30 bg-teal-soft/10'
                            : 'border-border bg-surface'
                      }
                    `}
                  >
                    <div className="flex flex-col">
                      <span className="text-text font-semibold text-sm">{opt.label}</span>
                      {!opt.available && (
                        <span className="text-text-muted text-xs mt-1">（主学习路径暂未开放薄弱状态）</span>
                      )}
                    </div>
                    
                    <div className="flex gap-1 bg-surface-muted p-1 rounded-btn border border-border self-start sm:self-center">
                      <button
                        type="button"
                        disabled={!opt.available}
                        onClick={() => {
                          setWeakModules((c) => [...c.filter((item) => item !== opt.value), opt.value]);
                          setComfortableModules((c) => c.filter((item) => item !== opt.value));
                        }}
                        className={`
                          px-3 py-1.5 text-xs font-semibold rounded-btn transition-all duration-fast cursor-pointer select-none
                          ${
                            currentStatus === 'weak'
                              ? 'bg-primary text-white shadow-sm'
                              : opt.available
                                ? 'text-text-muted hover:bg-surface hover:text-text'
                                : 'text-text-muted/40 cursor-not-allowed'
                          }
                        `}
                      >
                        薄弱
                      </button>
                      
                      <button
                        type="button"
                        onClick={() => {
                          setWeakModules((c) => c.filter((item) => item !== opt.value));
                          setComfortableModules((c) => c.filter((item) => item !== opt.value));
                        }}
                        className={`
                          px-3 py-1.5 text-xs font-semibold rounded-btn transition-all duration-fast cursor-pointer select-none
                          ${
                            currentStatus === 'normal'
                              ? 'bg-surface text-text shadow-sm border border-border/10'
                              : 'text-text-muted hover:bg-surface hover:text-text'
                          }
                        `}
                      >
                        普通
                      </button>
                      
                      <button
                        type="button"
                        onClick={() => {
                          setWeakModules((c) => c.filter((item) => item !== opt.value));
                          setComfortableModules((c) => [...c.filter((item) => item !== opt.value), opt.value]);
                        }}
                        className={`
                          px-3 py-1.5 text-xs font-semibold rounded-btn transition-all duration-fast cursor-pointer select-none
                          ${
                            currentStatus === 'comfort'
                              ? 'bg-teal text-white shadow-sm'
                              : 'text-text-muted hover:bg-surface hover:text-text'
                          }
                        `}
                      >
                        舒适
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </fieldset>
        )}

        {/* ── Step 2: Stuck points + resource preferences ── */}
        {step === 2 && (
          <div className="grid gap-6">
            <fieldset className="border-0 p-0 m-0 grid gap-3">
              <legend className="text-base font-bold text-text mb-1">卡点类型</legend>
              <p className="text-sm text-text-muted m-0">选择在学习中遇到的主要困难类型。</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-1">
                {STUCK_POINT_TYPE_OPTIONS.map((opt) => {
                  const isChecked = stuckPointTypes.includes(opt.value);
                  return (
                    <label
                      key={opt.value}
                      className={`
                        flex items-center gap-3 p-4 min-h-[44px] rounded-card border text-left cursor-pointer transition-all duration-fast select-none
                        focus-within:ring-2 focus-within:ring-primary/20 focus-within:border-primary
                        ${
                          isChecked
                            ? 'bg-primary-soft border-primary'
                            : 'bg-surface border-border hover:bg-surface-muted'
                        }
                      `}
                    >
                      <input
                        checked={isChecked}
                        type="checkbox"
                        className="sr-only"
                        value={opt.value}
                        onChange={() => toggleArray(setStuckPointTypes, opt.value)}
                      />
                      <div className="flex items-center justify-center w-5 h-5 rounded border border-border bg-white shrink-0 transition-all duration-fast">
                        {isChecked && (
                          <span className="text-primary text-xs font-bold">✓</span>
                        )}
                      </div>
                      <span className="text-text font-semibold text-sm">{opt.label}</span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            <fieldset className="border-0 p-0 m-0 grid gap-3">
              <legend className="text-base font-bold text-text mb-1">资源偏好</legend>
              <p className="text-sm text-text-muted m-0">选择偏好的学习资源类型。</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-1">
                {RESOURCE_TYPE_OPTIONS.map((opt) => {
                  const isChecked = preferredResourceTypes.includes(opt.value);
                  return (
                    <label
                      key={opt.value}
                      className={`
                        flex items-center gap-3 p-4 min-h-[44px] rounded-card border text-left cursor-pointer transition-all duration-fast select-none
                        focus-within:ring-2 focus-within:ring-primary/20 focus-within:border-primary
                        ${
                          isChecked
                            ? 'bg-primary-soft border-primary'
                            : 'bg-surface border-border hover:bg-surface-muted'
                        }
                      `}
                    >
                      <input
                        checked={isChecked}
                        type="checkbox"
                        className="sr-only"
                        value={opt.value}
                        onChange={() => toggleArray(setPreferredResourceTypes, opt.value)}
                      />
                      <div className="flex items-center justify-center w-5 h-5 rounded border border-border bg-white shrink-0 transition-all duration-fast">
                        {isChecked && (
                          <span className="text-primary text-xs font-bold">✓</span>
                        )}
                      </div>
                      <span className="text-text font-semibold text-sm">{opt.label}</span>
                    </label>
                  );
                })}
              </div>
            </fieldset>
          </div>
        )}

        {/* ── Step 3: Learning preferences ── */}
        {step === 3 && (
          <div className="grid gap-6">
            <fieldset className="border-0 p-0 m-0 grid gap-3">
              <legend className="text-base font-bold text-text mb-1">学习节奏</legend>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {PACE_OPTIONS.map((opt) => {
                  const isChecked = pace === opt.value;
                  return (
                    <label
                      key={opt.value}
                      className={`
                        flex items-center gap-3 p-4 min-h-[44px] rounded-card border text-left cursor-pointer transition-all duration-fast select-none
                        focus-within:ring-2 focus-within:ring-primary/20 focus-within:border-primary
                        ${
                          isChecked
                            ? 'bg-primary-soft border-primary'
                            : 'bg-surface border-border hover:bg-surface-muted'
                        }
                      `}
                    >
                      <input
                        checked={isChecked}
                        name="pace"
                        type="radio"
                        className="sr-only"
                        value={opt.value}
                        onChange={(e) => setPace(e.target.value)}
                      />
                      <div className="flex items-center justify-center w-5 h-5 rounded-full border border-border bg-white shrink-0 transition-all duration-fast">
                        {isChecked && (
                          <div className="w-2.5 h-2.5 rounded-full bg-primary" />
                        )}
                      </div>
                      <span className="text-text font-semibold text-sm">{opt.label}</span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            <fieldset className="border-0 p-0 m-0 grid gap-3">
              <legend className="text-base font-bold text-text mb-1">讲解风格偏好</legend>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {EXPLANATION_STYLE_OPTIONS.map((opt) => {
                  const isChecked = explanationStyle === opt.value;
                  return (
                    <label
                      key={opt.value}
                      className={`
                        flex items-center gap-3 p-4 min-h-[44px] rounded-card border text-left cursor-pointer transition-all duration-fast select-none
                        focus-within:ring-2 focus-within:ring-primary/20 focus-within:border-primary
                        ${
                          isChecked
                            ? 'bg-primary-soft border-primary'
                            : 'bg-surface border-border hover:bg-surface-muted'
                        }
                      `}
                    >
                      <input
                        checked={isChecked}
                        name="explanationStyle"
                        type="radio"
                        className="sr-only"
                        value={opt.value}
                        onChange={(e) => setExplanationStyle(e.target.value)}
                      />
                      <div className="flex items-center justify-center w-5 h-5 rounded-full border border-border bg-white shrink-0 transition-all duration-fast">
                        {isChecked && (
                          <div className="w-2.5 h-2.5 rounded-full bg-primary" />
                        )}
                      </div>
                      <span className="text-text font-semibold text-sm">{opt.label}</span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            <div className="flex flex-col gap-2">
              <label className="text-sm font-semibold text-text" htmlFor="profiling-daily-minutes">
                每日可用时长（分钟）
              </label>
              <input
                id="profiling-daily-minutes"
                className="w-full max-w-[200px] h-11 px-3 py-2 border border-border rounded-btn bg-surface-muted text-text placeholder:text-text-muted/40 transition-all duration-fast outline-none hover:bg-surface hover:border-text-muted/50 focus-visible:ring-2 focus-visible:ring-primary/20 focus-visible:border-primary focus-visible:bg-surface disabled:opacity-50 disabled:cursor-not-allowed"
                max={600}
                min={0}
                type="number"
                value={dailyMinutes ?? ''}
                onChange={(e) => {
                  setDailyMinutes(e.target.value === '' ? null : Number(e.target.value));
                }}
              />
            </div>
          </div>
        )}

        {/* ── Step 4: Review + notes + submit ── */}
        {step === 4 && (
          <div className="grid gap-6">
            <div className="border border-border rounded-card bg-surface-muted p-5 grid gap-4">
              <h4 className="text-base font-bold text-text m-0">确认以下信息</h4>
              <dl className="grid gap-3 text-sm m-0">
                <div className="grid grid-cols-[100px_1fr] gap-2">
                  <dt className="text-text-muted">薄弱模块</dt>
                  <dd className="font-semibold text-text m-0">{toModuleLabels(weakModules)}</dd>
                </div>
                <div className="grid grid-cols-[100px_1fr] gap-2">
                  <dt className="text-text-muted">舒适模块</dt>
                  <dd className="font-semibold text-text m-0">{toModuleLabels(comfortableModules)}</dd>
                </div>
                <div className="grid grid-cols-[100px_1fr] gap-2">
                  <dt className="text-text-muted">卡点类型</dt>
                  <dd className="font-semibold text-text m-0">{toStuckPointLabels(stuckPointTypes)}</dd>
                </div>
                <div className="grid grid-cols-[100px_1fr] gap-2">
                  <dt className="text-text-muted">资源偏好</dt>
                  <dd className="font-semibold text-text m-0">{toResourceLabels(preferredResourceTypes)}</dd>
                </div>
                <div className="grid grid-cols-[100px_1fr] gap-2">
                  <dt className="text-text-muted">学习节奏</dt>
                  <dd className="font-semibold text-text m-0">{PACE_OPTIONS.find((o) => o.value === pace)?.label}</dd>
                </div>
                <div className="grid grid-cols-[100px_1fr] gap-2">
                  <dt className="text-text-muted">讲解风格</dt>
                  <dd className="font-semibold text-text m-0">{EXPLANATION_STYLE_OPTIONS.find((o) => o.value === explanationStyle)?.label}</dd>
                </div>
                <div className="grid grid-cols-[100px_1fr] gap-2">
                  <dt className="text-text-muted">每日时长</dt>
                  <dd className="font-semibold text-text m-0">{dailyMinutes ? `${dailyMinutes} 分钟` : '未指定'}</dd>
                </div>
              </dl>
            </div>

            <div className="flex flex-col gap-2">
              <label className="text-sm font-semibold text-text" htmlFor="profiling-notes">
                补充说明
              </label>
              <textarea
                id="profiling-notes"
                className="w-full min-h-[100px] p-3 border border-border rounded-btn bg-surface-muted text-text placeholder:text-text-muted/40 transition-all duration-fast outline-none hover:bg-surface hover:border-text-muted/50 focus-visible:ring-2 focus-visible:ring-primary/20 focus-visible:border-primary focus-visible:bg-surface disabled:opacity-50 disabled:cursor-not-allowed resize-y"
                maxLength={1000}
                placeholder="可选：补充其他信息（最多 1000 字）"
                rows={3}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </div>
          </div>
        )}
      </div>

      {/* ── Footer ── */}
      <div className="flex justify-between items-center">
        <div>
          {step > 1 && (
            <Button
              variant="secondary"
              disabled={isSubmitting}
              type="button"
              onClick={() => setStep((s) => s - 1)}
            >
              上一步
            </Button>
          )}
        </div>

        <div>
          {step < 4 ? (
            <Button
              disabled={!canProceed()}
              type="button"
              onClick={() => setStep((s) => s + 1)}
            >
              下一步
            </Button>
          ) : (
            <Button
              disabled={isSubmitting || weakModules.length === 0}
              type="button"
              onClick={() => {
                void handleSubmit(sessionId, onSessionUpdated);
              }}
            >
              {isSubmitting ? '正在生成画像...' : '提交建档'}
            </Button>
          )}
        </div>
      </div>

      {errorText ? (
        <p aria-live="polite" className="p-3 border border-danger rounded-card bg-danger-soft text-danger text-sm m-0">
          {errorText}
        </p>
      ) : null}
    </section>
  );
}
