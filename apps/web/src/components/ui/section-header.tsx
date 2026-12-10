import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

/** Heading for a section inside a panel or card, with an optional line and trailing action. */
export function SectionHeader({
  id,
  title,
  description,
  action,
  as: Heading = 'h3',
  className,
}: {
  id?: string;
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  as?: 'h2' | 'h3' | 'h4';
  className?: string;
}) {
  return (
    <div className={cn('flex items-start justify-between gap-3', className)}>
      <div className="min-w-0">
        <Heading id={id} className="text-sm font-semibold tracking-tight">
          {title}
        </Heading>
        {description ? (
          <p className="text-muted-foreground mt-1 text-[13px]">{description}</p>
        ) : null}
      </div>
      {action ? <div className="flex shrink-0 items-center gap-2">{action}</div> : null}
    </div>
  );
}
