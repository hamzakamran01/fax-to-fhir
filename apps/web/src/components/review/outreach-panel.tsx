'use client';

import { CircleCheck, FileText, LoaderCircle, Printer, Send } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/input';
import {
  itemLabel,
  outreachStatus,
  toggleItem,
  type OutreachRequestStatus,
  type OutreachView,
} from '@/lib/review/outreach';
import { relativeTime, shortId } from '@/lib/ui/format';

const ERRORS: Record<string, string> = {
  assigned_to_other: 'Another reviewer has this document.',
  not_in_queue: 'This document is no longer in review.',
  idempotency_key_reused: 'That request id was already used. Reload and try again.',
  invalid_request: 'Choose at least one item and keep the letter under 4000 characters.',
  network: 'The server could not be reached. Check the connection and try again.',
};

async function getJson<T>(path: string): Promise<T | null> {
  try {
    const response = await fetch(`/api/v1${path}`, { cache: 'no-store' });
    return response.ok ? ((await response.json()) as T) : null;
  } catch {
    return null;
  }
}

async function post(
  path: string,
  json?: unknown,
  headers: Record<string, string> = {},
): Promise<{ ok: boolean; reason: string }> {
  const init: RequestInit = { method: 'POST', headers: { ...headers } };
  if (json !== undefined) {
    init.headers = { ...headers, 'Content-Type': 'application/json' };
    init.body = JSON.stringify(json);
  }
  try {
    const response = await fetch(`/api/v1${path}`, init);
    const body = (await response.json().catch(() => ({}))) as { detail?: { reason?: string } };
    return { ok: response.ok, reason: body.detail?.reason ?? `http_${response.status}` };
  } catch {
    return { ok: false, reason: 'network' };
  }
}

/** Print one letter from a blank window: no app chrome, nothing cached. */
function printLetter(reference: string, letter: string) {
  const win = window.open('', '_blank', 'noopener=no,width=720,height=900');
  if (!win) {
    toast.error('Allow pop-ups for this site to print the letter.');
    return;
  }
  const doc = win.document;
  doc.title = reference;
  const pre = doc.createElement('pre');
  pre.textContent = letter;
  pre.style.cssText =
    'font: 13px/1.5 ui-monospace, monospace; white-space: pre-wrap; margin: 2rem;';
  doc.body.appendChild(pre);
  win.focus();
  win.print();
}

