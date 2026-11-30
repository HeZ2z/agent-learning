import { ArrowRight, GraduationCap, ShieldCheck } from 'lucide-react';
import { useState } from 'react';

import { postIdentity } from '../lib/api/identity';
import { IDENTITY_409_HINTS } from '../features/identity/startPageMachine';
import type { CurrentUser, IdentityRequest, ResumeContext } from '../lib/types';

type StartPageProps = {
  onIdentityEstablished: (user: CurrentUser, resumeContext: ResumeContext) => void;
};

export function StartPage({ onIdentityEstablished }: StartPageProps) {
  const [name, setName] = useState('');
  const [pin, setPin] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string } | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (name.trim() === '' || isSubmitting) return;

    setIsSubmitting(true);
    setError(null);

    const input: IdentityRequest = { name: name.trim() };
    if (pin.trim() !== '') {
      input.pin = pin.trim();
    }

    const result = await postIdentity(input);

    if (result.error) {
      const status = result.error.status;
      const code = result.error.error;

      if (status === 422) {
        // Validation error — show on the form
        setError({ message: result.error.message || '输入格式不正确，请检查后重试。' });
      } else if (status === 409) {
        // Identity conflict — use hint map for inline message
        const hint = (code && IDENTITY_409_HINTS[code])
          ? IDENTITY_409_HINTS[code]
          : (result.error.message || '身份恢复失败，请检查输入。');
        setError({ code, message: hint });

        // Focus PIN field for PIN_REQUIRED and PIN_MISMATCH
        if (code === 'PIN_REQUIRED' || code === 'PIN_MISMATCH') {
          const pinInput = document.getElementById('identity-pin') as HTMLInputElement;
          pinInput?.focus();
        }
      } else {
        setError({ message: result.error.message || '身份建立失败，请稍后重试。' });
      }
      setIsSubmitting(false);
      return;
    }

    if (result.data) {
      const { user, resumeContext } = result.data;
      onIdentityEstablished(
        { userId: user.id, userName: user.name },
        resumeContext,
      );
    }
  }

  return (
    <div className="min-h-screen bg-[#f7f9fc] text-text">
      <header className="border-b border-border bg-white/90">
        <div className="mx-auto flex max-w-[1180px] items-center justify-between px-6 py-4">
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary text-white shadow-[0_10px_24px_rgba(36,87,214,0.22)]">
              <GraduationCap aria-hidden="true" size={22} strokeWidth={2} />
            </span>
            <div>
              <p className="m-0 text-[11px] font-bold uppercase tracking-[0.08em] text-text-muted">
                State-driven study engine
              </p>
              <p className="m-0 text-sm font-extrabold text-primary">Agent-Learning 408 备考向导</p>
            </div>
          </div>

          <nav aria-label="起始页参考信息" className="hidden items-center gap-8 text-sm font-medium text-text-muted md:flex">
            <span>Orchestrator 决策大脑</span>
            <span>证据链诊断</span>
            <span>王道 408 知识库</span>
          </nav>
        </div>
      </header>

      <main className="mx-auto grid min-h-[calc(100vh-73px)] max-w-[1180px] grid-cols-[1.08fr_0.92fr] items-center gap-12 px-6 py-16 max-lg:grid-cols-1">
        <section className="grid max-w-[620px] gap-6">
          <div className="inline-flex w-fit items-center gap-2 rounded-btn border border-primary/15 bg-white px-3 py-1.5 text-sm font-bold text-primary shadow-line">
            <ShieldCheck aria-hidden="true" size={16} strokeWidth={2} />
            408 数据结构备考学习闭环
          </div>

          <div className="grid gap-4">
            <h1 className="m-0 text-[3.25rem] font-black leading-[1.05] tracking-[-0.01em] text-[#11182d] max-lg:text-[2.5rem]">
              拒绝低效刷题。
              <br />
              用学习闭环推进备考。
            </h1>
            <p className="m-0 max-w-[560px] text-base leading-7 text-text-muted">
              从建档、快速诊断到学习路径，围绕 408 数据结构备考组织下一步行动。
            </p>
          </div>
        </section>

        <section className="justify-self-end max-lg:w-full max-lg:justify-self-stretch" aria-label="进入学习向导">
          <div className="grid w-full max-w-[430px] gap-5 rounded-[var(--radius-xl)] border border-border bg-white p-7 shadow-soft max-lg:max-w-full">
            <div className="grid gap-2 border-b border-border pb-5">
              <p className="m-0 text-sm font-bold text-primary">学习向导入口</p>
              <h2 className="m-0 text-2xl font-extrabold text-text">进入你的备考学习上下文</h2>
              <p className="m-0 text-sm leading-6 text-text-muted">
                使用姓名和可选 PIN 创建或恢复轻量用户身份。
              </p>
            </div>

            <form onSubmit={handleSubmit} className="grid gap-4">
              <div className="flex flex-col gap-1.5">
                <label className="text-sm font-semibold text-text" htmlFor="identity-name">
                  姓名
                </label>
                <input
                  id="identity-name"
                  className="h-11 w-full rounded-btn border border-border bg-surface-muted px-3 py-2 text-text outline-none transition-all duration-fast placeholder:text-text-muted/45 hover:border-text-muted/50 hover:bg-white focus-visible:border-primary focus-visible:bg-white focus-visible:ring-2 focus-visible:ring-primary/20 disabled:cursor-not-allowed disabled:opacity-50"
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={128}
                  required
                  placeholder="输入你的姓名"
                  autoFocus
                  disabled={isSubmitting}
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <label className="text-sm font-semibold text-text" htmlFor="identity-pin">
                  PIN（可选）
                </label>
                <input
                  id="identity-pin"
                  className="h-11 w-full rounded-btn border border-border bg-surface-muted px-3 py-2 text-text outline-none transition-all duration-fast placeholder:text-text-muted/45 hover:border-text-muted/50 hover:bg-white focus-visible:border-primary focus-visible:bg-white focus-visible:ring-2 focus-visible:ring-primary/20 disabled:cursor-not-allowed disabled:opacity-50"
                  type="password"
                  value={pin}
                  onChange={(e) => setPin(e.target.value)}
                  maxLength={6}
                  placeholder="4-6 位数字，用于恢复身份"
                  disabled={isSubmitting}
                />
                <p className="m-0 text-xs leading-5 text-text-muted">
                  未设置 PIN 时，知道姓名的人可恢复此用户。
                </p>
              </div>

              {error ? (
                <p className="m-0 rounded-card border border-danger bg-danger-soft p-3 text-sm text-danger" aria-live="polite">
                  {error.message}
                </p>
              ) : null}

              <button
                className="flex min-h-12 w-full items-center justify-center gap-2 rounded-btn border border-primary bg-primary px-5 py-3 text-base font-bold text-white shadow-[0_10px_24px_rgba(36,87,214,0.24)] transition-all duration-fast hover:border-primary-hover hover:bg-primary-hover hover:shadow-[0_14px_32px_rgba(36,87,214,0.3)] active:scale-[0.99] disabled:cursor-not-allowed disabled:border-disabled disabled:bg-disabled disabled:shadow-none"
                type="submit"
                disabled={isSubmitting || name.trim() === ''}
              >
                {isSubmitting ? '处理中...' : '继续'}
                {!isSubmitting ? <ArrowRight aria-hidden="true" size={18} strokeWidth={2.2} /> : null}
              </button>
            </form>

            <p className="m-0 text-center text-xs leading-5 text-text-muted">
              进入后由后端学习会话决定建档、诊断或路径落点。
            </p>
          </div>
        </section>
      </main>
    </div>
  );
}
