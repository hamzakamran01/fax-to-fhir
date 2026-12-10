import { useId, type ComponentProps, type ReactElement, type ReactNode } from 'react';
import { cn } from '@/lib/utils';

const FIELD =
  'border-border-strong bg-surface text-foreground placeholder:text-subtle-foreground h-(--control-height) w-full rounded-md border px-2.5 text-sm shadow-sm transition-colors focus-visible:border-ring focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-ring/40 disabled:cursor-not-allowed disabled:opacity-60 aria-invalid:border-danger';

export function Input({ className, ...props }: ComponentProps<'input'>) {
  return <input className={cn(FIELD, className)} {...props} />;
}

export function NativeSelect({ className, ...props }: ComponentProps<'select'>) {
  return <select className={cn(FIELD, 'pr-8', className)} {...props} />;
}

const AREA =
  'border-border-strong bg-surface text-foreground placeholder:text-subtle-foreground w-full rounded-md border p-2.5 text-sm leading-relaxed shadow-sm transition-colors focus-visible:border-ring focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-ring/40 disabled:cursor-not-allowed disabled:opacity-60 aria-invalid:border-danger';

export function Textarea({ className, ...props }: ComponentProps<'textarea'>) {
  return <textarea className={cn(AREA, className)} {...props} />;
}

export function Label({ className, ...props }: ComponentProps<'label'>) {
  return <label className={cn('text-foreground text-[13px] font-medium', className)} {...props} />;
}

/**
 * Label, control, hint and error wired together: the control gets an id,
 * ``aria-describedby`` for the hint and error, and ``aria-invalid`` when there
 * is an error. ``children`` is a render function receiving those props.
 */
export function Field({
  label,
  hint,
  error,
  action,
  className,
  children,
}: {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  /** Small control at the end of the label row (for example "Reset"). */
  action?: ReactNode;
  className?: string;
  children: (control: {
    id: string;
    'aria-describedby'?: string;
    'aria-invalid'?: true;
  }) => ReactElement;
}) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(' ') || undefined;
  return (
    <div className={cn('space-y-1.5', className)}>
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor={id}>{label}</Label>
        {action}
      </div>
      {children({
        id,
        ...(describedBy ? { 'aria-describedby': describedBy } : {}),
        ...(error ? { 'aria-invalid': true as const } : {}),
      })}
      {hint ? (
        <p id={hintId} className="text-muted-foreground text-xs">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} className="text-danger-foreground text-xs font-medium">
          {error}
        </p>
      ) : null}
    </div>
  );
}
