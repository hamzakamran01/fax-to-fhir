'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  type FieldValue,
  problemText,
  REJECT_REASONS,
  type ReviewDetail,
  REVIEWABLE_STATES,
} from '@/lib/review/types';
import {
  boxesOnPage,
  type ChoiceValue,
  defaultChoice,
  fieldKey,
  pageForField,
  reviewOrder,
  stepField,
  writeLabel,
} from '@/lib/review/workspace';
import { FieldRow, groupBySection } from './field-list';
import { PageViewer } from './page-viewer';

const ACTION_ERRORS: Record<string, string> = {
  stale: 'Someone changed this document. Reload to see the latest version.',
  assigned_to_other: 'Another reviewer has this document.',
  already_approved: 'This document was already approved.',
  not_in_queue: 'This document is no longer in review.',
  idempotency_key_reused: 'That approval was already used. Reload and try again.',
  not_failed: 'Only a failed write can be retried.',
};

async function send(
  path: string,
  options: { json?: unknown; headers?: Record<string, string> } = {},
): Promise<{ ok: boolean; body: Record<string, unknown> }> {
  const headers: Record<string, string> = { ...options.headers };
  const init: RequestInit = { method: 'POST', headers };
  if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(options.json);
  }
  const response = await fetch(`/api/v1${path}`, init);
  const body = (await response.json().catch(() => ({}))) as Record<string, unknown>;
  return { ok: response.ok, body };
}

function reasonOf(body: Record<string, unknown>): { reason: string; problems: string[] } {
  const detail = (body.detail ?? {}) as { reason?: string; problems?: string[] };
  return { reason: detail.reason ?? 'unknown', problems: detail.problems ?? [] };
}

