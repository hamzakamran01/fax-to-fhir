import type { ReactNode } from 'react';
import { LogoMark } from '@/components/brand/logo';
import { SyntheticDataBanner } from '@/components/synthetic-data-banner';
import { Skeleton } from '@/components/ui/skeleton';

/**
 * The app frame drawn while a page renders on the server: same rail, banner and
 * top bar as the real shell, so the layout does not jump when it arrives.
 */
export function ShellSkeleton({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-dvh overflow-hidden" aria-busy="true">
      <div className="bg-nav border-nav-border flex w-16 shrink-0 flex-col border-r lg:w-60">
        <div className="flex h-14 items-center gap-2.5 px-4">
          <LogoMark />
          <Skeleton className="bg-nav-active hidden h-4 w-24 lg:block" />
        </div>
        <div className="flex flex-col gap-2 px-3 pt-6">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="bg-nav-active h-9" />
          ))}
        </div>
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <SyntheticDataBanner />
        <div className="border-border bg-surface/80 flex h-12 items-center border-b px-4 lg:px-6">
          <Skeleton className="h-4 w-32" />
        </div>
        <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
        <p role="status" className="sr-only">
          Loading
        </p>
      </div>
    </div>
  );
}
