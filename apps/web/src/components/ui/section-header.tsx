import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

/** Heading for a section inside a panel or card, with an optional line and trailing action. */
export function SectionHeader({
  id,
  title,
  description,
  action,
  as: Heading = 'h3',
  size = 'md',
  className,
}: {
  id?: string;
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  as?: 'h2' | 'h3' | 'h4';
  /** ``lg`` for page-level sections, ``md`` inside panels and cards. */
  size?: 'md' | 'lg';
  className?: string;
}) {
  return (
    <div className={cn('flex items-start justify-between gap-3', className)}>
      <div className="min-w-0">
        <Heading
          id={id}
          className={cn('font-semibold tracking-tight', size === 'lg' ? 'text-lg' : 'text-sm')}
        >
          {title}
        </Heading>
        {description ? (
          <p
            className={cn('text-muted-foreground mt-1', size === 'lg' ? 'text-sm' : 'text-[13px]')}
          >
            {description}
          </p>
        ) : null}
      </div>
      {action ? <div className="flex shrink-0 items-center gap-2">{action}</div> : null}
    </div>
  );
}
