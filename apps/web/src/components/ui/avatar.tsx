import { initials } from '@/lib/ui/format';
import { cn } from '@/lib/utils';

const SIZES = { sm: 'size-6 text-[10px]', md: 'size-8 text-xs', lg: 'size-10 text-sm' } as const;

/** Initials in a circle. Decorative: the name is always shown or labelled next to it. */
export function Avatar({
  name,
  size = 'md',
  className,
}: {
  name: string;
  size?: keyof typeof SIZES;
  className?: string;
}) {
  return (
    <span
      aria-hidden
      className={cn(
        'bg-primary-subtle text-primary-subtle-foreground ring-surface inline-flex shrink-0 items-center justify-center rounded-full font-semibold ring-2',
        SIZES[size],
        className,
      )}
    >
      {initials(name)}
    </span>
  );
}
