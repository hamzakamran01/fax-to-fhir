import { cva, type VariantProps } from 'class-variance-authority';
import type { ComponentProps } from 'react';
import { cn } from '@/lib/utils';

export const badgeVariants = cva(
  'inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-medium whitespace-nowrap [&_svg]:size-3.5 [&_svg]:shrink-0',
  {
    variants: {
      tone: {
        neutral: 'border-border bg-surface-muted text-muted-foreground',
        primary: 'border-transparent bg-primary-subtle text-primary-subtle-foreground',
        success: 'border-transparent bg-success-subtle text-success-foreground',
        warning: 'border-transparent bg-warning-subtle text-warning-foreground',
        danger: 'border-transparent bg-danger-subtle text-danger-foreground',
        info: 'border-transparent bg-info-subtle text-info-foreground',
        outline: 'border-border-strong bg-transparent text-foreground',
        solidDanger: 'border-transparent bg-danger text-on-danger',
      },
    },
    defaultVariants: { tone: 'neutral' },
  },
);

export type BadgeTone = NonNullable<VariantProps<typeof badgeVariants>['tone']>;

const DOT: Record<BadgeTone, string> = {
  neutral: 'bg-subtle-foreground',
  primary: 'bg-primary',
  success: 'bg-success',
  warning: 'bg-warning',
  danger: 'bg-danger',
  info: 'bg-info',
  outline: 'bg-foreground',
  solidDanger: 'bg-on-danger',
};

export function Badge({
  className,
  tone,
  dot = false,
  children,
  ...props
}: ComponentProps<'span'> &
  VariantProps<typeof badgeVariants> & {
    /** A small status dot before the text (the text still carries the meaning). */
    dot?: boolean;
  }) {
  return (
    <span data-slot="badge" className={cn(badgeVariants({ tone }), className)} {...props}>
      {dot ? (
        <span
          aria-hidden
          className={cn('size-1.5 shrink-0 rounded-full', DOT[tone ?? 'neutral'])}
        />
      ) : null}
      {children}
    </span>
  );
}
