'use client';

import { RadioGroup as R } from 'radix-ui';
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

/** A radio group drawn as selectable cards (label plus optional hint). */
export function RadioCards<T extends string>({
  value,
  onChange,
  options,
  label,
  className,
  disabled,
}: {
  value: T | '';
  onChange: (value: T) => void;
  options: Array<{ value: T; label: ReactNode; hint?: ReactNode }>;
  label: string;
  className?: string;
  disabled?: boolean;
}) {
  return (
    <R.Root
      aria-label={label}
      value={value}
      onValueChange={(v) => onChange(v as T)}
      disabled={disabled}
      className={cn('grid gap-2', className)}
    >
      {options.map((o) => (
        <R.Item
          key={o.value}
          value={o.value}
          className="border-border bg-surface hover:border-border-strong data-[state=checked]:border-primary data-[state=checked]:bg-primary-subtle/60 data-[state=checked]:ring-primary flex items-start gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors data-[state=checked]:ring-1"
        >
          <span className="border-border-strong mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border bg-surface">
            <R.Indicator className="bg-primary size-2 rounded-full" />
          </span>
          <span className="min-w-0">
            <span className="block text-sm font-medium">{o.label}</span>
            {o.hint ? <span className="text-muted-foreground block text-xs">{o.hint}</span> : null}
          </span>
        </R.Item>
      ))}
    </R.Root>
  );
}
