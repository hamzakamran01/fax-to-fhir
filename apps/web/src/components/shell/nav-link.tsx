'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

export function NavLink({
  href,
  icon,
  label,
  count,
  countTone = 'neutral',
}: {
  href: string;
  icon: ReactNode;
  label: string;
  count?: number | undefined;
  countTone?: 'neutral' | 'danger';
}) {
  const path = usePathname();
  const active =
    path === href ||
    (href !== '/' && path.startsWith(`${href}/`)) ||
    (href === '/queue' && path.startsWith('/documents/'));
  return (
    <Link
      href={href}
      aria-current={active ? 'page' : undefined}
      title={label}
      className={cn(
        'text-nav-muted hover:text-nav-foreground hover:bg-nav-active relative flex h-9 items-center gap-2.5 rounded-md px-2.5 text-sm font-medium transition-colors [&_svg]:size-[18px] [&_svg]:shrink-0',
        active &&
          'bg-nav-active text-nav-foreground before:bg-primary before:absolute before:inset-y-2 before:-left-3 before:w-1 before:rounded-r-full',
      )}
    >
      {icon}
      <span className="hidden flex-1 lg:inline">{label}</span>
      {count !== undefined && count > 0 ? (
        <span
          className={cn(
            'absolute top-0.5 right-0.5 min-w-4 rounded-full px-1 text-center text-[10px] leading-4 font-semibold tabular-nums lg:static lg:min-w-5 lg:text-[11px] lg:leading-5',
            countTone === 'danger'
              ? 'bg-danger text-on-danger'
              : 'bg-nav-border text-nav-foreground',
          )}
        >
          {count}
          <span className="sr-only"> {countTone === 'danger' ? 'failed' : 'waiting'}</span>
        </span>
      ) : null}
    </Link>
  );
}
