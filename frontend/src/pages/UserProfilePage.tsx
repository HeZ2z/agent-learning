import { useEffect, useState, type FormEvent } from 'react';
import { getUserProfile, setUserPin, changeUserPin, clearUserPin } from '../lib/api/users';
import { PIN_409_HINTS } from '../features/identity/startPageMachine';
import { isFatalIdentityError, handleFatalIdentityError } from '../lib/identityErrors';
import type { ApiResult, CurrentUser, UserProfileView } from '../lib/types';

type UserProfilePageProps = {
  currentUser?: CurrentUser | null;
  onSignOut?: () => void;
};

export function UserProfilePage({ currentUser, onSignOut }: UserProfilePageProps) {
  const [profile, setProfile] = useState<UserProfileView | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [pinMode, setPinMode] = useState<'view' | 'set' | 'change' | 'clear'>('view');
  const [currentPin, setCurrentPin] = useState('');
  const [newPin, setNewPin] = useState('');
  const [pinSubmitting, setPinSubmitting] = useState(false);
  const [pinError, setPinError] = useState<{ code?: string; message: string } | null>(null);
  const [pinSuccess, setPinSuccess] = useState<string | null>(null);

  useEffect(() => {
    if (!currentUser) {
      setIsLoading(false);
      return;
    }
    let cancelled = false;
    setIsLoading(true);

    getUserProfile(currentUser.userId).then((result) => {
      if (cancelled) return;
      setIsLoading(false);
      if (result.error) {
        if (isFatalIdentityError(result.error)) {
          handleFatalIdentityError(onSignOut);
          return;
        }
        setProfileError(result.error.message || '加载失败');
        return;
      }
      if (result.data) {
        setProfile(result.data);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [currentUser, onSignOut]);

  // ── No currentUser ──
  if (!currentUser) {
    return (
      <section className="grid gap-4 max-w-md mx-auto w-full">
        <div className="p-4 border border-border rounded-card bg-surface-muted grid gap-3">
          <p className="m-0 text-text-muted text-[var(--font-size-base)] font-semibold">个人资料</p>
          <h2 className="text-xl font-bold text-text m-0">恢复设置</h2>
        </div>
        <div className="p-4 border border-border rounded-card bg-surface">
          <p className="m-0 text-text-muted text-[var(--font-size-base)]">请先在起始页创建或恢复身份。</p>
        </div>
      </section>
    );
  }

  // ── Loading ──
  if (isLoading) {
    return (
      <section className="grid gap-4 max-w-md mx-auto w-full">
        <div className="p-4 border border-border rounded-card bg-surface-muted grid gap-3">
          <p className="m-0 text-text-muted text-[var(--font-size-base)] font-semibold">个人资料</p>
          <h2 className="text-xl font-bold text-text m-0">恢复设置</h2>
        </div>
        <div className="p-4 border border-border rounded-card bg-surface">
          <p className="m-0 text-text-muted text-[var(--font-size-base)]">加载中...</p>
        </div>
      </section>
    );
  }

  // ── Error ──
  if (profileError) {
    return (
      <section className="grid gap-4 max-w-md mx-auto w-full">
        <div className="p-4 border border-border rounded-card bg-surface-muted grid gap-3">
          <p className="m-0 text-text-muted text-[var(--font-size-base)] font-semibold">个人资料</p>
          <h2 className="text-xl font-bold text-text m-0">恢复设置</h2>
        </div>
        <div className="p-3 border border-danger rounded-card bg-danger-soft text-danger text-sm m-0" aria-live="polite">
          {profileError}
        </div>
        <div className="p-4 border border-border rounded-card bg-surface">
          <button
            className="w-full min-h-10 py-2 px-4 border border-border rounded-btn text-text font-semibold bg-surface hover:bg-surface-muted hover:text-text focus:outline-none focus:ring-2 focus:ring-primary/20 transition-all duration-fast cursor-pointer"
            onClick={() => onSignOut?.()}
          >
            退出当前用户
          </button>
        </div>
      </section>
    );
  }

  // ── PIN management helpers ──

  function resetPinForm() {
    setPinMode('view');
    setCurrentPin('');
    setNewPin('');
    setPinError(null);
    setPinSuccess(null);
  }

  function mapPinError(result: ApiResult<UserProfileView>): string {
    if (!result.error) return '';
    const code = result.error.error;
    if (code && PIN_409_HINTS[code]) return PIN_409_HINTS[code];
    if (result.error.status === 422) return '输入格式不正确，PIN 需为 4-6 位数字。';
    return result.error.message || '操作失败';
  }

  async function handleSetPin(e: FormEvent) {
    e.preventDefault();
    if (!currentUser) return;
    setPinSubmitting(true);
    setPinError(null);
    setPinSuccess(null);

    const result = await setUserPin(currentUser.userId, newPin);
    if (result.error) {
      if (isFatalIdentityError(result.error)) { handleFatalIdentityError(onSignOut); return; }
      setPinError({ message: mapPinError(result), code: result.error.error });
      setPinSubmitting(false);
      return;
    }
    if (result.data) {
      setProfile(result.data);
      setPinSuccess('PIN 已设置');
      setPinMode('view');
      setNewPin('');
    }
    setPinSubmitting(false);
  }

  async function handleChangePin(e: FormEvent) {
    e.preventDefault();
    if (!currentUser) return;
    setPinSubmitting(true);
    setPinError(null);
    setPinSuccess(null);

    const result = await changeUserPin(currentUser.userId, currentPin, newPin);
    if (result.error) {
      if (isFatalIdentityError(result.error)) { handleFatalIdentityError(onSignOut); return; }
      setPinError({ message: mapPinError(result), code: result.error.error });
      setPinSubmitting(false);
      return;
    }
    if (result.data) {
      setProfile(result.data);
      setPinSuccess('PIN 已修改');
      setPinMode('view');
      setCurrentPin('');
      setNewPin('');
    }
    setPinSubmitting(false);
  }

  async function handleClearPin(e: FormEvent) {
    e.preventDefault();
    if (!currentUser) return;
    setPinSubmitting(true);
    setPinError(null);
    setPinSuccess(null);

    const result = await clearUserPin(currentUser.userId, currentPin);
    if (result.error) {
      if (isFatalIdentityError(result.error)) { handleFatalIdentityError(onSignOut); return; }
      setPinError({ message: mapPinError(result), code: result.error.error });
      setPinSubmitting(false);
      return;
    }
    if (result.data) {
      setProfile(result.data);
      setPinSuccess('PIN 已清除，现在可仅凭姓名恢复。');
      setPinMode('view');
      setCurrentPin('');
    }
    setPinSubmitting(false);
  }

  function handleSignOutClick() {
    onSignOut?.();
  }

  // ── Main content ──
  return (
    <section className="flex flex-col gap-6 w-full">
      {/* Page Header */}
      <div className="p-6 border border-border rounded-card bg-surface-muted grid gap-3">
        <p className="m-0 text-text-muted text-[var(--font-size-base)] font-semibold">个人资料</p>
        <h2 className="text-xl font-bold text-text m-0">恢复设置</h2>
        <p className="m-0 text-text-muted text-[var(--font-size-base)]">
          管理你的身份信息与 PIN 恢复设置。
        </p>
      </div>

      {/* Grid Layout */}
      <div className="grid grid-cols-1 md:grid-cols-[1fr_2fr] gap-6">
        {/* Left Column: Profile status, User ID info, and Sign Out action */}
        <div className="p-6 border border-border rounded-card bg-surface flex flex-col gap-6 h-fit">
          <h3 className="text-base font-bold text-text border-b border-border pb-3 m-0">账户状态</h3>

          {profile ? (
            <div className="flex flex-col gap-4">
              <div className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-text-muted uppercase tracking-wider">姓名</span>
                <span className="text-lg font-bold text-text">{profile.name}</span>
              </div>
              <div className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-text-muted uppercase tracking-wider">PIN 状态</span>
                <span>
                  {profile.hasPin ? (
                    <span className="text-sm font-semibold text-text flex items-center gap-1.5">
                      已设置
                    </span>
                  ) : (
                    <span
                      className="text-sm font-semibold text-warning flex items-center gap-1.5 cursor-help"
                      aria-label="未设置 PIN，存在安全风险，其他知道您姓名的人可恢复并访问您的学习进度"
                      title="未设置 PIN，存在安全风险，其他知道您姓名的人可恢复并访问您的学习进度"
                    >
                      ⚠️ 未设置
                    </span>
                  )}
                </span>
              </div>

              <div className="pt-4 border-t border-border flex flex-col gap-1">
                <span className="text-xs font-semibold text-text-muted uppercase tracking-wider">用户 ID</span>
                <span className="font-mono text-xs text-text-muted break-all select-all">{profile.id}</span>
              </div>
            </div>
          ) : (
            <p className="m-0 text-text-muted text-sm">正在加载账户信息...</p>
          )}

          <div className="pt-4 border-t border-border mt-auto">
            <button
              className="w-full min-h-10 py-2 px-4 border border-border rounded-btn text-text font-semibold bg-surface hover:bg-surface-muted hover:text-text focus:outline-none focus:ring-2 focus:ring-primary/20 transition-all duration-fast cursor-pointer"
              onClick={handleSignOutClick}
            >
              退出当前用户
            </button>
          </div>
        </div>

        {/* Right Column: PIN Management form/actions */}
        <div className="p-6 border border-border rounded-card bg-surface flex flex-col gap-6">
          <h3 className="text-base font-bold text-text border-b border-border pb-3 m-0">PIN 管理</h3>

          {pinMode === 'view' ? (
            <div className="flex flex-col gap-4">
              <p className="m-0 text-sm text-text-muted leading-relaxed">
                {profile?.hasPin
                  ? '您的账户已通过 PIN 进行保护。恢复身份时需要同时输入姓名和 PIN。'
                  : '建议设置 PIN。未设置 PIN 时，任何知道您姓名的人都可以在其他设备上恢复并访问您的备考学习包和进度。'}
              </p>
              <div>
                {profile?.hasPin ? (
                  <div className="flex flex-wrap gap-3">
                    <button
                      className="min-h-10 py-2 px-4 border border-primary bg-primary text-white font-semibold rounded-btn cursor-pointer transition-all duration-fast shadow-[0_4px_14px_rgba(36,87,214,0.25)] hover:bg-primary-hover hover:border-primary-hover hover:translate-y-[-1px] hover:shadow-[0_8px_24px_rgba(36,87,214,0.35)] active:translate-y-0 active:scale-[0.98]"
                      onClick={() => setPinMode('change')}
                    >
                      修改 PIN
                    </button>
                    <button
                      className="min-h-10 py-2 px-4 border border-border rounded-btn text-text font-semibold bg-surface hover:bg-surface-muted hover:text-text focus:outline-none focus:ring-2 focus:ring-primary/20 transition-all duration-fast cursor-pointer"
                      onClick={() => setPinMode('clear')}
                    >
                      清除 PIN
                    </button>
                  </div>
                ) : (
                  <button
                    className="min-h-10 py-2 px-4 border border-primary bg-primary text-white font-semibold rounded-btn cursor-pointer transition-all duration-fast shadow-[0_4px_14px_rgba(36,87,214,0.25)] hover:bg-primary-hover hover:border-primary-hover hover:translate-y-[-1px] hover:shadow-[0_8px_24px_rgba(36,87,214,0.35)] active:translate-y-0 active:scale-[0.98]"
                    onClick={() => setPinMode('set')}
                  >
                    设置 PIN
                  </button>
                )}
              </div>
            </div>
          ) : null}

          {pinMode === 'set' ? (
            <form onSubmit={handleSetPin} className="flex flex-col gap-4">
              <p className="m-0 text-sm text-text-muted leading-relaxed">
                请设置 4-6 位数字 PIN。设置后，恢复此用户的备考学习包需要验证该 PIN。
              </p>

              <div className="flex flex-col gap-1.5">
                <label className="text-sm font-semibold text-text" htmlFor="new-pin">新 PIN</label>
                <input
                  id="new-pin"
                  className="w-full h-11 px-3 py-2 border border-border rounded-btn bg-surface-muted text-text placeholder:text-text-muted/40 transition-all duration-fast outline-none hover:bg-surface hover:border-text-muted/50 focus-visible:ring-2 focus-visible:ring-primary/20 focus-visible:border-primary focus-visible:bg-surface disabled:opacity-50"
                  type="password"
                  value={newPin}
                  onChange={(e) => setNewPin(e.target.value)}
                  maxLength={6}
                  placeholder="4-6 位数字"
                  required
                  disabled={pinSubmitting}
                />
              </div>

              {pinError ? (
                <p className="p-3 border border-danger rounded-card bg-danger-soft text-danger text-sm m-0" aria-live="polite">
                  {pinError.message}
                </p>
              ) : null}
              {pinSuccess ? (
                <p className="p-3 border border-primary rounded-card bg-primary-soft text-primary text-sm m-0" aria-live="polite">
                  {pinSuccess}
                </p>
              ) : null}

              <div className="flex items-center gap-3 pt-2">
                <button
                  className="min-h-10 py-2 px-4 border border-primary bg-primary text-white font-semibold rounded-btn cursor-pointer transition-all duration-fast shadow-[0_4px_14px_rgba(36,87,214,0.25)] hover:bg-primary-hover hover:border-primary-hover hover:translate-y-[-1px] hover:shadow-[0_8px_24px_rgba(36,87,214,0.35)] active:translate-y-0 active:scale-[0.98] disabled:bg-disabled disabled:border-disabled disabled:cursor-not-allowed disabled:shadow-none disabled:transform-none"
                  type="submit"
                  disabled={pinSubmitting}
                >
                  确认设置
                </button>
                <button
                  className="min-h-10 py-2 px-4 border border-border rounded-btn text-text font-semibold bg-surface hover:bg-surface-muted hover:text-text focus:outline-none focus:ring-2 focus:ring-primary/20 transition-all duration-fast cursor-pointer"
                  type="button"
                  onClick={resetPinForm}
                >
                  取消
                </button>
              </div>
            </form>
          ) : null}

          {pinMode === 'change' ? (
            <form onSubmit={handleChangePin} className="flex flex-col gap-4">
              <div className="flex flex-col gap-1.5">
                <label className="text-sm font-semibold text-text" htmlFor="current-pin">当前 PIN</label>
                <input
                  id="current-pin"
                  className="w-full h-11 px-3 py-2 border border-border rounded-btn bg-surface-muted text-text placeholder:text-text-muted/40 transition-all duration-fast outline-none hover:bg-surface hover:border-text-muted/50 focus-visible:ring-2 focus-visible:ring-primary/20 focus-visible:border-primary focus-visible:bg-surface disabled:opacity-50"
                  type="password"
                  value={currentPin}
                  onChange={(e) => setCurrentPin(e.target.value)}
                  maxLength={6}
                  placeholder="输入当前 PIN"
                  required
                  disabled={pinSubmitting}
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <label className="text-sm font-semibold text-text" htmlFor="new-pin-change">新 PIN</label>
                <input
                  id="new-pin-change"
                  className="w-full h-11 px-3 py-2 border border-border rounded-btn bg-surface-muted text-text placeholder:text-text-muted/40 transition-all duration-fast outline-none hover:bg-surface hover:border-text-muted/50 focus-visible:ring-2 focus-visible:ring-primary/20 focus-visible:border-primary focus-visible:bg-surface disabled:opacity-50"
                  type="password"
                  value={newPin}
                  onChange={(e) => setNewPin(e.target.value)}
                  maxLength={6}
                  placeholder="4-6 位数字"
                  required
                  disabled={pinSubmitting}
                />
              </div>

              {pinError ? (
                <p className="p-3 border border-danger rounded-card bg-danger-soft text-danger text-sm m-0" aria-live="polite">
                  {pinError.message}
                </p>
              ) : null}
              {pinSuccess ? (
                <p className="p-3 border border-primary rounded-card bg-primary-soft text-primary text-sm m-0" aria-live="polite">
                  {pinSuccess}
                </p>
              ) : null}

              <div className="flex items-center gap-3 pt-2">
                <button
                  className="min-h-10 py-2 px-4 border border-primary bg-primary text-white font-semibold rounded-btn cursor-pointer transition-all duration-fast shadow-[0_4px_14px_rgba(36,87,214,0.25)] hover:bg-primary-hover hover:border-primary-hover hover:translate-y-[-1px] hover:shadow-[0_8px_24px_rgba(36,87,214,0.35)] active:translate-y-0 active:scale-[0.98] disabled:bg-disabled disabled:border-disabled disabled:cursor-not-allowed disabled:shadow-none disabled:transform-none"
                  type="submit"
                  disabled={pinSubmitting}
                >
                  确认修改
                </button>
                <button
                  className="min-h-10 py-2 px-4 border border-border rounded-btn text-text font-semibold bg-surface hover:bg-surface-muted hover:text-text focus:outline-none focus:ring-2 focus:ring-primary/20 transition-all duration-fast cursor-pointer"
                  type="button"
                  onClick={resetPinForm}
                >
                  取消
                </button>
              </div>
            </form>
          ) : null}

          {pinMode === 'clear' ? (
            <form onSubmit={handleClearPin} className="flex flex-col gap-4">
              <p className="m-0 text-sm text-text-muted leading-relaxed">
                清除 PIN 后，任何知道您姓名的人都可以直接恢复此用户。此操作不会删除学习数据。
              </p>

              <div className="flex flex-col gap-1.5">
                <label className="text-sm font-semibold text-text" htmlFor="current-pin-clear">当前 PIN（验证身份）</label>
                <input
                  id="current-pin-clear"
                  className="w-full h-11 px-3 py-2 border border-border rounded-btn bg-surface-muted text-text placeholder:text-text-muted/40 transition-all duration-fast outline-none hover:bg-surface hover:border-text-muted/50 focus-visible:ring-2 focus-visible:ring-primary/20 focus-visible:border-primary focus-visible:bg-surface disabled:opacity-50"
                  type="password"
                  value={currentPin}
                  onChange={(e) => setCurrentPin(e.target.value)}
                  maxLength={6}
                  placeholder="输入当前 PIN 以确认清除"
                  required
                  disabled={pinSubmitting}
                />
              </div>

              {pinError ? (
                <p className="p-3 border border-danger rounded-card bg-danger-soft text-danger text-sm m-0" aria-live="polite">
                  {pinError.message}
                </p>
              ) : null}

              <div className="flex items-center gap-3 pt-2">
                <button
                  className="min-h-10 py-2 px-4 border border-primary bg-primary text-white font-semibold rounded-btn cursor-pointer transition-all duration-fast shadow-[0_4px_14px_rgba(36,87,214,0.25)] hover:bg-primary-hover hover:border-primary-hover hover:translate-y-[-1px] hover:shadow-[0_8px_24px_rgba(36,87,214,0.35)] active:translate-y-0 active:scale-[0.98] disabled:bg-disabled disabled:border-disabled disabled:cursor-not-allowed disabled:shadow-none disabled:transform-none"
                  type="submit"
                  disabled={pinSubmitting}
                >
                  确认清除 PIN
                </button>
                <button
                  className="min-h-10 py-2 px-4 border border-border rounded-btn text-text font-semibold bg-surface hover:bg-surface-muted hover:text-text focus:outline-none focus:ring-2 focus:ring-primary/20 transition-all duration-fast cursor-pointer"
                  type="button"
                  onClick={resetPinForm}
                >
                  取消
                </button>
              </div>
            </form>
          ) : null}
        </div>
      </div>
    </section>
  );
}
