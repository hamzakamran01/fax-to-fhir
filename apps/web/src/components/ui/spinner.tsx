import { LoaderCircle } from 'lucide-react';
import type { ComponentProps } from 'react';
import { cn } from '@/lib/utils';

/** Indeterminate progress. Decorative unless given a ``label``, which screen readers announce. */
export function Spinner({
  className,
  label,
  ...props
}: ComponentProps<'svg'> & { label?: string }) {
  return (
    <>
      <LoaderCircle
        aria-hidden
        className={cn('size-4 shrink-0 animate-spin motion-reduce:animate-none', className)}
        {...props}
      />
      {label ? <span className="sr-only">{label}</span> : null}
    </>
  );
}

/** A spinner with visible text, for panels that are fetching. */
export function LoadingState({ label, className }: { label: string; className?: string }) {
  return (
    <p
      role="status"
      className={cn('text-muted-foreground flex items-center gap-2 p-6 text-sm', className)}
    >
      <Spinner /> {label}
    </p>
  );
}
