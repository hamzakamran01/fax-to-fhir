import { ShellSkeleton } from '@/components/shell/shell-skeleton';
import { Skeleton } from '@/components/ui/skeleton';

export default function OperationsLoading() {
  return (
    <ShellSkeleton>
      <div className="mx-auto flex max-w-[1400px] flex-col gap-6 px-6 py-6 lg:px-8">
        <Skeleton className="h-6 w-40" />
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-28 rounded-lg" />
          ))}
        </div>
        <Skeleton className="h-72 rounded-lg" />
        <div className="grid gap-3 lg:grid-cols-2">
          <Skeleton className="h-56 rounded-lg" />
          <Skeleton className="h-56 rounded-lg" />
        </div>
      </div>
    </ShellSkeleton>
  );
}
