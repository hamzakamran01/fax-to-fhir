'use client';

import { useRef, type KeyboardEvent, type ReactNode } from 'react';
import { cn } from '@/lib/utils';

export interface Segment<T extends string> {
  value: T;
  label: ReactNode;
  /** Accessible name when the label is an icon only. */
  title?: string;
}

/** A small radio group drawn as joined buttons; arrow keys move between options. */
export function SegmentedControl<T extends string>({
  value,
  onChange,
  segments,
  label,
  size = 'sm',
  className,
}: {
  value: T;
  onChange: (value: T) => void;
  segments: ReadonlyArray<Segment<T>>;
  label: string;
  size?: 'xs' | 'sm';
  className?: string;
}) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);

  function onKey(event: KeyboardEvent, index: number) {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const next = (index + step + segments.length) % segments.length;
    const segment = segments[next];
    if (!segment) return;
    onChange(segment.value);
    refs.current[next]?.focus();
  }

  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={cn(
        'bg-surface-muted border-border inline-flex items-center gap-0.5 rounded-md border p-0.5',
        className,
      )}
    >
      {segments.map((segment, index) => {
        const selected = segment.value === value;
        return (
          <button
            key={segment.value}
            ref={(el) => {
              refs.current[index] = el;
            }}
            type="button"
            role="radio"
            aria-checked={selected}
            aria-label={segment.title}
            title={segment.title}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(segment.value)}
            onKeyDown={(e) => onKey(e, index)}
            className={cn(
              'inline-flex items-center justify-center gap-1.5 rounded font-medium transition-colors [&_svg]:size-3.5',
              size === 'xs' ? 'h-6 px-2 text-xs' : 'h-7 px-2.5 text-[13px]',
              selected
                ? 'bg-surface text-foreground shadow-sm'
                : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {segment.label}
          </button>
        );
      })}
    </div>
  );
}
