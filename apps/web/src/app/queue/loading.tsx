import { ShellSkeleton } from '@/components/shell/shell-skeleton';
import { Skeleton } from '@/components/ui/skeleton';

export default function QueueLoading() {
  return (
    <ShellSkeleton>
      <div className="mx-auto flex max-w-[1400px] flex-col gap-6 px-6 py-6 lg:px-8">
        <div className="space-y-2">
          <Skeleton className="h-6 w-44" />
          <Skeleton className="h-4 w-96 max-w-full" />
        </div>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
          {[0, 1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-[84px] rounded-lg" />
          ))}
        </div>
        <Skeleton className="h-10 rounded-lg" />
        <div className="border-border bg-surface overflow-hidden rounded-lg border">
          {Array.from({ length: 8 }, (_, i) => (
            <div key={i} className="border-border flex items-center gap-4 border-b px-5 py-3.5">
              <Skeleton className="h-5 w-16" />
              <Skeleton className="h-4 flex-1" />
              <Skeleton className="h-5 w-28" />
              <Skeleton className="h-4 w-20" />
            </div>
          ))}
        </div>
      </div>
    </ShellSkeleton>
  );
}
