import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

export interface DescriptionItem {
  term: ReactNode;
  value: ReactNode;
  /** Optional trailing cell (confidence, a jump-to-evidence button). */
  meta?: ReactNode;
  key?: string;
}

/** Term and value rows, aligned on a grid; empty values read "Not read" in muted text. */
export function DescriptionList({
  items,
  termWidth = '8.5rem',
  className,
}: {
  items: DescriptionItem[];
  termWidth?: string;
  className?: string;
}) {
  return (
    <dl className={cn('divide-border divide-y text-sm', className)}>
      {items.map((item, i) => (
        <div
          key={item.key ?? i}
          className="grid items-center gap-3 py-1.5"
          style={{ gridTemplateColumns: `${termWidth} minmax(0,1fr) auto` }}
        >
          <dt className="text-muted-foreground text-xs">{item.term}</dt>
          <dd className="min-w-0 truncate">
            {item.value ?? <span className="text-muted-foreground">Not read</span>}
          </dd>
          <dd className="flex items-center gap-2">{item.meta}</dd>
        </div>
      ))}
    </dl>
  );
}
