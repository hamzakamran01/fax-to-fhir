'use client';

import { Check, LoaderCircle, RotateCcw, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import type { WriteStatus } from '@/lib/review/types';
import { shortDateTime } from '@/lib/ui/format';
import { cn } from '@/lib/utils';

type Step = 'done' | 'current' | 'failed' | 'todo';

function Dot({ step }: { step: Step }) {
  return (
    <span
      aria-hidden
      className={cn(
        'flex size-6 shrink-0 items-center justify-center rounded-full border-2 [&_svg]:size-3.5',
        step === 'done' && 'border-success bg-success text-surface',
        step === 'current' && 'border-primary text-primary',
        step === 'failed' && 'border-danger bg-danger text-on-danger',
        step === 'todo' && 'border-border-strong text-subtle-foreground',
      )}
    >
      {step === 'done' ? <Check strokeWidth={3} /> : null}
      {step === 'current' ? <LoaderCircle className="animate-spin" /> : null}
      {step === 'failed' ? <X strokeWidth={3} /> : null}
    </span>
  );
}

/** Approved, sending, written: where this referral's EHR write stands. */
export function WriteTracker({
  write,
  canRetry,
  onRetry,
  busy,
}: {
  write: WriteStatus;
  canRetry: boolean;
  onRetry: () => void;
  busy: boolean;
}) {
  const sendStep: Step =
    write.state === 'written'
      ? 'done'
      : write.state === 'failed'
        ? 'failed'
        : write.state === 'sending' || write.state === 'pending'
          ? 'current'
          : 'todo';
  const writtenStep: Step = write.state === 'written' ? 'done' : 'todo';
  const resources = write.resource_ids ? Object.keys(write.resource_ids).length : 0;
  const steps: Array<[Step, string, string]> = [
    ['done', 'Approved', 'Queued for the EHR'],
    [
      sendStep,
      write.state === 'failed' ? 'Write failed' : 'Sending',
      write.state === 'failed'
        ? `${write.attempts} attempts · ${write.last_error ?? 'unknown error'}`
        : write.state === 'pending' && write.attempts > 0
          ? `Retrying (attempt ${write.attempts + 1})`
          : 'Transaction bundle with Provenance',
    ],
    [
      writtenStep,
      'Written to EHR',
      write.state === 'written'
        ? `${resources} resources · ${write.created_count ?? 0} new, ${write.existing_count ?? 0} already present${write.written_at ? ` · ${shortDateTime(write.written_at)}` : ''}`
        : 'Waiting',
    ],
  ];
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        'border-border flex flex-wrap items-center gap-x-6 gap-y-3 border-b px-5 py-3',
        write.state === 'failed'
          ? 'bg-danger-subtle/60'
          : write.state === 'written'
            ? 'bg-success-subtle/50'
            : 'bg-primary-subtle/40',
      )}
    >
      <ol className="flex flex-1 flex-wrap items-center gap-x-3 gap-y-2">
        {steps.map(([step, title, hint], i) => (
          <li key={title} className="flex items-center gap-3">
            <Dot step={step} />
            <span className="min-w-0">
              <span className="block text-sm font-medium">{title}</span>
              <span className="text-muted-foreground block text-xs">{hint}</span>
            </span>
            {i < steps.length - 1 ? (
              <span className="bg-border-strong mx-1 hidden h-px w-10 sm:block" aria-hidden />
            ) : null}
          </li>
        ))}
      </ol>
      {write.state === 'failed' && canRetry ? (
        <Button size="sm" variant="outline" onClick={onRetry} disabled={busy}>
          <RotateCcw aria-hidden /> Retry write
        </Button>
      ) : null}
    </div>
  );
}
