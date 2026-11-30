type EmptyStateProps = {
  title: string;
  description: string;
  label: string;
};

export function EmptyState({ title, description, label }: EmptyStateProps) {
  return (
    <section
      aria-label={label}
      className="grid gap-3 rounded-card border border-border bg-surface-muted p-4"
    >
      <p className="m-0 text-sm font-semibold text-primary">{label}</p>
      <h2 className="m-0 text-xl font-bold text-text">{title}</h2>
      <p className="m-0 text-sm leading-relaxed text-text-muted">{description}</p>
    </section>
  );
}
