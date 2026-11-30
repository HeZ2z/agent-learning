import { useCallback, useEffect, useMemo, useState } from 'react';

import { getNodePractice, postPracticeRun, submitPractice } from '../lib/api/learning';
import type { LearningSessionView, NodePracticeResponse, PracticeItemAnswer, PracticeRunResponse } from '../lib/types';
import { Button, StatusMessage, buttonVariants } from '../components/ui';
import { cn } from '../lib/cn';

type PathNodePracticePageProps = {
  learningSession: LearningSessionView | null;
  nodeId: string;
  onSessionUpdated: (session: LearningSessionView) => void;
};

type QuizResult = {
  score: number;
  nextNodeId: string | null;
  isPassing: boolean;
};

export function PathNodePracticePage({
  learningSession,
  nodeId,
  onSessionUpdated,
}: PathNodePracticePageProps) {
  const [practiceView, setPracticeView] = useState<NodePracticeResponse | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [codeInputs, setCodeInputs] = useState<Record<string, string>>({});
  const [result, setResult] = useState<QuizResult | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  // 运行尝试状态 — 按 itemId 隔离
  const [runResultByItemId, setRunResultByItemId] = useState<Record<string, PracticeRunResponse | null>>({});
  const [runningItemIds, setRunningItemIds] = useState<Set<string>>(new Set());
  const [runErrorByItemId, setRunErrorByItemId] = useState<Record<string, string>>({});
  // 记录用户是否已手动修改过代码（用于控制 starter_code 回填时机）
  // 当前未读取，待后续需要回填 guard 时取消注释并加入 useEffect

  const nodeTitle = useMemo(() => {
    const node = learningSession?.pathNodes?.find((item) => item.id === nodeId);
    return node?.title ?? '当前节点';
  }, [learningSession?.pathNodes, nodeId]);

  const sessionId = learningSession?.sessionId;

  useEffect(() => {
    if (!sessionId) {
      setLoading(false);
      return;
    }

    const sid = sessionId;
    let cancelled = false;

    async function load() {
      setLoading(true);
      setErrorText(null);

      const res = await getNodePractice(sid, nodeId);

      if (cancelled) return;

      if (res.error) {
        setErrorText(res.error.message);
        setPracticeView(null);
      } else {
        setPracticeView(res.data);
        setAnswers({});
        // 用 starterCode 预填 code_lab 的初始代码
        const initialCodeInputs: Record<string, string> = {};
        for (const item of res.data.items) {
          if (item.type === 'code_lab' && item.starterCode) {
            initialCodeInputs[item.id] = item.starterCode;
          }
        }
        setCodeInputs(initialCodeInputs);
        setResult(null);
        setRunResultByItemId({});
        setRunningItemIds(new Set());
        setRunErrorByItemId({});
      }

      setLoading(false);
    }

    void load();

    return () => {
      cancelled = true;
    };
  }, [sessionId, nodeId]);

  useEffect(() => {
    if (!result?.isPassing) return;

    const timerId = window.setTimeout(() => {
      window.location.hash = '#/path';
    }, 900);

    return () => window.clearTimeout(timerId);
  }, [nodeId, result]);

  const handleQuizAnswerChange = useCallback(
    (questionId: string, value: string) => {
      setAnswers((prev) => ({ ...prev, [questionId]: value }));
      setResult(null);
      setErrorText(null);
    },
    [],
  );

  const handleCodeChange = useCallback(
    (itemId: string, value: string) => {
      setCodeInputs((prev) => ({ ...prev, [itemId]: value }));
      setResult(null);
      setErrorText(null);
      // 修改代码时清除对应 item 的运行结果
      setRunResultByItemId((prev) => {
        if (!(itemId in prev)) return prev;
        const next = { ...prev };
        delete next[itemId];
        return next;
      });
      // 修改代码时清除对应 item 的运行错误
      setRunErrorByItemId((prev) => {
        if (!(itemId in prev)) return prev;
        const next = { ...prev };
        delete next[itemId];
        return next;
      });
    },
    [],
  );

  async function handleRun(itemId: string) {
    if (!learningSession || !nodeId) return;
    if (runningItemIds.has(itemId)) return;

    // 清除该 item 之前的错误
    setRunErrorByItemId((prev) => {
      if (!(itemId in prev)) return prev;
      const next = { ...prev };
      delete next[itemId];
      return next;
    });
    setRunningItemIds(prev => new Set(prev).add(itemId));

    const code = codeInputs[itemId] ?? '';
    const res = await postPracticeRun(learningSession.sessionId, nodeId, {
      practiceItemId: itemId,
      code,
    });

    setRunningItemIds(prev => {
      const next = new Set(prev);
      next.delete(itemId);
      return next;
    });

    if (res.error) {
      setRunErrorByItemId(prev => ({ ...prev, [itemId]: res.error.message }));
      setRunResultByItemId(prev => ({ ...prev, [itemId]: null }));
      return;
    }

    setRunResultByItemId(prev => ({ ...prev, [itemId]: res.data }));
  }

  async function handleSubmit() {
    if (!practiceView || !learningSession || isSubmitting) return;

    setErrorText(null);
    setIsSubmitting(true);

    const items: PracticeItemAnswer[] = practiceView.items.map((item) => {
      if (item.type === 'practice_quiz') {
        return {
          itemId: item.id,
          type: item.type,
          answers: (item.questions ?? []).map((q) => ({
            questionId: q.questionId,
            answer: answers[q.questionId] ?? '',
          })),
        };
      }
      return {
        itemId: item.id,
        type: item.type,
        code: codeInputs[item.id] ?? '',
      };
    });

    const res = await submitPractice(learningSession.sessionId, nodeId, items);

    setIsSubmitting(false);

    if (res.error) {
      setErrorText(res.error.message);
      return;
    }

    if (res.data.session) {
      onSessionUpdated(res.data.session);
    }

    const score = res.data.totalScore ?? 0;
    setResult({
      score,
      nextNodeId: res.data.nextActionTargetNodeId ?? null,
      isPassing: score >= (practiceView.passingScore ?? 60),
    });
  }

  function handleRetry() {
    setAnswers({});
    setCodeInputs({});
    setResult(null);
    setRunResultByItemId({});
    setRunningItemIds(new Set());
    setRunErrorByItemId({});
  }

  if (!learningSession) {
    return (
      <section className="flex flex-col gap-4 my-6">
        <div className="p-4 border border-slate-200 rounded-card bg-surface-muted/50">
          <p className="eyebrow m-0 text-xs">节点练习</p>
          <h2 className="m-0 text-lg font-bold text-text">节点练习</h2>
        </div>
        <div className="p-8 border border-slate-200 rounded-card bg-surface flex flex-col items-center justify-center gap-4 text-center">
          <p aria-live="polite" className="m-0 text-sm text-danger font-medium">
            无学习会话，请先创建会话。
          </p>
          <a className={cn(buttonVariants({ size: 'sm' }), 'text-xs font-semibold')} href="#/">
            返回起始页
          </a>
        </div>
      </section>
    );
  }

  if (loading) {
    return (
      <section className="flex flex-col gap-4 my-6">
        <div className="p-4 border border-slate-200 rounded-card bg-surface-muted/50">
          <p className="eyebrow m-0 text-xs">节点考试</p>
          <h2 className="m-0 text-lg font-bold text-text">{nodeTitle}考试</h2>
        </div>
        <div className="p-12 border border-slate-200 rounded-card bg-surface flex flex-col items-center justify-center gap-2">
          <div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin"></div>
          <p aria-live="polite" className="m-0 text-xs text-text-muted mt-2">正在加载练习题目...</p>
        </div>
      </section>
    );
  }

  if (errorText && !practiceView) {
    return (
      <section className="flex flex-col gap-4 my-6">
        <div className="p-4 border border-slate-200 rounded-card bg-surface-muted/50">
          <p className="eyebrow m-0 text-xs">节点考试</p>
          <h2 className="m-0 text-lg font-bold text-text">{nodeTitle}考试</h2>
        </div>
        <div className="p-8 border border-slate-200 rounded-card bg-surface flex flex-col items-center justify-center gap-4 text-center">
          <p aria-live="polite" className="m-0 text-sm text-danger font-medium">
            {errorText}
          </p>
          <a className={cn(buttonVariants({ size: 'sm' }), 'text-xs font-semibold')} href="#/path">
            返回路径页
          </a>
        </div>
      </section>
    );
  }

  const allInputsFilled = practiceView
    ? practiceView.items.every((item) => {
        if (item.type === 'practice_quiz') {
          return (item.questions ?? []).every((q) => (answers[q.questionId] ?? '') !== '');
        }
        return (codeInputs[item.id] ?? '') !== '';
      })
    : false;

  return (
    <section className="flex flex-col gap-4 h-[calc(100vh_-_100px)] min-h-[600px] overflow-hidden">
      {/* Title Header Banner */}
      <div className="p-4 border border-slate-200 rounded-card bg-surface-muted/50 flex flex-col gap-1 shrink-0">
        <p className="eyebrow m-0 text-xs">节点考试</p>
        <h2 className="m-0 text-lg font-bold text-text">{nodeTitle}考试</h2>
        <p className="m-0 text-xs text-text-muted">
          {practiceView?.title ?? '完成作答后统一提交。提交前不会显示解析，离开后再次进入将从零开始。'}
        </p>
      </div>

      {/* Main Split Grid Workspace */}
      <div className="grid grid-cols-[1fr_1.2fr] gap-6 overflow-hidden flex-1 items-stretch">
        
        {/* Left Pane (Questions, MCQ, Examples) */}
        <div className="flex flex-col gap-4 overflow-y-auto pr-2 h-full">
          {/* Render Quiz items and Info parts of code items */}
          {practiceView?.items.map((item) => {
            if (item.type === 'practice_quiz') {
              return (
                <div key={item.id} className="p-4 border border-slate-200 bg-surface rounded-card shadow-sm flex flex-col gap-4">
                  {item.questions?.map((question, qIdx) => (
                    <div key={question.questionId} className="flex flex-col gap-2">
                      {qIdx > 0 && <hr className="border-slate-100 my-2" />}
                      <span className="text-sm font-semibold text-text">{qIdx + 1}. {question.prompt}</span>
                      {question.options ? (
                        <div className="grid gap-2 mt-1">
                          {question.options.map((option) => {
                            const isSelected = answers[question.questionId] === option.value;
                            return (
                              <label
                                key={option.value}
                                className={`flex items-center gap-3 p-3 border rounded-card cursor-pointer transition-all duration-150 text-xs ${
                                  isSelected 
                                    ? 'border-primary bg-primary-soft/10 text-primary font-medium shadow-sm' 
                                    : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50'
                                }`}
                              >
                                <input
                                  className="accent-primary cursor-pointer h-3.5 w-3.5"
                                  checked={isSelected}
                                  name={question.questionId}
                                  type="radio"
                                  value={option.value}
                                  onChange={() => handleQuizAnswerChange(question.questionId, option.value)}
                                />
                                <span>{option.label}</span>
                              </label>
                            );
                          })}
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              );
            }

            if (item.type === 'code_lab') {
              return (
                <div key={item.id} className="p-4 border border-slate-200 bg-surface rounded-card shadow-sm flex flex-col gap-3">
                  <h3 className="m-0 text-sm font-bold text-text flex items-center gap-2">
                    <span className="bg-primary-soft text-primary text-[10px] px-1.5 py-0.5 rounded font-mono">Code Lab</span>
                    {item.prompt ?? '编程题'}
                  </h3>
                  {item.description ? (
                    <p className="m-0 text-xs text-text-muted leading-relaxed whitespace-pre-wrap">{item.description}</p>
                  ) : null}
                  {item.constraints && item.constraints.length > 0 ? (
                    <div className="mt-2">
                      <span className="text-xs font-bold text-text">约束条件:</span>
                      <ul className="m-0 mt-1 pl-4 text-xs text-text-muted flex flex-col gap-1 list-disc">
                        {item.constraints.map((c, i) => (
                          <li key={i}>{c}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  {item.examples && item.examples.length > 0 ? (
                    <div className="mt-2">
                      <span className="text-xs font-bold text-text">示例:</span>
                      <div className="grid gap-2 mt-1">
                        {item.examples.map((ex, i) => (
                          <div
                            key={i}
                            className="p-3 border border-slate-100 bg-slate-50/50 rounded text-xs flex flex-col gap-1 font-mono"
                          >
                            <div className="font-sans font-bold text-text text-[10px] text-slate-500 uppercase tracking-wider">{ex.name}</div>
                            <div className="text-slate-600 text-xs">input: {ex.input}</div>
                            <div className="text-slate-600 text-xs">expected: {ex.expected}</div>
                            {ex.explanation ? <div className="text-slate-500 font-sans italic text-[11px] mt-1">{ex.explanation}</div> : null}
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>
              );
            }

            if (item.type === 'code_case') {
              return (
                <div key={item.id} className="p-4 border border-slate-200 bg-surface rounded-card shadow-sm flex flex-col gap-2">
                  <h3 className="m-0 text-sm font-bold text-text flex items-center gap-2">
                    <span className="bg-amber-100 text-amber-700 text-[10px] px-1.5 py-0.5 rounded font-mono">Code Case</span>
                    代码分析设计
                  </h3>
                  <p className="m-0 text-xs text-text-muted leading-relaxed">{item.prompt ?? '请实现下面的算法设计题。'}</p>
                </div>
              );
            }

            return null;
          })}
        </div>

        {/* Right Pane (Code Editor & Execution Feedback) */}
        <div className="flex flex-col gap-4 overflow-y-auto pr-1 h-full pb-16 relative">
          {practiceView?.items.map((item) => {
            if (item.type === 'code_case' || item.type === 'code_lab') {
              const isLab = item.type === 'code_lab';
              const itemRunResult = runResultByItemId[item.id] ?? null;
              const isItemRunning = runningItemIds.has(item.id);
              const itemRunError = runErrorByItemId[item.id] ?? null;

              return (
                <div key={item.id} className="flex-1 min-h-[350px] flex flex-col border border-slate-200 bg-surface rounded-card shadow-sm overflow-hidden">
                  {/* Editor Header Tab */}
                  <div className="px-4 py-2 border-b border-slate-100 bg-slate-50/50 flex justify-between items-center shrink-0">
                    <span className="text-xs font-bold text-text-muted font-mono flex items-center gap-1.5">
                      <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
                      solution.cpp
                    </span>
                    <span className="text-[10px] text-slate-400 font-mono">C++11</span>
                  </div>

                  {/* Editor Area */}
                  <div className="flex-1 flex flex-col p-3 bg-slate-900 relative">
                    <textarea
                      aria-label="代码实现"
                      className="w-full flex-1 min-h-[220px] bg-transparent text-slate-100 font-mono text-xs p-2 leading-relaxed resize-none border-0 outline-none focus:ring-0 focus:outline-none"
                      value={codeInputs[item.id] ?? ''}
                      placeholder={item.stub ?? '在此编写你的代码...'}
                      onChange={(event) => handleCodeChange(item.id, event.target.value)}
                    />
                  </div>

                  {/* Lab Run Action Panel */}
                  {isLab && (
                    <div className="p-3 border-t border-slate-100 bg-slate-50/50 flex flex-col gap-2 shrink-0">
                      <div className="flex items-center justify-between">
                        <span className="text-[10px] text-slate-400">提交前可运行部分测试样例</span>
                        <button
                          className="px-3 py-1.5 text-xs font-semibold bg-primary text-white border-0 rounded hover:bg-primary-hover disabled:bg-slate-300 disabled:cursor-not-allowed cursor-pointer shadow-sm transition"
                          disabled={isItemRunning || !(codeInputs[item.id] ?? '')}
                          type="button"
                          onClick={() => {
                            void handleRun(item.id);
                          }}
                        >
                          {isItemRunning ? '正在运行...' : '运行样例'}
                        </button>
                      </div>

                      {/* Run Errors */}
                      {itemRunError ? (
                        <div className="p-3 bg-red-50 border border-red-100 text-red-600 rounded text-xs font-mono whitespace-pre-wrap leading-relaxed">
                          {itemRunError}
                        </div>
                      ) : null}

                      {/* Execution Output */}
                      {itemRunResult?.stderr || itemRunResult?.message ? (
                        <div className="p-3 bg-red-50 border border-red-100 text-red-600 rounded text-xs font-mono">
                          {itemRunResult.stderr ? <pre className="m-0 overflow-x-auto">{itemRunResult.stderr}</pre> : null}
                          {itemRunResult.message ? <p className="m-0 mt-1">{itemRunResult.message}</p> : null}
                        </div>
                      ) : null}

                      {/* Test Case Results */}
                      {itemRunResult && itemRunResult.caseResults.length > 0 ? (
                        <div className="flex flex-col gap-2 max-h-[160px] overflow-y-auto mt-1 border-t border-slate-200/60 pt-2">
                          {itemRunResult.caseResults.map((cr, i) => (
                            <div
                              key={i}
                              className={`p-2 border rounded text-xs font-mono flex flex-col gap-1 ${
                                cr.passed
                                  ? 'border-emerald-100 bg-emerald-50/30'
                                  : 'border-red-100 bg-red-50/30'
                              }`}
                            >
                              <div className="flex justify-between items-center">
                                <strong className="text-text">{cr.name}:</strong>
                                <span className={`text-[10px] font-bold ${cr.passed ? 'text-emerald-600' : 'text-red-600'}`}>
                                  {cr.passed ? '通过' : '未通过'}
                                </span>
                              </div>
                              <div className="text-[11px] text-slate-500">
                                <div>expected: {cr.expected}</div>
                                <div>actual: {cr.actual}</div>
                              </div>
                              {cr.explanation ? <div className="text-[10px] italic text-slate-400 font-sans mt-0.5">{cr.explanation}</div> : null}
                            </div>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  )}
                </div>
              );
            }
            return null;
          })}

          {/* Test Submission Status / Grade Result */}
          {result ? (
            <div
              className={`p-4 rounded-card border font-sans text-xs flex flex-col gap-1.5 ${
                result.isPassing
                  ? 'border-emerald-200 bg-emerald-50/40 text-emerald-800'
                  : 'border-red-200 bg-red-50/40 text-red-800'
              }`}
              aria-live="polite"
            >
              <h3 className="m-0 text-sm font-bold flex items-center gap-1">
                <span>{result.isPassing ? '🎉' : '❌'}</span>
                <span>
                  {result.isPassing
                    ? `已达标：${result.score} 分`
                    : `未达标：${result.score} 分`}
                </span>
              </h3>
              {result.isPassing ? (
                <p className="m-0 text-xs opacity-90">当前节点已通过，系统正在更新您的学习路径并打开下一个关卡。</p>
              ) : (
                <p className="m-0 text-xs opacity-90 font-medium">分数未达到通过门槛，请您回到工作台复习薄弱知识点后再重新考试。</p>
              )}
            </div>
          ) : null}

          {/* Sticky Bottom Actions Bar */}
          <div className="absolute bottom-0 left-0 right-0 p-3 bg-white border-t border-slate-100 flex justify-end gap-3 shrink-0 rounded-b-card shadow-soft z-10">
            {result ? (
              <Button
                variant="secondary"
                size="sm"
                type="button"
                onClick={handleRetry}
              >
                重新考试
              </Button>
            ) : null}
            {result ? (
              result.isPassing ? null : (
                <>
                  <a
                    className={cn(buttonVariants({ variant: 'secondary', size: 'sm' }), 'text-xs font-semibold')}
                    href={`#/path/${encodeURIComponent(nodeId)}`}
                  >
                    返回节点学习
                  </a>
                  <a
                    className={cn(buttonVariants({ variant: 'secondary', size: 'sm' }), 'text-xs font-semibold')}
                    href="#/path"
                  >
                    返回路径页
                  </a>
                </>
              )
            ) : (
              <Button
                className="text-xs font-semibold"
                size="sm"
                disabled={!allInputsFilled || isSubmitting}
                type="button"
                onClick={() => {
                  void handleSubmit();
                }}
              >
                {isSubmitting ? '正在提交...' : '提交考试'}
              </Button>
            )}
          </div>
        </div>

      </div>

      {errorText ? (
        <StatusMessage className="m-0 shrink-0 px-4 py-1 text-xs font-medium" tone="danger">
          {errorText}
        </StatusMessage>
      ) : null}
    </section>
  );
}
