'use client';

import { CircleCheck, ExternalLink, LoaderCircle, RotateCcw } from 'lucide-react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useState, useTransition } from 'react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { humanize, relativeTime, shortDateTime, shortId } from '@/lib/ui/format';

export interface StuckDocument {
  document_id: string;
  state: string;
  stage: string;
  attempts: number;
  last_error: string | null;
  failed_at: string | null;
  received_at: string | null;
}

const REFUSED: Record<string, string> = {
  not_dead: 'It was already replayed.',
  not_replayable: 'A reviewer already owns this document.',
  no_prior_state: 'Its earlier state is not in the audit trail.',
};

/**
 * Documents whose pipeline stage ran out of retries (threat model R4). A replay
 * runs the failed stage again once the cause is fixed; the result still goes
 * through review before anything is written.
 */
export function StuckDocuments({ items, now }: { items: StuckDocument[]; now: number }) {
  const router = useRouter();
  const [, startTransition] = useTransition();
  const [replaying, setReplaying] = useState<string | null>(null);

  async function replay(item: StuckDocument) {
    setReplaying(item.document_id);
    const response = await fetch(`/api/v1/documents/${item.document_id}/replay`, {
      method: 'POST',
    }).catch(() => null);
    setReplaying(null);
    if (response?.ok) {
      toast.success(`${humanize(item.stage)} queued again`, {
        description: `Document #${shortId(item.document_id)}`,
      });
      startTransition(() => router.refresh());
      return;
    }
    const body = (await response?.json().catch(() => null)) as {
      detail?: { reason?: string };
    } | null;
    toast.error('The document could not be replayed.', {
      description: REFUSED[body?.detail?.reason ?? ''],
    });
    startTransition(() => router.refresh());
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Stuck in the pipeline</CardTitle>
        <span className="text-muted-foreground text-xs">
          A stage failed on every retry. Fix the cause, then replay: the stage runs again and the
          result still goes to review.
        </span>
      </CardHeader>
      {items.length === 0 ? (
        <CardContent className="text-muted-foreground flex items-center gap-2 text-sm">
          <CircleCheck className="text-success size-4" aria-hidden /> Nothing is stuck.
        </CardContent>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Documents whose stage ran out of retries</caption>
            <thead className="bg-surface-muted text-muted-foreground text-xs">
              <tr className="border-border border-b">
                <th scope="col" className="px-4 py-2 font-medium">
                  Document
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  Failed stage
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  Failed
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
              {items.map((item) => (
                <tr key={`${item.document_id}-${item.stage}`}>
                  <td className="px-4 py-3">
                    <Link
                      href={`/documents/${item.document_id}`}
                      className="text-primary inline-flex items-center gap-1 font-mono text-xs font-medium hover:underline"
                    >
                      #{shortId(item.document_id)} <ExternalLink className="size-3" aria-hidden />
                    </Link>
                    <div className="text-subtle-foreground text-[11px]">
                      {item.state === 'DEAD_LETTER' ? 'Dead letter' : humanize(item.state)}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs">{humanize(item.stage)}</td>
                  <td className="px-4 py-3 text-xs">
                    {item.failed_at ? (
                      <time dateTime={item.failed_at} title={shortDateTime(item.failed_at)}>
                        {relativeTime(item.failed_at, now)}
                      </time>
                    ) : (
                      '-'
                    )}
                  </td>
                  <td className="px-4 py-3 text-xs tabular-nums">{item.attempts}</td>
                  <td className="px-4 py-3">
                    <Badge tone="danger" className="font-mono">
                      {item.last_error ?? 'Unknown'}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={replaying === item.document_id}
                      onClick={() => void replay(item)}
                    >
                      {replaying === item.document_id ? (
                        <LoaderCircle className="animate-spin" aria-hidden />
                      ) : (
                        <RotateCcw aria-hidden />
                      )}
                      Replay
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
