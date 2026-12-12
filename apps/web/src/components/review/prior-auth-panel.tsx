'use client';

import {
  CircleAlert,
  CircleCheck,
  CircleDashed,
  Link2,
  LoaderCircle,
  Search,
  Unlink,
} from 'lucide-react';
import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  DETERMINATION_FIELDS,
  checklistSummary,
  confidenceText,
  outcomeBadge,
  reasonText,
  splitCandidates,
  type DeterminationView,
  type LinkCandidate,
  type PriorAuthView,
} from '@/lib/review/prior-auth';
import { humanize, relativeTime, shortId } from '@/lib/ui/format';
import { cn } from '@/lib/utils';

const ERRORS: Record<string, string> = {
  referral_not_found: 'That referral no longer exists.',
  self_link: 'A determination cannot be linked to its own fax.',
  not_found: 'This determination no longer exists.',
  network: 'The server could not be reached. Check the connection and try again.',
};

async function load(documentId: string): Promise<PriorAuthView | null> {
  try {
    const response = await fetch(`/api/v1/documents/${documentId}/prior-auth`, {
      cache: 'no-store',
    });
    return response.ok ? ((await response.json()) as PriorAuthView) : null;
  } catch {
    return null;
  }
}

async function send(
  method: 'PUT' | 'DELETE',
  path: string,
  json?: unknown,
): Promise<{ ok: boolean; reason: string }> {
  try {
    const init: RequestInit = { method };
    if (json !== undefined) {
      init.headers = { 'Content-Type': 'application/json' };
      init.body = JSON.stringify(json);
    }
    const response = await fetch(`/api/v1${path}`, init);
    const body = (await response.json().catch(() => ({}))) as { detail?: { reason?: string } };
    return { ok: response.ok, reason: body.detail?.reason ?? `http_${response.status}` };
  } catch {
    return { ok: false, reason: 'network' };
  }
}

