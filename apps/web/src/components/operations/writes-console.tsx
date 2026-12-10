'use client';

import {
  CircleCheck,
  CirclePause,
  CirclePlay,
  CircleX,
  Clock,
  ExternalLink,
  LoaderCircle,
  OctagonPause,
  RotateCcw,
  Send,
} from 'lucide-react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { type ReactNode, useState, useTransition } from 'react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog, DialogBody, DialogContent, DialogFooter } from '@/components/ui/dialog';
import { relativeTime, shortDateTime, shortId } from '@/lib/ui/format';
import { cn } from '@/lib/utils';

export interface FailedWrite {
  document_id: string;
  idempotency_key: string;
  attempts: number;
  last_error: string | null;
  approved_at: string | null;
  received_at: string | null;
}

function Stat({
  label,
  value,
  icon,
  tone,
}: {
  label: string;
  value: number;
  icon: ReactNode;
  tone: string;
}) {
  return (
    <div className="bg-surface border-border flex items-center gap-3 rounded-lg border p-3.5 shadow-sm">
      <span
        className={cn(
          'flex size-9 items-center justify-center rounded-md [&_svg]:size-[18px]',
          tone,
        )}
      >
        {icon}
      </span>
      <span>
        <span className="text-muted-foreground block text-xs font-medium">{label}</span>
        <span className="block text-2xl leading-tight font-semibold tabular-nums">{value}</span>
      </span>
    </div>
  );
}

