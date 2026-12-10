import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

/** What to show when a list or panel has nothing yet: what it is, why, and what to do. */
export function EmptyState({
  icon,
  title,
  children,
  action,
  size = 'md',
  className,
}: {
  icon?: ReactNode;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  size?: 'sm' | 'md';
  className?: string;
}) {
  return (
    <div
      className={cn(
        'flex flex-col items-center text-center',
        size === 'md' ? 'gap-3 px-6 py-12' : 'gap-2 px-4 py-6',
        className,
      )}
    >
      {icon ? (
        <span
          aria-hidden
          className={cn(
            'bg-surface-muted text-muted-foreground ring-border flex items-center justify-center rounded-xl ring-1',
            size === 'md' ? 'size-11 [&_svg]:size-5' : 'size-9 [&_svg]:size-4',
          )}
        >
          {icon}
        </span>
      ) : null}
      <div className="max-w-sm space-y-1">
        <p className={cn('font-semibold', size === 'md' ? 'text-sm' : 'text-[13px]')}>{title}</p>
        {children ? <div className="text-muted-foreground text-[13px]">{children}</div> : null}
      </div>
      {action ? <div className="flex flex-wrap justify-center gap-2 pt-1">{action}</div> : null}
    </div>
  );
}