/** Missing-information requests for one referral (the fourth tab of the side panel). */
export function OutreachPanel({
  documentId,
  segmentNo,
  me,
  canRequest,
  onCount,
}: {
  documentId: string;
  segmentNo: number;
  me: string;
  canRequest: boolean;
  onCount?: (count: number) => void;
}) {
  const [view, setView] = useState<OutreachView | null>(null);
  const [failed, setFailed] = useState(false);
  const [chosen, setChosen] = useState<string[]>([]);
  const [letter, setLetter] = useState('');
  const [edited, setEdited] = useState(false);
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(0);
  const draftFor = useRef<string>('');

  const apply = useCallback(
    (next: OutreachView | null) => {
      if (!next) {
        setFailed(true);
        return;
      }
      setFailed(false);
      setNow(Date.now());
      setView(next);
      const segment = next.segments.find((s) => s.segment_no === segmentNo);
      const detected = segment?.items.map((i) => i.item) ?? [];
      setChosen(detected);
      setLetter(segment?.letter ?? '');
      draftFor.current = detected.join(',');
      setEdited(false);
      onCount?.(detected.length);
    },
    [segmentNo, onCount],
  );

  const path = `/documents/${documentId}/outreach`;
  const load = useCallback(async () => apply(await getJson<OutreachView>(path)), [apply, path]);

  useEffect(() => {
    let current = true;
    void getJson<OutreachView>(path).then((next) => {
      if (current) apply(next);
    });
    return () => {
      current = false;
    };
  }, [apply, path]);

  /** Re-draft from the server template for ``items`` (the template is the single source). */
  async function redraft(items: string[]) {
    if (!view) return;
    const key = items.join(',');
    draftFor.current = key;
    if (!items.length) {
      setLetter('');
      return;
    }
    const params = new URLSearchParams({
      segment_no: String(segmentNo),
      items: key,
      request_id: view.request_id,
    });
    const body = await getJson<{ letter: string }>(
      `/documents/${documentId}/outreach/letter?${params}`,
    );
    if (body && draftFor.current === key) setLetter(body.letter);
  }

  function choose(item: string) {
    if (!view) return;
    const next = toggleItem(
      view.all_items.map((i) => i.item),
      chosen,
      item,
    );
    setChosen(next);
    if (!edited) void redraft(next);
  }

  if (failed) {
    return (
      <p className="text-muted-foreground p-6 text-sm">
        Missing-information requests could not be loaded.{' '}
        <Button variant="link" onClick={() => void load()}>
          Try again
        </Button>
      </p>
    );
  }
  if (!view) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 p-6 text-sm">
        <LoaderCircle className="size-4 animate-spin" aria-hidden /> Checking the referral
      </p>
    );
  }

  const segment = view.segments.find((s) => s.segment_no === segmentNo);
  const detected = new Set(segment?.items.map((i) => i.item) ?? []);
  const requests = view.requests.filter((r) => r.segment_no === segmentNo);

  async function approve() {
    if (!view || !chosen.length || !letter.trim()) return;
    setBusy(true);
    const result = await post(
      `/documents/${documentId}/outreach`,
      { segment_no: segmentNo, items: chosen, letter },
      { 'Idempotency-Key': view.request_id },
    );
    setBusy(false);
    if (result.ok) {
      toast.success(`Request ${view.reference} recorded`, {
        description: 'Print the letter and fax it to the referring office.',
      });
      await load();
    } else toast.error(ERRORS[result.reason] ?? `The request failed (${result.reason}).`);
  }

  async function markSent(r: OutreachRequestStatus) {
    setBusy(true);
    const result = await post(`/outreach/${r.request_id}/sent`);
    setBusy(false);
    if (result.ok) {
      toast.success(`${r.reference} marked as faxed`);
      await load();
    } else toast.error(ERRORS[result.reason] ?? `The update failed (${result.reason}).`);
  }

  return (
    <div className="space-y-6 p-4">
      <section aria-labelledby="outreach-new">
        <h3 id="outreach-new" className="text-sm font-semibold">
          Request missing information
        </h3>
        <p className="text-muted-foreground mt-1 text-[13px]">
          {detected.size
            ? `The intake rules found ${detected.size} missing item${detected.size === 1 ? '' : 's'}. Nothing is sent until you approve, print and fax the letter.`
            : 'The intake rules found nothing missing. You can still ask for an item.'}
        </p>
        <fieldset className="mt-3 space-y-1.5" disabled={!canRequest || busy}>
          <legend className="sr-only">Items to request</legend>
          {view.all_items.map((info) => (
            <label
              key={info.item}
              className="hover:bg-surface-muted flex cursor-pointer items-start gap-2.5 rounded-md px-2 py-1.5 text-sm"
            >
              <input
                type="checkbox"
                className="accent-primary mt-0.5 size-4"
                checked={chosen.includes(info.item)}
                onChange={() => choose(info.item)}
              />
              <span>
                <span className="flex flex-wrap items-center gap-1.5">
                  {info.request}
                  {detected.has(info.item) ? <Badge tone="warning">Missing</Badge> : null}
                </span>
                <span className="text-muted-foreground block text-xs">{info.rule}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <div className="mt-4 space-y-1.5">
          <div className="flex items-center justify-between">
            <Label htmlFor="outreach-letter">Letter to the referring office</Label>
            {edited ? (
              <Button
                variant="link"
                size="sm"
                onClick={() => {
                  setEdited(false);
                  void redraft(chosen);
                }}
              >
                Redraft from template
              </Button>
            ) : null}
          </div>
          <textarea
            id="outreach-letter"
            value={letter}
            onChange={(e) => {
              setLetter(e.target.value);
              setEdited(true);
            }}
            disabled={!canRequest || busy}
            rows={14}
            maxLength={4000}
            placeholder="Choose at least one item to draft the letter."
            className="border-border-strong bg-surface focus-visible:border-ring focus-visible:outline-ring/40 w-full rounded-md border p-2.5 font-mono text-xs leading-relaxed shadow-sm focus-visible:outline-2 disabled:opacity-60"
          />
          <p className="text-muted-foreground text-xs">Reference {view.reference}</p>
        </div>
        {canRequest ? (
          <Button
            className="mt-3"
            variant="primary"
            onClick={() => void approve()}
            disabled={busy || !chosen.length || !letter.trim()}
          >
            <CircleCheck aria-hidden /> Approve request
          </Button>
        ) : (
          <p className="text-muted-foreground mt-3 text-xs">
            Your role cannot approve missing-information requests.
          </p>
        )}
      </section>

      <section aria-labelledby="outreach-made">
        <h3 id="outreach-made" className="text-sm font-semibold">
          Requests for this referral
        </h3>
        {requests.length ? (
          <ul className="border-border divide-border mt-2 divide-y rounded-lg border">
            {requests.map((r) => {
              const status = outreachStatus(r);
              return (
                <li key={r.request_id} className="space-y-2 p-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-2 font-medium">
                      <FileText className="text-muted-foreground size-4" aria-hidden />
                      {r.reference}
                    </span>
                    <Badge tone={status.tone}>{status.label}</Badge>
                  </div>
                  <ul className="text-muted-foreground list-disc pl-5 text-xs">
                    {r.items.map((i) => (
                      <li key={i}>{itemLabel(view.all_items, i)}</li>
                    ))}
                  </ul>
                  <p className="text-muted-foreground text-xs">
                    Approved {relativeTime(r.requested_at, now)} by{' '}
                    {r.requested_by === me ? 'you' : shortId(r.requested_by)}
                    {r.sent_at
                      ? `, faxed ${relativeTime(r.sent_at, now)} by ${r.sent_by === me ? 'you' : shortId(r.sent_by ?? '')}`
                      : ''}
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {r.letter ? (
                      <Button size="sm" onClick={() => printLetter(r.reference, r.letter ?? '')}>
                        <Printer aria-hidden /> Print letter
                      </Button>
                    ) : null}
                    {canRequest && !r.sent_at ? (
                      <Button size="sm" onClick={() => void markSent(r)} disabled={busy}>
                        <Send aria-hidden /> Mark as faxed
                      </Button>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-muted-foreground mt-1 text-[13px]">No requests yet.</p>
        )}
      </section>
    </div>
  );
}
