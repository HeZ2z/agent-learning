import type { ReactNode } from 'react';

type ChatPanelShellProps = {
  eyebrow: string;
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
};

export function ChatPanelShell({
  eyebrow,
  title,
  subtitle,
  actions,
  children,
}: ChatPanelShellProps) {
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex shrink-0 items-start justify-between gap-3 border-b border-slate-200 px-6 py-4">
        <div className="min-w-0">
          <p className="m-0 mb-0.5 text-text-muted text-[10px] font-semibold font-mono uppercase tracking-wider">{eyebrow}</p>
          <h3 className="m-0 text-sm font-bold text-text leading-snug">{title}</h3>
          {subtitle ? <p className="m-0 mt-0.5 text-xs text-text-muted">{subtitle}</p> : null}
        </div>
        {actions ? (
          <div className="shrink-0">{actions}</div>
        ) : null}
      </div>
      <div className="flex-1 flex flex-col min-h-0 overflow-hidden">{children}</div>
    </div>
  );
}
