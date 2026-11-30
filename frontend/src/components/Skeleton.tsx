/** Skeleton loading placeholders — pure CSS shimmer animation, state-driven rendering. */

export function SkeletonLine() {
  return (
    <div className="mb-2.5 h-[13px] rounded-sm bg-[linear-gradient(90deg,var(--skeleton-base)_0%,var(--skeleton-shine)_50%,var(--skeleton-base)_100%)] bg-[length:200%_100%] motion-safe:animate-[shimmer_1.5s_ease-in-out_infinite] last:w-3/5" />
  );
}

export function SkeletonCard() {
  return (
    <div className="h-20 rounded-md bg-[linear-gradient(90deg,var(--skeleton-base)_0%,var(--skeleton-shine)_50%,var(--skeleton-base)_100%)] bg-[length:200%_100%] motion-safe:animate-[shimmer_1.5s_ease-in-out_infinite]" />
  );
}
