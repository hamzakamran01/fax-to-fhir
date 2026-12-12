'use client';

import { CircleCheck, CircleX, LoaderCircle, MessageSquareText, Send } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  blockedText,
  confirmationBadge,
  errorText,
  type ConfirmationStatus,
  type ConfirmationView,
} from '@/lib/review/confirmation';
import { relativeTime, shortId } from '@/lib/ui/format';

const ERRORS: Record<string, string> = {
  already_requested: 'A confirmation for this referral is already queued or sent.',
  opted_out: 'This number has opted out of texts.',
  no_phone: 'No patient phone number was approved.',
  invalid_phone: 'The approved phone number is not a valid US number.',
  not_approved: 'Only approved referrals can be confirmed.',
  network: 'The server could not be reached. Check the connection and try again.',
};

async function load(documentId: string): Promise<ConfirmationView | null> {
  try {
    const response = await fetch(`/api/v1/documents/${documentId}/confirmations`, {
      cache: 'no-store',
    });
    return response.ok ? ((await response.json()) as ConfirmationView) : null;
  } catch {
    return null;
  }
}

async function post(
  path: string,
  json: unknown,
  headers: Record<string, string> = {},
): Promise<{ ok: boolean; reason: string }> {
  try {
    const response = await fetch(`/api/v1${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify(json),
    });
    const body = (await response.json().catch(() => ({}))) as { detail?: { reason?: string } };
    return { ok: response.ok, reason: body.detail?.reason ?? `http_${response.status}` };
  } catch {
    return { ok: false, reason: 'network' };
  }
}

function History({
  rows,
  me,
  now,
  canConfirm,
  busy,
  onResolve,
}: {
  rows: ConfirmationStatus[];
  me: string;
  now: number;
  canConfirm: boolean;
  busy: boolean;
  onResolve: (c: ConfirmationStatus, delivered: boolean) => void;
}) {
  if (!rows.length) {
    return <p className="text-muted-foreground text-[13px]">No confirmations yet.</p>;
  }
  return (
    <ul className="border-border divide-border divide-y rounded-lg border">
      {rows.map((c) => {
        const badge = confirmationBadge(c);
        const error = errorText(c.last_error);
        return (
          <li key={c.confirmation_id} className="space-y-2 p-3 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="flex items-center gap-2 font-medium tabular-nums">
                <MessageSquareText className="text-muted-foreground size-4" aria-hidden />
                {c.phone}
                {c.simulated ? <Badge tone="outline">Simulated</Badge> : null}
              </span>
              <Badge tone={badge.tone}>{badge.label}</Badge>
            </div>
            <p className="text-muted-foreground text-xs">
              Approved {relativeTime(c.requested_at, now)} by{' '}
              {c.requested_by === me ? 'you' : shortId(c.requested_by)}
              {c.sent_at ? `, sent ${relativeTime(c.sent_at, now)}` : ''}
              {c.replied_at ? `, reply ${relativeTime(c.replied_at, now)}` : ''}
            </p>
            {error && c.state !== 'sent' ? (
              <p className="text-muted-foreground text-xs">{error}</p>
            ) : null}
            {c.state === 'unknown' ? (
              <div className="bg-warning-subtle/60 space-y-2 rounded-md p-2.5 text-xs">
                <p>
                  The send may or may not have reached the patient, so it is never retried
                  automatically. Check the message in the SMS provider console, then record what you
                  found.
                </p>
                {canConfirm ? (
                  <div className="flex flex-wrap gap-2">
                    <Button size="sm" onClick={() => onResolve(c, true)} disabled={busy}>
                      <CircleCheck aria-hidden /> It was delivered
                    </Button>
                    <Button size="sm" onClick={() => onResolve(c, false)} disabled={busy}>
                      <CircleX aria-hidden /> It was not sent
                    </Button>
                  </div>
                ) : null}
              </div>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

/** SMS confirmation for an approved referral: preview, approve, follow up. */
export function ConfirmationPanel({
  documentId,
  segmentNo,
  canConfirm,
  me,
}: {
  documentId: string;
  segmentNo: number;
  canConfirm: boolean;
  me: string;
}) {
  const [view, setView] = useState<ConfirmationView | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());

  const reload = useCallback(async () => {
    const next = await load(documentId);
    setFailed(next === null);
    if (next) {
      setView(next);
      setNow(Date.now());
    }
  }, [documentId]);

  useEffect(() => {
    let current = true;
    void load(documentId).then((next) => {
      if (!current) return;
      setFailed(next === null);
      if (next) setView(next);
    });
    return () => {
      current = false;
    };
  }, [documentId]);

  if (failed && !view) {
    return (
      <p className="text-muted-foreground p-6 text-sm">
        Patient confirmations could not be loaded.{' '}
        <Button variant="link" onClick={() => void reload()}>
          Try again
        </Button>
      </p>
    );
  }
  if (!view) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 p-6 text-sm">
        <LoaderCircle className="size-4 animate-spin" aria-hidden /> Checking the patient number
      </p>
    );
  }

  const segment = view.segments.find((s) => s.segment_no === segmentNo);
  const rows = view.confirmations.filter((c) => c.segment_no === segmentNo);
  const blocked = blockedText(segment?.blocked_reason ?? null);

  async function approve() {
    if (!view) return;
    setBusy(true);
    const result = await post(
      `/documents/${documentId}/confirmations`,
      { segment_no: segmentNo },
      { 'Idempotency-Key': view.confirmation_id },
    );
    setBusy(false);
    if (result.ok) {
      toast.success('Confirmation queued', {
        description: view.provider
          ? 'The worker sends it once. Replies appear here.'
          : 'No SMS provider is configured, so it stays queued.',
      });
      await reload();
    } else toast.error(ERRORS[result.reason] ?? `The request failed (${result.reason}).`);
  }

  async function resolve(c: ConfirmationStatus, delivered: boolean) {
    setBusy(true);
    const result = await post(`/confirmations/${c.confirmation_id}/resolve`, { delivered });
    setBusy(false);
    if (result.ok) {
      toast.success(delivered ? 'Recorded as delivered' : 'Recorded as not sent');
      await reload();
    } else toast.error(ERRORS[result.reason] ?? `The update failed (${result.reason}).`);
  }

  return (
    <div className="space-y-6 p-4">
      <section aria-labelledby="confirm-new" className="space-y-3">
        <div>
          <h3 id="confirm-new" className="text-sm font-semibold">
            Confirm with the patient
          </h3>
          <p className="text-muted-foreground mt-1 text-[13px]">
            One text to the approved number, asking the patient to reply YES. It names the clinic
            only: no patient details travel by SMS.
          </p>
        </div>
        {segment?.phone ? (
          <p className="text-sm">
            To <span className="font-medium tabular-nums">{segment.phone}</span>
          </p>
        ) : null}
        <blockquote className="border-border bg-surface-muted rounded-lg border p-3 text-[13px] leading-relaxed">
          {view.message}
        </blockquote>
        <p className="text-muted-foreground text-xs">
          Template v{view.template_version} ·{' '}
          {view.provider ? `provider: ${view.provider}` : 'no SMS provider configured'}
        </p>
        {blocked ? (
          <p className="text-muted-foreground text-[13px]">{blocked}</p>
        ) : canConfirm ? (
          <Button variant="primary" onClick={() => void approve()} disabled={busy}>
            <Send aria-hidden /> Approve text
          </Button>
        ) : (
          <p className="text-muted-foreground text-xs">
            Your role cannot approve patient confirmations.
          </p>
        )}
      </section>

      <section aria-labelledby="confirm-history" className="space-y-2">
        <h3 id="confirm-history" className="text-sm font-semibold">
          Confirmations for this referral
        </h3>
        <History
          rows={rows}
          me={me}
          now={now}
          canConfirm={canConfirm}
          busy={busy}
          onResolve={(c, d) => void resolve(c, d)}
        />
      </section>
    </div>
  );
}
