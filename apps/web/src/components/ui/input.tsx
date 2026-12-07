import type { ComponentProps } from 'react';
import { cn } from '@/lib/utils';

const FIELD =
  'border-border-strong bg-surface text-foreground placeholder:text-subtle-foreground h-9 w-full rounded-md border px-2.5 text-sm shadow-sm transition-colors focus-visible:border-ring focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-ring/40 disabled:cursor-not-allowed disabled:opacity-60 aria-invalid:border-danger';

export function Input({ className, ...props }: ComponentProps<'input'>) {
  return <input className={cn(FIELD, className)} {...props} />;
}

export function NativeSelect({ className, ...props }: ComponentProps<'select'>) {
  return <select className={cn(FIELD, 'pr-8', className)} {...props} />;
}

export function Label({ className, ...props }: ComponentProps<'label'>) {
  return <label className={cn('text-foreground text-[13px] font-medium', className)} {...props} />;
}
