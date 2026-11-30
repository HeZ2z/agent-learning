import {
  EXPLANATION_STYLE_OPTIONS,
  MAIN_PATH_MODULE_OPTIONS,
  PACE_OPTIONS,
  RESOURCE_TYPE_OPTIONS,
  STUCK_POINT_TYPE_OPTIONS,
  useProfilingForm,
} from '../hooks/useProfilingForm';
import type { LearningSessionView } from '../lib/types';
import {
  Button,
  StatusMessage,
  eyebrowClass,
  pageClass,
  pageCopyClass,
  pageLeadClass,
  pagePanelClass,
} from '../components/ui';
import { cn } from '../lib/cn';

type ProfilingPageProps = {
  learningSession: LearningSessionView;
  onSessionUpdated: (learningSession: LearningSessionView) => void;
};

const profilingFormClass = 'grid gap-4';
const profilingFieldsetClass = 'rounded-lg border border-slate-200 bg-white p-4';
const profilingLegendClass = 'px-2 text-base font-semibold text-slate-950';
const profilingHintClass = 'm-0 mb-3 text-sm text-slate-500';
const optionGroupClass = 'flex flex-wrap gap-2';
const hiddenOptionInputClass = 'sr-only';

function optionChipClass({
  disabled = false,
  selected = false,
}: {
  disabled?: boolean;
  selected?: boolean;
}) {
  return cn(
    'relative flex min-h-11 select-none items-center gap-2 rounded-md border px-3 py-2 text-sm transition-all duration-150 focus-within:ring-2 focus-within:ring-primary/30',
    selected
      ? 'scale-[1.02] border-primary bg-primary/10 font-semibold text-primary'
      : 'border-slate-200 bg-white text-slate-700',
    disabled
      ? 'cursor-not-allowed bg-slate-100 opacity-50 hover:scale-100'
      : 'cursor-pointer hover:scale-[1.05] hover:border-primary/40 hover:bg-slate-50',
  );
}

