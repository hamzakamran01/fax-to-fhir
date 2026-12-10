import { cn } from '@/lib/utils';

const FILL = {
  primary: 'bg-primary',
  success: 'bg-success',
  warning: 'bg-warning',
  danger: 'bg-danger',
} as const;

/** Determinate progress, 0 to ``max``. The label names what is measured. */
export function Progress({
  value,
  max = 100,
  label,
  tone = 'primary',
  className,
}: {
  value: number;
  max?: number;
  label: string;
  tone?: keyof typeof FILL;
  className?: string;
}) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={value}
      className={cn('bg-surface-sunken h-1.5 w-full overflow-hidden rounded-full', className)}
    >
      <div
        className={cn(
          'h-full rounded-full transition-[width] duration-(--duration-slow) ease-(--ease-standard)',
          FILL[tone],
        )}
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}
