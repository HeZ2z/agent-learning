interface HealthStatusProps {
  isLoading: boolean;
  statusText: string | null;
  errorText: string | null;
}

export function HealthStatus({
  isLoading,
  statusText,
  errorText,
}: HealthStatusProps) {
  const statusClass = 'm-0 text-sm leading-relaxed text-text-muted';

  if (isLoading) {
    return (
      <p aria-live="polite" className={statusClass}>
        正在读取后端健康状态。
      </p>
    );
  }

  if (errorText) {
    return (
      <p aria-live="polite" className={statusClass}>
        后端健康检查暂不可用，但不阻塞浏览骨架。原因：{errorText}
      </p>
    );
  }

  return (
    <p aria-live="polite" className={statusClass}>
      后端健康检查：{statusText ?? 'unknown'}
    </p>
  );
}
