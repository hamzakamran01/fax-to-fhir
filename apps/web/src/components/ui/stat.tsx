import { ArrowDownRight, ArrowUpRight } from 'lucide-react';
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

/**
 * A key figure with its label. ``delta`` is described in words for screen
 * readers; ``goodWhen`` says which direction is good, so the color is right
 * for metrics where lower is better (latency, failures).
 */
export function Stat({
  label,
  value,
  unit,
  hint,
  delta,
  goodWhen = 'up',
  icon,
  className,
}: {
  label: ReactNode;
  value: ReactNode;
  unit?: ReactNode;
  hint?: ReactNode;
  delta?: number;
  goodWhen?: 'up' | 'down';
  icon?: ReactNode;
  className?: string;
}) {
  const good = delta === undefined || delta === 0 ? null : delta > 0 === (goodWhen === 'up');
  return (
    <div className={cn('bg-surface border-border rounded-lg border p-4 shadow-sm', className)}>
      <div className="text-muted-foreground flex items-center gap-2 text-xs font-medium [&_svg]:size-4">
        {icon}
        {label}
      </div>
      <div className="mt-2 flex items-baseline gap-1.5">
        <span className="text-2xl font-semibold tracking-tight tabular-nums">{value}</span>
        {unit ? <span className="text-muted-foreground text-sm">{unit}</span> : null}
        {delta !== undefined && delta !== 0 ? (
          <span
            className={cn(
              'ml-auto inline-flex items-center gap-0.5 text-xs font-medium tabular-nums [&_svg]:size-3.5',
              good ? 'text-success-foreground' : 'text-danger-foreground',
            )}
          >
            {delta > 0 ? <ArrowUpRight aria-hidden /> : <ArrowDownRight aria-hidden />}
            {Math.abs(delta)}%
            <span className="sr-only">{delta > 0 ? 'up' : 'down'} from the previous period</span>
          </span>
        ) : null}
      </div>
      {hint ? <p className="text-muted-foreground mt-1 text-xs">{hint}</p> : null}
    </div>
  );
}
