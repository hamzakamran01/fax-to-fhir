import { cva, type VariantProps } from 'class-variance-authority';
import { CircleAlert, CircleCheck, Info, TriangleAlert } from 'lucide-react';
import type { ComponentProps, ReactNode } from 'react';
import { cn } from '@/lib/utils';

const calloutVariants = cva(
  'flex gap-2.5 rounded-lg border p-3 text-[13px] leading-relaxed [&>svg]:mt-0.5 [&>svg]:size-4 [&>svg]:shrink-0',
  {
    variants: {
      tone: {
        info: 'border-info/30 bg-info-subtle text-info-foreground',
        success: 'border-success/30 bg-success-subtle text-success-foreground',
        warning: 'border-warning/40 bg-warning-subtle text-warning-foreground',
        danger: 'border-danger/30 bg-danger-subtle text-danger-foreground',
        neutral: 'border-border bg-surface-muted text-foreground',
      },
    },
    defaultVariants: { tone: 'info' },
  },
);

type Tone = NonNullable<VariantProps<typeof calloutVariants>['tone']>;

const ICONS: Record<Tone, ReactNode> = {
  info: <Info aria-hidden />,
  success: <CircleCheck aria-hidden />,
  warning: <TriangleAlert aria-hidden />,
  danger: <CircleAlert aria-hidden />,
  neutral: <Info aria-hidden />,
};

/**
 * An inline message about the surrounding content. Danger callouts are
 * announced (role="alert"); the others are polite notes.
 */
export function Callout({
  tone = 'info',
  title,
  action,
  icon,
  className,
  children,
  ...props
}: Omit<ComponentProps<'div'>, 'title'> &
  VariantProps<typeof calloutVariants> & {
    title?: ReactNode;
    action?: ReactNode;
    icon?: ReactNode;
  }) {
  const key = tone ?? 'info';
  return (
    <div
      role={key === 'danger' ? 'alert' : 'note'}
      className={cn(calloutVariants({ tone }), className)}
      {...props}
    >
      {icon ?? ICONS[key]}
      <div className="min-w-0 flex-1 space-y-1">
        {title ? <p className="font-semibold">{title}</p> : null}
        {children ? <div className="text-current/90">{children}</div> : null}
        {action ? <div className="flex flex-wrap gap-2 pt-1">{action}</div> : null}
      </div>
    </div>
  );
}
