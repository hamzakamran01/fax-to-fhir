import { cn } from '@/lib/utils';

/** Always-visible notice. The app must never be mistaken for a system holding real PHI. */
export function SyntheticDataBanner({ className }: { className?: string }) {
  return (
    <div
      role="note"
      aria-label="Synthetic data notice"
      className={cn(
        'border-border bg-muted rounded-lg border px-4 py-2 text-sm font-medium',
        className,
      )}
    >
      Demo environment. All patients and documents are synthetic. Do not enter real patient data.
    </div>
  );
}
