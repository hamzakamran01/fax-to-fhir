import { FlaskConical } from 'lucide-react';
import { cn } from '@/lib/utils';

/** Always-visible notice. The app must never be mistaken for a system holding real PHI. */
export function SyntheticDataBanner({ className }: { className?: string }) {
  return (
    <div
      role="note"
      aria-label="Synthetic data notice"
      className={cn(
        'bg-warning-subtle text-warning-foreground border-warning/40 flex items-center justify-center gap-2 border-b px-4 py-1.5 text-xs font-medium',
        className,
      )}
    >
      <FlaskConical className="size-3.5 shrink-0" aria-hidden />
      <span>
        Demo environment. All patients and documents are synthetic. Do not enter real patient data.
      </span>
    </div>
  );
}