export function WritesConsole({
  paused,
  counts,
  failed,
  canOperate,
  now,
}: {
  paused: boolean;
  counts: Record<string, number>;
  failed: FailedWrite[] | null;
  canOperate: boolean;
  now: number;
}) {
  const router = useRouter();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [retrying, setRetrying] = useState<string | null>(null);
  const [, startTransition] = useTransition();

  async function setPaused(next: boolean) {
    setBusy(true);
    const response = await fetch('/api/v1/writes/paused', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paused: next }),
    }).catch(() => null);
    setBusy(false);
    setConfirm(false);
    if (response?.ok) {
      if (next) {
        toast.warning('All EHR writes paused', {
          description: 'Approvals keep queueing. Nothing is sent until you resume.',
        });
      } else {
        toast.success('EHR writes resumed', { description: 'Queued approvals are being sent.' });
      }
      startTransition(() => router.refresh());
    } else toast.error('The switch could not be changed. Try again.');
  }

  async function retry(item: FailedWrite) {
    setRetrying(item.document_id);
    const response = await fetch(`/api/v1/documents/${item.document_id}/retry-write`, {
      method: 'POST',
    }).catch(() => null);
    setRetrying(null);
    if (response?.ok) {
      toast.success('Write queued again', {
        description: `Document #${shortId(item.document_id)}`,
      });
      startTransition(() => router.refresh());
    } else toast.error('The write could not be retried.');
  }

  return (
    <div className="flex flex-col gap-6">
      <Card className={cn('overflow-hidden', paused && 'border-danger/60 ring-danger/30 ring-2')}>
        <div className="flex flex-wrap items-center gap-5 p-5">
          <span
            className={cn(
              'flex size-12 shrink-0 items-center justify-center rounded-xl [&_svg]:size-6',
              paused ? 'bg-danger text-on-danger' : 'bg-success-subtle text-success-foreground',
            )}
          >
            {paused ? <CirclePause aria-hidden /> : <CirclePlay aria-hidden />}
          </span>
          <div className="min-w-0 flex-1">
            <h2 className="text-base font-semibold" aria-live="polite">
              {paused ? 'EHR writes are paused' : 'EHR writes are running'}
            </h2>
            <p className="text-muted-foreground mt-0.5 text-sm">
              {paused
                ? 'Approvals are kept in the outbox and nothing is sent to the EHR. Resume to send them in order.'
                : 'Approved referrals are written to the EHR within about a second. Pausing stops new writes within one second; a write already on the wire finishes safely.'}
            </p>
          </div>
          {canOperate ? (
            paused ? (
              <Button
                variant="primary"
                size="lg"
                disabled={busy}
                onClick={() => void setPaused(false)}
              >
                {busy ? (
                  <LoaderCircle className="animate-spin" aria-hidden />
                ) : (
                  <CirclePlay aria-hidden />
                )}
                Resume writes
              </Button>
            ) : (
              <Button variant="danger" size="lg" disabled={busy} onClick={() => setConfirm(true)}>
                <OctagonPause aria-hidden />
                Pause all writes
              </Button>
            )
          ) : (
            <Badge>Supervisors control this switch</Badge>
          )}
        </div>
      </Card>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat
          label="Queued"
          value={counts.pending ?? 0}
          icon={<Clock aria-hidden />}
          tone="bg-primary-subtle text-primary-subtle-foreground"
        />
        <Stat
          label="Sending now"
          value={counts.sending ?? 0}
          icon={<Send aria-hidden />}
          tone="bg-primary-subtle text-primary-subtle-foreground"
        />
        <Stat
          label="Written"
          value={counts.written ?? 0}
          icon={<CircleCheck aria-hidden />}
          tone="bg-success-subtle text-success-foreground"
        />
        <Stat
          label="Failed"
          value={counts.failed ?? 0}
          icon={<CircleX aria-hidden />}
          tone={
            (counts.failed ?? 0) > 0
              ? 'bg-danger-subtle text-danger-foreground'
              : 'bg-surface-muted text-muted-foreground'
          }
        />
      </div>

      {failed ? (
        <Card>
          <CardHeader>
            <CardTitle>Failed writes</CardTitle>
            <span className="text-muted-foreground text-xs">
              Each retry reuses the approval key, so it never creates duplicates.
            </span>
          </CardHeader>
          {failed.length === 0 ? (
            <CardContent className="text-muted-foreground flex items-center gap-2 text-sm">
              <CircleCheck className="text-success size-4" aria-hidden /> No failed writes.
            </CardContent>
          ) : (
            <div className="overflow-x-auto">
              <table className="density-rows w-full text-left text-sm">
                <caption className="sr-only">Failed EHR writes, newest first</caption>
                <thead className="bg-surface-muted text-muted-foreground text-xs">
                  <tr className="border-border border-b">
                    <th scope="col" className="px-4 py-2 font-medium">
                      Document
                    </th>
                    <th scope="col" className="px-4 py-2 font-medium">
                      Approved
                    </th>
                    <th scope="col" className="px-4 py-2 font-medium">
                      Attempts
                    </th>
                    <th scope="col" className="px-4 py-2 font-medium">
                      Last error
                    </th>
                    <th scope="col" className="px-4 py-2 text-right font-medium">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-border divide-y">
                  {failed.map((f) => (
                    <tr key={f.document_id}>
                      <td className="px-4 py-3">
                        <Link
                          href={`/documents/${f.document_id}`}
                          className="text-primary inline-flex items-center gap-1 font-mono text-xs font-medium hover:underline"
                        >
                          #{shortId(f.document_id)} <ExternalLink className="size-3" aria-hidden />
                        </Link>
                      </td>
                      <td className="px-4 py-3 text-xs">
                        {f.approved_at ? (
                          <time dateTime={f.approved_at} title={shortDateTime(f.approved_at)}>
                            {relativeTime(f.approved_at, now)}
                          </time>
                        ) : (
                          '-'
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs tabular-nums">{f.attempts}</td>
                      <td className="px-4 py-3">
                        <Badge tone="danger" className="font-mono">
                          {f.last_error ?? 'Unknown'}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={!canOperate || retrying === f.document_id}
                          onClick={() => void retry(f)}
                        >
                          {retrying === f.document_id ? (
                            <LoaderCircle className="animate-spin" aria-hidden />
                          ) : (
                            <RotateCcw aria-hidden />
                          )}
                          Retry
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      ) : null}

      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent
          size="sm"
          title="Pause all EHR writes?"
          description="Use this during an EHR incident or if wrong data is being written."
        >
          <DialogBody>
            <ul className="text-muted-foreground list-disc space-y-1 pl-5 text-sm">
              <li>No new write starts after about one second.</li>
              <li>Reviewers can keep approving; approvals wait in the outbox.</li>
              <li>The change is recorded in the audit trail with your name.</li>
            </ul>
          </DialogBody>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setConfirm(false)} disabled={busy}>
              Cancel
            </Button>
            <Button variant="danger" onClick={() => void setPaused(true)} disabled={busy} autoFocus>
              {busy ? (
                <LoaderCircle className="animate-spin" aria-hidden />
              ) : (
                <OctagonPause aria-hidden />
              )}
              Pause writes
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