export function ReviewWorkspace({
  initial,
  me,
  permissions,
  staff,
}: {
  initial: ReviewDetail;
  me: string;
  permissions: string[];
  staff: string[];
}) {
  const [detail, setDetail] = useState(initial);
  const [segmentNo, setSegmentNo] = useState(initial.segments[0]?.segment_no ?? 1);
  const [page, setPage] = useState(initial.pages[0]?.page_no ?? 1);
  const [activePath, setActivePath] = useState<string | null>(null);
  const [choices, setChoices] = useState<Record<number, ChoiceValue>>(() =>
    Object.fromEntries(initial.segments.map((s) => [s.segment_no, defaultChoice(s.match)])),
  );
  const [rejectReason, setRejectReason] = useState('');
  const [assignee, setAssignee] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'error' | 'ok'; lines: string[] } | null>(null);
  // One key per approval attempt: a retried click after a lost reply reuses it.
  const approvalKey = useRef<string | null>(null);

  const reviewable = REVIEWABLE_STATES.includes(detail.state);
  const mine = detail.assigned_to === null || detail.assigned_to === me;
  const canEdit = reviewable && mine && permissions.includes('document:review');
  const segment = detail.segments.find((s) => s.segment_no === segmentNo);
  const order = useMemo(() => reviewOrder(segment?.fields ?? []), [segment]);
  const boxes = useMemo(() => boxesOnPage(detail, segmentNo, page), [detail, segmentNo, page]);
  const activeBoxKey = activePath ? (boxes.find((b) => b.path === activePath)?.key ?? null) : null;

  const reload = useCallback(async () => {
    const response = await fetch(`/api/v1/documents/${detail.document_id}`, { cache: 'no-store' });
    if (response.ok) setDetail((await response.json()) as ReviewDetail);
  }, [detail.document_id]);

  const select = useCallback(
    (path: string) => {
      setActivePath(path);
      const field = segment?.fields.find((f) => f.path === path);
      setPage((current) => pageForField(field, current));
    },
    [segment],
  );

  // Poll while the write is in flight, so the reviewer sees it land.
  const writeState = detail.write?.state;
  useEffect(() => {
    if (writeState !== 'pending' && writeState !== 'sending') return;
    const timer = window.setInterval(() => void reload(), 2000);
    return () => window.clearInterval(timer);
  }, [writeState, reload]);

  // j / k walk the fields (flagged first); typing in a form is left alone.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (target?.closest('input, select, textarea, [contenteditable="true"]')) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === 'j' || event.key === 'k') {
        event.preventDefault();
        const next = stepField(order, activePath, event.key === 'j' ? 1 : -1);
        if (next) {
          select(next);
          document.getElementById(`field-${segmentNo}-${next}`)?.querySelector('button')?.focus();
        }
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [order, activePath, select, segmentNo]);

  function onSaved(path: string, value: FieldValue) {
    setDetail((d) => ({
      ...d,
      segments: d.segments.map((s) =>
        s.segment_no !== segmentNo
          ? s
          : {
              ...s,
              fields: s.fields.map((f) => (f.path === path ? { ...f, value, edited: true } : f)),
            },
      ),
    }));
    void reload();
  }

  async function run(
    action: () => Promise<{ ok: boolean; body: Record<string, unknown> }>,
    done: string,
  ) {
    setBusy(true);
    setMessage(null);
    try {
      const { ok, body } = await action();
      if (ok) {
        setMessage({ tone: 'ok', lines: [done] });
        await reload();
        return true;
      }
      const { reason, problems } = reasonOf(body);
      setMessage({
        tone: 'error',
        lines: problems.length
          ? problems.map(problemText)
          : [ACTION_ERRORS[reason] ?? `The action failed (${reason}).`],
      });
      return false;
    } catch {
      setMessage({ tone: 'error', lines: ['The server could not be reached. Try again.'] });
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function approve() {
    const unset = detail.segments.filter((s) => choices[s.segment_no]?.kind === 'unset');
    if (unset.length) {
      setMessage({
        tone: 'error',
        lines: unset.map((s) => problemText(`segment:${s.segment_no}:patient_choice_required`)),
      });
      return;
    }
    approvalKey.current ??= crypto.randomUUID();
    const patients = detail.segments.map((s) => {
      const c = choices[s.segment_no];
      return { segment_no: s.segment_no, existing_id: c?.kind === 'existing' ? c.id : null };
    });
    const ok = await run(
      () =>
        send(`/documents/${detail.document_id}/approve`, {
          json: { state_version: detail.state_version, patients },
          headers: { 'Idempotency-Key': approvalKey.current! },
        }),
      'Approved. The record is queued for the FHIR server.',
    );
    if (!ok) approvalKey.current = null;
  }

  return (
    <div className="mt-4 grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(20rem,2fr)]">
      <PageViewer
        detail={detail}
        page={page}
        onPage={setPage}
        boxes={boxes}
        activeKey={activeBoxKey}
        onSelect={select}
      />
      <div className="flex min-w-0 flex-col gap-4">
        <section aria-label="Status" className="border-border rounded-lg border p-3 text-sm">
          <p>
            <strong>{detail.state.replaceAll('_', ' ').toLowerCase()}</strong>, priority{' '}
            {detail.priority}
            {detail.assigned_to
              ? `, assigned to ${detail.assigned_to === me ? 'you' : detail.assigned_to}`
              : ', unassigned'}
          </p>
          {detail.reasons.length ? (
            <p className="text-muted-foreground mt-1">
              Flags: {detail.reasons.map((r) => r.replaceAll('_', ' ')).join(', ')}
            </p>
          ) : null}
          <p className="mt-1" aria-live="polite">
            {writeLabel(detail.write?.state)}
            {detail.write?.state === 'written' && detail.write.resource_ids
              ? ` (${Object.keys(detail.write.resource_ids).length} resources, ${detail.write.created_count ?? 0} new)`
              : ''}
            {detail.write?.state === 'failed' && detail.write.last_error
              ? ` after ${detail.write.attempts} attempts (${detail.write.last_error})`
              : ''}
          </p>
          {detail.reject_reason ? (
            <p className="mt-1">Rejected: {detail.reject_reason.replaceAll('_', ' ')}</p>
          ) : null}
          {!mine && reviewable ? (
            <p className="mt-1 text-amber-900">
              Another reviewer has this document. It is read only for you.
            </p>
          ) : null}
        </section>

        {detail.segments.length > 1 ? (
          <div role="tablist" aria-label="Referrals in this fax" className="flex gap-1">
            {detail.segments.map((s) => (
              <button
                key={s.segment_no}
                type="button"
                role="tab"
                aria-selected={s.segment_no === segmentNo}
                onClick={() => {
                  setSegmentNo(s.segment_no);
                  setActivePath(null);
                }}
                className="border-border rounded border px-2 py-0.5 text-xs aria-selected:bg-primary aria-selected:text-primary-foreground"
              >
                Referral {s.segment_no}
              </button>
            ))}
          </div>
        ) : null}

        {segment ? (
          <section
            aria-label={`Referral ${segment.segment_no} fields`}
            className="flex flex-col gap-3"
          >
            <p className="text-muted-foreground text-xs">
              Select a field to see where it was read. Press j and k to move between fields, flagged
              ones first.
            </p>
            {groupBySection(segment.fields).map(([label, fields]) => (
              <div key={label}>
                <h2 className="mb-1 text-sm font-semibold">{label}</h2>
                <ul className="flex flex-col gap-2">
                  {fields.map((f) => (
                    <div
                      key={fieldKey(segment.segment_no, f.path)}
                      id={`field-${segment.segment_no}-${f.path}`}
                    >
                      <FieldRow
                        field={f}
                        segmentNo={segment.segment_no}
                        documentId={detail.document_id}
                        active={activePath === f.path}
                        editable={canEdit}
                        onSelect={() => select(f.path)}
                        onSaved={(v) => onSaved(f.path, v)}
                      />
                    </div>
                  ))}
                </ul>
              </div>
            ))}
            {segment.missing.length ? (
              <p className="text-sm text-amber-900">
                Missing: {segment.missing.map((m) => m.field_path).join(', ')}
              </p>
            ) : null}
          </section>
        ) : (
          <p className="text-sm">No referral was extracted from this fax.</p>
        )}

        {reviewable && permissions.includes('document:approve') ? (
          <section aria-label="Patient" className="border-border rounded-lg border p-3 text-sm">
            <h2 className="font-semibold">Patient</h2>
            {detail.segments.map((s) => {
              const choice = choices[s.segment_no] ?? { kind: 'unset' };
              const value = choice.kind === 'existing' ? `existing:${choice.id}` : choice.kind;
              const id = `patient-choice-${s.segment_no}`;
              return (
                <div key={s.segment_no} className="mt-2 flex flex-col gap-1">
                  <label htmlFor={id}>
                    Referral {s.segment_no}
                    {s.match ? ` (matcher: ${s.match.decision.replaceAll('_', ' ')})` : ''}
                  </label>
                  <select
                    id={id}
                    value={value}
                    disabled={!canEdit}
                    onChange={(e) => {
                      const v = e.target.value;
                      setChoices((c) => ({
                        ...c,
                        [s.segment_no]: v.startsWith('existing:')
                          ? { kind: 'existing', id: v.slice('existing:'.length) }
                          : v === 'new'
                            ? { kind: 'new' }
                            : { kind: 'unset' },
                      }));
                    }}
                    className="border-border rounded border px-2 py-1"
                  >
                    <option value="unset">Choose</option>
                    <option value="new">New patient</option>
                    {(s.match?.candidates ?? []).map((c) => (
                      <option key={c.fhir_id} value={`existing:${c.fhir_id}`}>
                        Patient/{c.fhir_id} (score {Math.round(c.score * 100)})
                      </option>
                    ))}
                  </select>
                </div>
              );
            })}
          </section>
        ) : null}

        <section
          aria-label="Actions"
          className="border-border flex flex-col gap-3 rounded-lg border p-3 text-sm"
        >
          {message ? (
            <div
              role={message.tone === 'error' ? 'alert' : 'status'}
              className={message.tone === 'error' ? 'text-red-800' : 'text-emerald-800'}
            >
              {message.lines.map((l) => (
                <p key={l}>{l}</p>
              ))}
            </div>
          ) : null}
          {reviewable && permissions.includes('document:approve') ? (
            <button
              type="button"
              disabled={busy || !canEdit}
              onClick={() => void approve()}
              className="bg-primary text-primary-foreground rounded-lg px-3 py-1.5 font-medium disabled:opacity-50"
            >
              Approve and write to the FHIR server
            </button>
          ) : null}
          {reviewable && permissions.includes('document:reject') ? (
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (!rejectReason) {
                  setMessage({ tone: 'error', lines: ['Choose a reason to reject.'] });
                  return;
                }
                void run(
                  () =>
                    send(`/documents/${detail.document_id}/reject`, {
                      json: { state_version: detail.state_version, reason: rejectReason },
                    }),
                  'Rejected.',
                );
              }}
            >
              <label className="flex flex-col gap-1">
                <span>Reject reason</span>
                <select
                  value={rejectReason}
                  disabled={!canEdit}
                  onChange={(e) => setRejectReason(e.target.value)}
                  className="border-border rounded border px-2 py-1"
                >
                  <option value="">Choose</option>
                  {REJECT_REASONS.map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="submit"
                disabled={busy || !canEdit}
                className="border-border rounded-lg border px-3 py-1 disabled:opacity-50"
              >
                Reject
              </button>
            </form>
          ) : null}
          {reviewable && permissions.includes('document:reassign') ? (
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                void run(
                  () =>
                    send(`/documents/${detail.document_id}/assign`, {
                      json: { assignee: assignee === '' ? null : assignee },
                    }),
                  assignee ? `Assigned to ${assignee}.` : 'Released to the queue.',
                );
              }}
            >
              <label className="flex flex-col gap-1">
                <span>Assign to</span>
                <select
                  value={assignee}
                  onChange={(e) => setAssignee(e.target.value)}
                  className="border-border rounded border px-2 py-1"
                >
                  <option value="">Nobody (release)</option>
                  {staff.map((s) => (
                    <option key={s} value={s}>
                      {s === me ? `${s} (you)` : s}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="submit"
                disabled={busy}
                className="border-border rounded-lg border px-3 py-1 disabled:opacity-50"
              >
                Reassign
              </button>
            </form>
          ) : null}
          {detail.write?.state === 'failed' && permissions.includes('writes:pause') ? (
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void run(
                  () => send(`/documents/${detail.document_id}/retry-write`),
                  'Write queued again.',
                )
              }
              className="border-border rounded-lg border px-3 py-1 disabled:opacity-50"
            >
              Retry the FHIR write
            </button>
          ) : null}
        </section>
      </div>
    </div>
  );
}