/** Fetches the document's prior auth view; ``reload`` refreshes it after a change. */
function usePriorAuth(documentId: string) {
  const [view, setView] = useState<PriorAuthView | null>(null);
  const [failed, setFailed] = useState(false);
  const reload = useCallback(async () => {
    const next = await load(documentId);
    setFailed(next === null);
    if (next) setView(next);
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
  return { view, failed, reload };
}

function Loading({ label }: { label: string }) {
  return (
    <p className="text-muted-foreground flex items-center gap-2 p-6 text-sm">
      <LoaderCircle className="size-4 animate-spin" aria-hidden /> {label}
    </p>
  );
}

function Failed({ onRetry }: { onRetry: () => void }) {
  return (
    <p className="text-muted-foreground p-6 text-sm">
      Prior authorization details could not be loaded.{' '}
      <Button variant="link" onClick={onRetry}>
        Try again
      </Button>
    </p>
  );
}

/** Prior auth readiness for one referral segment (a tab of the side panel). */
export function PriorAuthChecklist({
  documentId,
  segmentNo,
  onCount,
}: {
  documentId: string;
  segmentNo: number;
  onCount?: (missingRequired: number) => void;
}) {
  const { view, failed, reload } = usePriorAuth(documentId);
  const segment = view?.referrals.find((r) => r.segment_no === segmentNo);
  const summary = segment ? checklistSummary(segment.checklist) : null;

  useEffect(() => {
    if (summary) onCount?.(summary.requiredMissing);
  }, [summary, onCount]);

  if (failed && !view) return <Failed onRetry={() => void reload()} />;
  if (!view) return <Loading label="Checking prior auth readiness" />;
  if (!segment || !summary) {
    return <p className="text-muted-foreground p-6 text-sm">No referral data for this segment.</p>;
  }

  return (
    <div className="space-y-6 p-4">
      <section aria-labelledby="pa-ready" className="space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 id="pa-ready" className="text-sm font-semibold">
              Prior authorization checklist
            </h3>
            <p className="text-muted-foreground mt-1 text-[13px]">
              {segment.ready
                ? 'Every required item is on file. Recommended items strengthen the request.'
                : `${summary.requiredMissing} required item${summary.requiredMissing === 1 ? ' is' : 's are'} missing before this request is ready.`}
            </p>
          </div>
          <Badge tone={segment.ready ? 'success' : 'warning'}>
            {segment.ready ? 'Ready' : 'Not ready'}
          </Badge>
        </div>
        <ul className="border-border divide-border divide-y rounded-lg border">
          {segment.checklist.map((entry) => {
            const met = entry.status === 'met';
            const Icon = met
              ? CircleCheck
              : entry.level === 'required'
                ? CircleAlert
                : CircleDashed;
            return (
              <li key={entry.item} className="flex items-start gap-3 px-3 py-2.5">
                <Icon
                  aria-hidden
                  className={cn(
                    'mt-0.5 size-4 shrink-0',
                    met
                      ? 'text-success'
                      : entry.level === 'required'
                        ? 'text-warning'
                        : 'text-muted-foreground',
                  )}
                />
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-1.5 text-sm font-medium">
                    {entry.label}
                    {entry.level === 'recommended' ? (
                      <span className="text-muted-foreground text-xs font-normal">recommended</span>
                    ) : null}
                  </p>
                  <p className="text-muted-foreground text-xs">{entry.hint}</p>
                </div>
                <span className="sr-only">{met ? 'on file' : 'missing'}</span>
              </li>
            );
          })}
        </ul>
        <p className="text-muted-foreground text-xs">Rules version {segment.rules_version}</p>
      </section>

      <section aria-labelledby="pa-determinations" className="space-y-2">
        <h3 id="pa-determinations" className="text-sm font-semibold">
          Payer determinations
        </h3>
        {segment.determinations.length ? (
          <ul className="border-border divide-border divide-y rounded-lg border">
            {segment.determinations.map((d) => {
              const badge = outcomeBadge(d.outcome);
              return (
                <li
                  key={`${d.document_id}:${d.segment_no}`}
                  className="flex items-center gap-3 p-3"
                >
                  <Badge tone={badge.tone}>{badge.label}</Badge>
                  <span className="min-w-0 flex-1 truncate text-sm tabular-nums">
                    {d.reference_number ?? 'No reference number read'}
                  </span>
                  <Link
                    href={`/documents/${d.document_id}`}
                    className="text-primary text-xs font-medium hover:underline"
                  >
                    Open fax
                  </Link>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-muted-foreground text-[13px]">
            No determination is linked yet. When the payer faxes a decision, it is linked from that
            fax.
          </p>
        )}
      </section>
    </div>
  );
}

function CandidateRow({
  candidate,
  busy,
  canLink,
  now,
  onLink,
}: {
  candidate: LinkCandidate;
  busy: boolean;
  canLink: boolean;
  now: number;
  onLink: (c: LinkCandidate) => void;
}) {
  return (
    <li className="flex items-center gap-3 p-3">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-1.5 text-sm font-medium">
          {candidate.patient_name ?? 'Name not read'}
          {candidate.strong ? <Badge tone="success">Strong match</Badge> : null}
        </p>
        <p className="text-muted-foreground text-xs">
          {candidate.member_id ? `Member ${candidate.member_id} · ` : ''}
          Referral {candidate.segment_no} · received {relativeTime(candidate.received_at, now)} ·{' '}
          {humanize(candidate.state)}
        </p>
        {candidate.reasons.length ? (
          <p className="text-muted-foreground text-xs">
            Matches on {reasonText(candidate.reasons)}
          </p>
        ) : null}
      </div>
      {canLink ? (
        <Button size="sm" onClick={() => onLink(candidate)} disabled={busy}>
          <Link2 aria-hidden /> Link
        </Button>
      ) : null}
    </li>
  );
}

function DeterminationCard({
  documentId,
  determination,
  canLink,
  me,
  onPage,
  onChanged,
}: {
  documentId: string;
  determination: DeterminationView;
  canLink: boolean;
  me: string;
  onPage: (page: number) => void;
  onChanged: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [now] = useState(() => Date.now());
  const outcome = outcomeBadge(determination.fields.outcome?.value);
  const { suggested, others } = splitCandidates(determination.candidates);
  const path = `/documents/${documentId}/prior-auth/${determination.segment_no}/link`;

  async function link(c: LinkCandidate) {
    setBusy(true);
    const result = await send('PUT', path, {
      referral_document_id: c.document_id,
      referral_segment_no: c.segment_no,
    });
    setBusy(false);
    if (result.ok) {
      toast.success('Determination linked', {
        description: 'The referral checklist now reflects the payer decision.',
      });
      await onChanged();
    } else toast.error(ERRORS[result.reason] ?? `Linking failed (${result.reason}).`);
  }

  async function unlink() {
    setBusy(true);
    const result = await send('DELETE', path);
    setBusy(false);
    if (result.ok) {
      toast.success('Link removed');
      await onChanged();
    } else toast.error(ERRORS[result.reason] ?? `Unlinking failed (${result.reason}).`);
  }

  return (
    <article
      aria-labelledby={`pa-det-${determination.segment_no}`}
      className="border-border space-y-4 rounded-lg border p-4"
    >
      <header className="flex items-start justify-between gap-3">
        <div>
          <h3 id={`pa-det-${determination.segment_no}`} className="text-sm font-semibold">
            Payer determination
          </h3>
          <p className="text-muted-foreground text-xs">
            Segment {determination.segment_no} · read from the fax text, parser v
            {determination.parser_version}
          </p>
        </div>
        <Badge tone={outcome.tone}>{outcome.label}</Badge>
      </header>

      <dl className="divide-border divide-y text-sm">
        {DETERMINATION_FIELDS.map(({ key, label }) => {
          const field = determination.fields[key];
          const value = key === 'outcome' ? outcomeBadge(field?.value).label : field?.value;
          const evidence = field?.evidence;
          return (
            <div key={key} className="grid grid-cols-[8.5rem_1fr_auto] items-center gap-3 py-1.5">
              <dt className="text-muted-foreground text-xs">{label}</dt>
              <dd className={cn('min-w-0 truncate', field?.value ? '' : 'text-muted-foreground')}>
                {field?.value ? value : 'Not read'}
              </dd>
              <dd className="flex items-center gap-2">
                <span className="text-muted-foreground text-xs tabular-nums">
                  {confidenceText(field)}
                </span>
                {evidence ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`Show ${label} on page ${evidence.page}`}
                    onClick={() => onPage(evidence.page)}
                  >
                    <Search aria-hidden /> p.{evidence.page}
                  </Button>
                ) : null}
              </dd>
            </div>
          );
        })}
      </dl>

      <section aria-label="Link to a referral" className="space-y-2">
        <h4 className="text-sm font-semibold">Referral</h4>
        {determination.link ? (
          <div className="bg-surface-muted flex flex-wrap items-center gap-3 rounded-md p-3 text-sm">
            <Link2 className="text-success size-4" aria-hidden />
            <span className="min-w-0 flex-1">
              Linked to{' '}
              <Link
                className="text-primary font-medium hover:underline"
                href={`/documents/${determination.link.document_id}`}
              >
                referral {determination.link.segment_no} of fax{' '}
                {shortId(determination.link.document_id)}
              </Link>{' '}
              by {determination.link.linked_by.endsWith(me) ? 'you' : 'a colleague'}{' '}
              {relativeTime(determination.link.linked_at, now)}
            </span>
            {canLink ? (
              <Button size="sm" variant="ghost" onClick={() => void unlink()} disabled={busy}>
                <Unlink aria-hidden /> Unlink
              </Button>
            ) : null}
          </div>
        ) : (
          <>
            <p className="text-muted-foreground text-[13px]">
              {suggested.length
                ? 'Suggested from the member ID, name and requesting provider. Confirm before linking.'
                : 'No referral matches what was read. Pick the referral this decision belongs to.'}
            </p>
            {suggested.length ? (
              <ul className="border-border divide-border divide-y rounded-lg border">
                {suggested.map((c) => (
                  <CandidateRow
                    key={`${c.document_id}:${c.segment_no}`}
                    candidate={c}
                    busy={busy}
                    canLink={canLink}
                    now={now}
                    onLink={(x) => void link(x)}
                  />
                ))}
              </ul>
            ) : null}
            {others.length ? (
              showAll || !suggested.length ? (
                <ul className="border-border divide-border divide-y rounded-lg border">
                  {others.map((c) => (
                    <CandidateRow
                      key={`${c.document_id}:${c.segment_no}`}
                      candidate={c}
                      busy={busy}
                      canLink={canLink}
                      now={now}
                      onLink={(x) => void link(x)}
                    />
                  ))}
                </ul>
              ) : (
                <Button variant="link" size="sm" onClick={() => setShowAll(true)}>
                  Show {others.length} other recent referral{others.length === 1 ? '' : 's'}
                </Button>
              )
            ) : null}
            {!canLink ? (
              <p className="text-muted-foreground text-xs">Your role cannot link documents.</p>
            ) : null}
          </>
        )}
      </section>
    </article>
  );
}

/** Payer determinations read from this fax, with linking to their referral. */
export function DeterminationPanel({
  documentId,
  canLink,
  me,
  onPage,
}: {
  documentId: string;
  canLink: boolean;
  me: string;
  onPage: (page: number) => void;
}) {
  const { view, failed, reload } = usePriorAuth(documentId);
  if (failed && !view) return <Failed onRetry={() => void reload()} />;
  if (!view) return <Loading label="Reading payer determinations" />;
  if (!view.determinations.length) {
    return (
      <p className="text-muted-foreground p-6 text-sm">
        No referral or payer determination was found in this fax. Reject it with a reason, or file
        it outside the referral queue.
      </p>
    );
  }
  return (
    <div className="space-y-4 p-4">
      {view.determinations.map((d) => (
        <DeterminationCard
          key={d.segment_no}
          documentId={documentId}
          determination={d}
          canLink={canLink}
          me={me}
          onPage={onPage}
          onChanged={reload}
        />
      ))}
    </div>
  );
}