export function ProfilingPage({ learningSession, onSessionUpdated }: ProfilingPageProps) {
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

  return (
    <section className={pageClass}>
      <div className={pageLeadClass}>
        <p className={eyebrowClass}>建档</p>
        <h2 className="text-2xl font-semibold text-slate-950">学习画像初始化</h2>
        <p className={pageCopyClass}>
          请完成以下问卷，帮助系统了解当前备考状态，生成初始学习画像。
        </p>
      </div>

      <div className={cn(pagePanelClass, profilingFormClass)}>
        <fieldset className={profilingFieldsetClass}>
          <legend className={profilingLegendClass}>薄弱模块</legend>
          <p className={profilingHintClass}>选择认为需要加强的知识模块。</p>
          <div className={optionGroupClass}>
            {MAIN_PATH_MODULE_OPTIONS.map((opt) => (
              <label
                key={opt.value}
                className={optionChipClass({
                  disabled: !opt.available,
                  selected: weakModules.includes(opt.value),
                })}
              >
                <input
                  checked={weakModules.includes(opt.value)}
                  className={hiddenOptionInputClass}
                  disabled={!opt.available}
                  type="checkbox"
                  value={opt.value}
                  onChange={(e) => {
                    if (e.target.checked) {
                      setWeakModules((current) => [...current, opt.value]);
                    } else {
                      setWeakModules((current) => current.filter((m) => m !== opt.value));
                    }
                  }}
                />
                {opt.label}
                {opt.available ? null : <small className="text-xs text-slate-500">（暂未开放）</small>}
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset className={profilingFieldsetClass}>
          <legend className={profilingLegendClass}>舒适模块</legend>
          <p className={profilingHintClass}>选择自认为掌握较好的模块（可选）。</p>
          <div className={optionGroupClass}>
            {MAIN_PATH_MODULE_OPTIONS.map((opt) => (
              <label
                key={opt.value}
                className={optionChipClass({
                  selected: comfortableModules.includes(opt.value),
                })}
              >
                <input
                  checked={comfortableModules.includes(opt.value)}
                  className={hiddenOptionInputClass}
                  type="checkbox"
                  value={opt.value}
                  onChange={() =>
                    setComfortableModules((current) =>
                      current.includes(opt.value)
                        ? current.filter((item) => item !== opt.value)
                        : [...current, opt.value],
                    )
                  }
                />
                {opt.label}
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset className={profilingFieldsetClass}>
          <legend className={profilingLegendClass}>卡点类型</legend>
          <p className={profilingHintClass}>选择在学习中遇到的主要困难类型。</p>
          <div className={optionGroupClass}>
            {STUCK_POINT_TYPE_OPTIONS.map((opt) => (
              <label
                key={opt.value}
                className={optionChipClass({
                  selected: stuckPointTypes.includes(opt.value),
                })}
              >
                <input
                  checked={stuckPointTypes.includes(opt.value)}
                  className={hiddenOptionInputClass}
                  type="checkbox"
                  value={opt.value}
                  onChange={() =>
                    setStuckPointTypes((current) =>
                      current.includes(opt.value)
                        ? current.filter((item) => item !== opt.value)
                        : [...current, opt.value],
                    )
                  }
                />
                {opt.label}
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset className={profilingFieldsetClass}>
          <legend className={profilingLegendClass}>资源偏好</legend>
          <p className={profilingHintClass}>选择偏好的学习资源类型。</p>
          <div className={optionGroupClass}>
            {RESOURCE_TYPE_OPTIONS.map((opt) => (
              <label
                key={opt.value}
                className={optionChipClass({
                  selected: preferredResourceTypes.includes(opt.value),
                })}
              >
                <input
                  checked={preferredResourceTypes.includes(opt.value)}
                  className={hiddenOptionInputClass}
                  type="checkbox"
                  value={opt.value}
                  onChange={() =>
                    setPreferredResourceTypes((current) =>
                      current.includes(opt.value)
                        ? current.filter((item) => item !== opt.value)
                        : [...current, opt.value],
                    )
                  }
                />
                {opt.label}
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset className={profilingFieldsetClass}>
          <legend className={profilingLegendClass}>学习节奏</legend>
          <div className={optionGroupClass}>
            {PACE_OPTIONS.map((opt) => (
              <label
                key={opt.value}
                className={optionChipClass({
                  selected: pace === opt.value,
                })}
              >
                <input
                  checked={pace === opt.value}
                  className={hiddenOptionInputClass}
                  name="pace"
                  type="radio"
                  value={opt.value}
                  onChange={(e) => setPace(e.target.value)}
                />
                {opt.label}
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset className={profilingFieldsetClass}>
          <legend className={profilingLegendClass}>讲解风格偏好</legend>
          <div className={optionGroupClass}>
            {EXPLANATION_STYLE_OPTIONS.map((opt) => (
              <label
                key={opt.value}
                className={optionChipClass({
                  selected: explanationStyle === opt.value,
                })}
              >
                <input
                  checked={explanationStyle === opt.value}
                  className={hiddenOptionInputClass}
                  name="explanationStyle"
                  type="radio"
                  value={opt.value}
                  onChange={(e) => setExplanationStyle(e.target.value)}
                />
                {opt.label}
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset className={profilingFieldsetClass}>
          <legend className={profilingLegendClass}>每日可用时长（分钟）</legend>
          <input
            className="w-full rounded-md border border-slate-200 bg-white px-3 py-2 text-base text-slate-900 transition focus:border-primary focus:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-primary/20"
            max={600}
            min={0}
            type="number"
            value={dailyMinutes ?? ''}
            onChange={(e) => {
              const val = e.target.value === '' ? null : Number(e.target.value);
              setDailyMinutes(val);
            }}
          />
        </fieldset>

        <fieldset className={profilingFieldsetClass}>
          <legend className={profilingLegendClass}>补充说明</legend>
          <textarea
            className="min-h-20 w-full resize-y rounded-md border border-slate-200 bg-white px-3 py-2 text-base text-slate-900 transition focus:border-primary focus:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-primary/20"
            maxLength={1000}
            placeholder="可选：补充其他信息（最多 1000 字）"
            rows={3}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </fieldset>

        <Button
          disabled={isSubmitting || weakModules.length === 0}
          type="button"
          onClick={() => {
            void handleSubmit(sessionId, onSessionUpdated);
          }}
        >
          {isSubmitting ? '正在生成画像...' : '提交建档'}
        </Button>

        {errorText ? (
          <StatusMessage tone="danger">
            {errorText}
          </StatusMessage>
        ) : null}
      </div>
    </section>
  );
}
