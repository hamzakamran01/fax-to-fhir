import { cn } from '@/lib/utils';

export type ConfidenceBand = 'high' | 'medium' | 'low';

/** Confidence bands used across the app; 0.9 and 0.75 match the routing defaults. */
export function confidenceBand(value: number): ConfidenceBand {
  if (value >= 0.9) return 'high';
  if (value >= 0.75) return 'medium';
  return 'low';
}

const BAND_FILL: Record<ConfidenceBand, string> = {
  high: 'bg-success',
  medium: 'bg-warning',
  low: 'bg-danger',
};

/** Small horizontal meter with the number beside it (color is never the only cue). */
export function ConfidenceMeter({ value, className }: { value: number; className?: string }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  const band = confidenceBand(value);
  return (
    <span className={cn('inline-flex items-center gap-1.5', className)}>
      <span
        role="meter"
        aria-label="Extraction confidence"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        aria-valuetext={`${pct} percent, ${band}`}
        className="bg-surface-sunken relative h-1.5 w-12 overflow-hidden rounded-full"
      >
        <span
          className={cn('absolute inset-y-0 left-0 rounded-full', BAND_FILL[band])}
          style={{ width: `${pct}%` }}
        />
      </span>
      <span className="text-muted-foreground font-mono text-[11px] tabular-nums">{pct}%</span>
    </span>
  );
}
