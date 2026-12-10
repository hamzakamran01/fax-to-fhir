import { ShellSkeleton } from '@/components/shell/shell-skeleton';
import { Skeleton } from '@/components/ui/skeleton';

export default function DocumentLoading() {
  return (
    <ShellSkeleton>
      <div className="flex h-full flex-col">
        <div className="border-border bg-surface flex items-center gap-4 border-b px-5 py-3">
          <div className="flex-1 space-y-2">
            <Skeleton className="h-5 w-64" />
            <Skeleton className="h-3 w-80 max-w-full" />
          </div>
          <Skeleton className="h-9 w-24" />
          <Skeleton className="h-9 w-28" />
        </div>
        <div className="flex min-h-0 flex-1">
          <div className="bg-surface-sunken flex flex-1 items-center justify-center p-6">
            <Skeleton className="bg-surface aspect-[8.5/11] h-full max-h-[80vh] rounded-sm" />
          </div>
          <div className="border-border bg-surface hidden w-[420px] shrink-0 flex-col gap-3 border-l p-4 md:flex">
            <Skeleton className="h-9" />
            {Array.from({ length: 9 }, (_, i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        </div>
      </div>
    </ShellSkeleton>
  );
}
