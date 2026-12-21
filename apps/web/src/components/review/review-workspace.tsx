'use client';

import {
  ChevronLeft,
  ClipboardCopy,
  FileCheck2,
  FileText,
  Keyboard,
  Lock,
  MoreHorizontal,
  RotateCcw,
  UserRoundCog,
  UsersRound,
  XCircle,
} from 'lucide-react';
import Link from 'next/link';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { ShortcutsDialog } from '@/components/queue-table';
import { PriorityBadge, SlaBadge, StateBadge } from '@/components/status';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Kbd } from '@/components/ui/kbd';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Tooltip } from '@/components/ui/tooltip';
import { dueLabel, type Priority, type SlaStatus } from '@/lib/queue/types';
import { summarizeReasons } from '@/lib/review/reasons';
import { approvalSummary } from '@/lib/review/summary';
import {
  displayValue,
  FIELD_LABELS,
  type FieldValue,
  problemText,
  type ReviewDetail,
  REVIEWABLE_STATES,
} from '@/lib/review/types';
import {
  boxesOnPage,
  type ChoiceValue,
  defaultChoice,
  pageForField,
  reviewOrder,
  stepField,
} from '@/lib/review/workspace';
import { humanize, relativeTime, shortDateTime, shortId } from '@/lib/ui/format';
import { cn } from '@/lib/utils';
import { ApproveDialog, ReassignDialog, RejectDialog } from './action-dialogs';
import { DocumentPanel } from './document-panel';
import { DocumentViewer, zoomStep } from './document-viewer';
import { FieldPanel } from './field-panel';
import { ConfirmationPanel } from './confirmation-panel';
import { OutreachPanel } from './outreach-panel';
import { DeterminationPanel, PriorAuthChecklist } from './prior-auth-panel';
import { CONFIRMABLE_STATES } from '@/lib/review/confirmation';
import { PatientPanel } from './patient-panel';
import { WriteTracker } from './write-tracker';

const SHORTCUTS: ReadonlyArray<[string[], string]> = [
  [['j'], 'Next field (flagged first)'],
  [['k'], 'Previous field'],
  [['e'], 'Edit the selected field'],
  [['[', ']'], 'Previous or next page'],
  [['+', '-', '0'], 'Zoom in, out, fit'],
  [['a'], 'Approve (opens a confirmation)'],
  [['x'], 'Reject'],
  [['?'], 'Show keyboard shortcuts'],
];

const ACTION_ERRORS: Record<string, string> = {
  stale:
    'Someone changed this document while you were reviewing. Reload to see the latest version.',
  assigned_to_other: 'Another reviewer has this document.',
  already_approved: 'This document was already approved.',
  not_in_queue: 'This document is no longer in review.',
  idempotency_key_reused: 'That approval was already used. Reload and try again.',
  not_failed: 'Only a failed write can be retried.',
  assignee_cannot_review: 'That person cannot review documents.',
};

interface Result {
  ok: boolean;
  reason: string;
  problems: string[];
}

async function send(
  path: string,
  options: { json?: unknown; headers?: Record<string, string> } = {},
): Promise<Result> {
  const headers: Record<string, string> = { ...options.headers };
  const init: RequestInit = { method: 'POST', headers };
  if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(options.json);
  }
  try {
    const response = await fetch(`/api/v1${path}`, init);
    const body = (await response.json().catch(() => ({}))) as {
      detail?: { reason?: string; problems?: string[] };
    };
    return {
      ok: response.ok,
      reason: body.detail?.reason ?? (response.ok ? '' : `http_${response.status}`),
      problems: body.detail?.problems ?? [],
    };
  } catch {
    return { ok: false, reason: 'network', problems: [] };
  }
}

function messages(result: Result): string[] {
  if (result.problems.length) return result.problems.map(problemText);
  if (result.reason === 'network') {
    return ['The server could not be reached. Check the connection and try again.'];
  }
  return [ACTION_ERRORS[result.reason] ?? `The action failed (${humanize(result.reason)}).`];
}

function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName))
  );
}

function slaOf(due: string | null, now: number): SlaStatus | null {
  if (!due) return null;
  const left = Date.parse(due) - now;
  if (left <= 0) return 'overdue';
  return left <= 3_600_000 ? 'due_soon' : 'on_track';
}

export function ReviewWorkspace({
  initial,
  me,
  permissions,
  staff,
  now,
}: {
  initial: ReviewDetail;
  me: string;
  permissions: string[];
  staff: string[];
  now: number;
}) {
  const [detail, setDetail] = useState(initial);
  const [segmentNo, setSegmentNo] = useState(initial.segments[0]?.segment_no ?? 1);
  const [page, setPage] = useState(initial.pages[0]?.page_no ?? 1);
  const [zoom, setZoom] = useState(1);
  const [activePath, setActivePath] = useState<string | null>(null);
  const [editingPath, setEditingPath] = useState<string | null>(null);
  const [tab, setTab] = useState('fields');
  const [choices, setChoices] = useState<Record<number, ChoiceValue>>(() =>
    Object.fromEntries(initial.segments.map((s) => [s.segment_no, defaultChoice(s.match)])),
  );
  const [dialog, setDialog] = useState<'approve' | 'reject' | 'assign' | 'help' | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  // One key per approval attempt: a retried click after a lost reply reuses it.
  const approvalKey = useRef<string | null>(null);

  const can = useCallback((p: string) => permissions.includes(p), [permissions]);
  const reviewable = REVIEWABLE_STATES.includes(detail.state);
  const mine = detail.assigned_to === null || detail.assigned_to === me;
  const canEdit = reviewable && mine && can('document:review');
  const canRequestInfo = reviewable && mine && can('outreach:request');
  const confirmable = CONFIRMABLE_STATES.includes(detail.state);
  const [missingCount, setMissingCount] = useState(0);
  const [priorAuthMissing, setPriorAuthMissing] = useState(0);
  const canDecide = reviewable && mine;
  const segment = detail.segments.find((s) => s.segment_no === segmentNo);
  const order = useMemo(() => reviewOrder(segment?.fields ?? []), [segment]);
  const boxes = useMemo(() => boxesOnPage(detail, segmentNo, page), [detail, segmentNo, page]);
  const summary = useMemo(() => approvalSummary(detail, choices), [detail, choices]);
  const activeField = segment?.fields.find((f) => f.path === activePath);
  const activeLabel = activeField
    ? `${FIELD_LABELS[activeField.path] ?? activeField.path}${
        activeField.confidence !== null ? ` · ${Math.round(activeField.confidence * 100)}%` : ''
      }`
    : null;
  const unset = detail.segments.filter((s) => choices[s.segment_no]?.kind === 'unset');
  const first = detail.segments[0];
  const patientName = first
    ? ['patient.given_name', 'patient.family_name']
        .map((p) => displayValue(first.fields.find((f) => f.path === p)?.value ?? null))
        .filter(Boolean)
        .join(' ')
    : '';

  const reload = useCallback(async () => {
    const response = await fetch(`/api/v1/documents/${detail.document_id}`, {
      cache: 'no-store',
    }).catch(() => null);
    if (response?.ok) setDetail((await response.json()) as ReviewDetail);
  }, [detail.document_id]);

  const select = useCallback(
    (path: string) => {
      setActivePath(path);
      setTab('fields');
      const field = segment?.fields.find((f) => f.path === path);
      setPage((current) => pageForField(field, current));
    },
    [segment],
  );

  // Poll while the write is in flight, so the reviewer sees it land.
  const writeState = detail.write?.state;
  useEffect(() => {
    if (writeState !== 'pending' && writeState !== 'sending') return;
    const timer = window.setInterval(() => void reload(), 1500);
    return () => window.clearInterval(timer);
  }, [writeState, reload]);

  const previous = useRef(writeState);
  useEffect(() => {
    if (previous.current && previous.current !== writeState) {
      if (writeState === 'written') {
        toast.success('Written to the EHR', {
          description: 'The referral and its Provenance are in Medplum.',
        });
      }
      if (writeState === 'failed') {
        toast.error('The EHR write failed', {
          description: 'A supervisor can retry it from this page.',
        });
      }
    }
    previous.current = writeState;
  }, [writeState]);

  const openApprove = useCallback(() => {
    if (!canDecide || !can('document:approve')) return;
    setProblems(unset.map((s) => problemText(`segment:${s.segment_no}:patient_choice_required`)));
    if (unset.length) setTab('patient');
    setDialog('approve');
  }, [canDecide, can, unset]);

  const openReject = useCallback(() => {
    if (!canDecide || !can('document:reject')) return;
    setProblems([]);
    setDialog('reject');
  }, [canDecide, can]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.metaKey || event.ctrlKey || event.altKey || isTyping(event.target) || dialog) {
        return;
      }
      switch (event.key) {
        case 'j':
        case 'k': {
          const next = stepField(order, activePath, event.key === 'j' ? 1 : -1);
          if (next) select(next);
          break;
        }
        case 'e':
          if (!activePath || !canEdit) return;
          setEditingPath(activePath);
          break;
        case '[':
        case ']': {
          const i = detail.pages.findIndex((p) => p.page_no === page);
          const target = detail.pages[i + (event.key === ']' ? 1 : -1)];
          if (target) setPage(target.page_no);
          break;
        }
        case '+':
        case '=':
          setZoom((z) => zoomStep(z, 1));
          break;
        case '-':
          setZoom((z) => zoomStep(z, -1));
          break;
        case '0':
          setZoom(1);
          break;
        case 'a':
          openApprove();
          break;
        case 'x':
          openReject();
          break;
        case '?':
          setDialog('help');
          break;
        default:
          return;
      }
      event.preventDefault();
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [order, activePath, select, canEdit, detail.pages, page, openApprove, openReject, dialog]);

  function onSaved(path: string, value: FieldValue) {
    setEditingPath(null);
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
    toast.success(`${FIELD_LABELS[path] ?? path} updated`);
    void reload();
  }

  async function approve() {
    if (unset.length) return;
    setBusy(true);
    approvalKey.current ??= crypto.randomUUID();
    const patients = detail.segments.map((s) => {
      const c = choices[s.segment_no];
      return { segment_no: s.segment_no, existing_id: c?.kind === 'existing' ? c.id : null };
    });
    const result = await send(`/documents/${detail.document_id}/approve`, {
      json: { state_version: detail.state_version, patients },
      headers: { 'Idempotency-Key': approvalKey.current },
    });
    setBusy(false);
    if (result.ok) {
      setDialog(null);
      toast.success('Approved', { description: 'Writing to the EHR now.' });
      await reload();
      return;
    }
    // Keep the key after a network error: the approval may have landed.
    if (result.reason !== 'network') approvalKey.current = null;
    setProblems(messages(result));
  }

  async function reject(reason: string) {
    setBusy(true);
    const result = await send(`/documents/${detail.document_id}/reject`, {
      json: { state_version: detail.state_version, reason },
    });
    setBusy(false);
    if (result.ok) {
      setDialog(null);
      toast.success('Referral rejected', { description: humanize(reason) });
      await reload();
    } else setProblems(messages(result));
  }

  async function assign(assignee: string | null) {
    setBusy(true);
    const result = await send(`/documents/${detail.document_id}/assign`, { json: { assignee } });
    setBusy(false);
    if (result.ok) {
      setDialog(null);
      toast.success(
        assignee
          ? `Assigned to ${assignee === me ? 'you' : shortId(assignee)}`
          : 'Released to the queue',
      );
      await reload();
    } else toast.error(messages(result)[0]);
  }

  async function retryWrite() {
    setBusy(true);
    const result = await send(`/documents/${detail.document_id}/retry-write`);
    setBusy(false);
    if (result.ok) {
      toast.success('Write queued again');
      await reload();
    } else toast.error(messages(result)[0]);
  }

  const flagged = segment?.fields.filter((f) => f.highlight).length ?? 0;

  return (
    <div className="flex h-full flex-col">
      <header className="bg-surface border-border flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-5 py-3">
        <Tooltip content="Back to the queue">
          <Button variant="ghost" size="icon-sm" asChild>
            <Link href="/queue" aria-label="Back to the queue">
              <ChevronLeft />
            </Link>
          </Button>
        </Tooltip>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="truncate text-lg font-semibold tracking-tight">
              {patientName || 'Referral review'}
            </h1>
            <StateBadge state={detail.state} />
            <PriorityBadge priority={detail.priority as Priority} />
            {reviewable ? (
              <SlaBadge status={slaOf(detail.sla_due_at, now)} label={dueLabel(detail, now)} />
            ) : null}
          </div>
          <p className="text-muted-foreground mt-0.5 flex flex-wrap items-center gap-x-2 text-xs">
            <span title={shortDateTime(detail.received_at)}>
              Received {relativeTime(detail.received_at, now)}
            </span>
            <span aria-hidden>·</span>
            <span className="inline-flex items-center gap-1">
              <FileText className="size-3" aria-hidden />
              {detail.page_count ?? detail.pages.length}{' '}
              {(detail.page_count ?? detail.pages.length) === 1 ? 'page' : 'pages'}
            </span>
            <span aria-hidden>·</span>
            <span className="capitalize">{detail.source}</span>
            {detail.segments.length > 1 ? (
              <>
                <span aria-hidden>·</span>
                <span>{detail.segments.length} referrals in this fax</span>
              </>
            ) : null}
            <span aria-hidden>·</span>
            <span className="font-mono">#{shortId(detail.document_id)}</span>
          </p>
          {detail.purged_at ? (
            <p role="status" className="mt-1 text-xs font-medium">
              Page images and extracted values were deleted on {shortDateTime(detail.purged_at)}{' '}
              under the retention policy. Records in the EHR are not affected.
            </p>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          {reviewable ? (
            detail.assigned_to === me ? (
              <Badge tone="primary">
                <UserRoundCog aria-hidden /> Assigned to you
              </Badge>
            ) : detail.assigned_to ? (
              <Badge tone="warning">
                <Lock aria-hidden /> Another reviewer · read only
              </Badge>
            ) : (
              <Badge>Unassigned</Badge>
            )
          ) : null}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-sm" aria-label="More actions">
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {reviewable && can('document:reassign') ? (
                <DropdownMenuItem onSelect={() => setDialog('assign')}>
                  <UsersRound aria-hidden /> Assign or release
                </DropdownMenuItem>
              ) : null}
              {detail.write?.state === 'failed' && can('writes:pause') ? (
                <DropdownMenuItem onSelect={() => void retryWrite()}>
                  <RotateCcw aria-hidden /> Retry the EHR write
                </DropdownMenuItem>
              ) : null}
              <DropdownMenuItem
                onSelect={() => {
                  void navigator.clipboard?.writeText(detail.document_id);
                  toast('Document id copied');
                }}
              >
                <ClipboardCopy aria-hidden /> Copy document id
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => setDialog('help')}>
                <Keyboard aria-hidden /> Keyboard shortcuts
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          {reviewable && can('document:reject') ? (
            <Tooltip
              content={
                <>
                  Reject <Kbd>x</Kbd>
                </>
              }
            >
              <Button variant="outline" disabled={!canDecide} onClick={openReject}>
                <XCircle aria-hidden /> Reject
              </Button>
            </Tooltip>
          ) : null}
          {reviewable && can('document:approve') ? (
            <Tooltip
              content={
                <>
                  Review the summary and approve <Kbd>a</Kbd>
                </>
              }
            >
              <Button variant="primary" disabled={!canDecide} onClick={openApprove}>
                <FileCheck2 aria-hidden /> Approve
              </Button>
            </Tooltip>
          ) : null}
        </div>
      </header>

      {detail.write ? (
        <WriteTracker
          write={detail.write}
          canRetry={can('writes:pause')}
          onRetry={() => void retryWrite()}
          busy={busy}
        />
      ) : null}
      {detail.state === 'REJECTED' ? (
        <div
          role="status"
          className="bg-surface-muted border-border text-muted-foreground flex items-center gap-2 border-b px-5 py-2.5 text-sm"
        >
          <XCircle className="size-4" aria-hidden />
          Rejected
          {detail.reject_reason ? `: ${humanize(detail.reject_reason).toLowerCase()}` : ''}. Nothing
          was written to the EHR.
        </div>
      ) : null}
      {detail.reasons.length && reviewable ? (
        <div className="bg-warning-subtle/60 border-border text-warning-foreground flex flex-wrap items-center gap-2 border-b px-5 py-2 text-xs">
          <span className="font-semibold">Why this needs attention:</span>
          {summarizeReasons(detail.reasons).map((r) => (
            <Badge key={r} tone="warning" className="bg-surface/60">
              {r}
            </Badge>
          ))}
        </div>
      ) : null}

      <div className="flex min-h-0 flex-1">
        <div className="min-w-0 flex-1">
          <DocumentViewer
            detail={detail}
            page={page}
            onPage={setPage}
            boxes={boxes}
            activePath={activePath}
            activeLabel={activeLabel}
            onSelect={select}
            zoom={zoom}
            onZoom={setZoom}
          />
        </div>
        <aside
          aria-label="Extracted data"
          className="bg-surface border-border flex w-[400px] shrink-0 flex-col border-l xl:w-[460px]"
        >
          {detail.segments.length > 1 ? (
            <div
              role="tablist"
              aria-label="Referrals in this fax"
              className="border-border flex gap-1 border-b px-3 py-2"
            >
              {detail.segments.map((s) => (
                <button
                  key={s.segment_no}
                  type="button"
                  role="tab"
                  aria-selected={s.segment_no === segmentNo}
                  onClick={() => {
                    setSegmentNo(s.segment_no);
                    setActivePath(null);
                    setEditingPath(null);
                  }}
                  className={cn(
                    'rounded-md px-2.5 py-1 text-xs font-medium',
                    s.segment_no === segmentNo
                      ? 'bg-primary text-primary-foreground'
                      : 'text-muted-foreground hover:bg-surface-muted',
                  )}
                >
                  Referral {s.segment_no}
                </button>
              ))}
            </div>
          ) : null}
          {segment ? (
            <Tabs value={tab} onValueChange={setTab} className="flex min-h-0 flex-1 flex-col">
              <TabsList>
                <TabsTrigger value="fields">
                  Fields
                  {flagged ? (
                    <span className="bg-warning-subtle text-warning-foreground rounded-full px-1.5 text-[11px] leading-5 tabular-nums">
                      {flagged}
                    </span>
                  ) : null}
                </TabsTrigger>
                <TabsTrigger value="patient">
                  Patient
                  {choices[segment.segment_no]?.kind === 'unset' ? (
                    <span className="bg-danger size-2 rounded-full" aria-label="choice required" />
                  ) : null}
                </TabsTrigger>
                <TabsTrigger value="outreach">
                  Missing info
                  {missingCount ? (
                    <span className="bg-warning-subtle text-warning-foreground rounded-full px-1.5 text-[11px] leading-5 tabular-nums">
                      {missingCount}
                    </span>
                  ) : null}
                </TabsTrigger>
                <TabsTrigger value="prior-auth">
                  Prior auth
                  {priorAuthMissing ? (
                    <span className="bg-warning-subtle text-warning-foreground rounded-full px-1.5 text-[11px] leading-5 tabular-nums">
                      {priorAuthMissing}
                    </span>
                  ) : null}
                </TabsTrigger>
                {confirmable ? <TabsTrigger value="confirm">Confirm</TabsTrigger> : null}
                <TabsTrigger value="document">Document</TabsTrigger>
              </TabsList>
              <TabsContent value="fields" className="min-h-0 flex-1 overflow-y-auto outline-none">
                <FieldPanel
                  segment={segment}
                  documentId={detail.document_id}
                  activePath={activePath}
                  editingPath={editingPath}
                  editable={canEdit}
                  onSelect={select}
                  onEdit={(p) => {
                    select(p);
                    setEditingPath(p);
                  }}
                  onEditEnd={() => setEditingPath(null)}
                  onSaved={onSaved}
                />
              </TabsContent>
              <TabsContent value="patient" className="min-h-0 flex-1 overflow-y-auto outline-none">
                <PatientPanel
                  segment={segment}
                  choice={choices[segment.segment_no] ?? { kind: 'unset' }}
                  onChoose={(c) => setChoices((cs) => ({ ...cs, [segment.segment_no]: c }))}
                  disabled={!canEdit}
                />
              </TabsContent>
              <TabsContent value="outreach" className="min-h-0 flex-1 overflow-y-auto outline-none">
                <OutreachPanel
                  key={`${segment.segment_no}`}
                  documentId={detail.document_id}
                  segmentNo={segment.segment_no}
                  me={me}
                  canRequest={canRequestInfo}
                  onCount={setMissingCount}
                />
              </TabsContent>
              <TabsContent
                value="prior-auth"
                className="min-h-0 flex-1 overflow-y-auto outline-none"
              >
                <PriorAuthChecklist
                  key={`${segment.segment_no}`}
                  documentId={detail.document_id}
                  segmentNo={segment.segment_no}
                  onCount={setPriorAuthMissing}
                />
              </TabsContent>
              {confirmable ? (
                <TabsContent
                  value="confirm"
                  className="min-h-0 flex-1 overflow-y-auto outline-none"
                >
                  <ConfirmationPanel
                    key={`${segment.segment_no}`}
                    documentId={detail.document_id}
                    segmentNo={segment.segment_no}
                    canConfirm={can('patient:confirm')}
                    me={me}
                  />
                </TabsContent>
              ) : null}
              <TabsContent value="document" className="min-h-0 flex-1 overflow-y-auto outline-none">
                <DocumentPanel detail={detail} me={me} onPage={setPage} />
              </TabsContent>
            </Tabs>
          ) : (
            <div className="min-h-0 flex-1 overflow-y-auto">
              <DeterminationPanel
                documentId={detail.document_id}
                canLink={can('document:review')}
                me={me}
                onPage={setPage}
              />
            </div>
          )}
          <footer className="border-border text-subtle-foreground flex items-center justify-between border-t px-4 py-2 text-[11px]">
            <span>
              <Kbd>j</Kbd> <Kbd>k</Kbd> fields · <Kbd>e</Kbd> edit · <Kbd>?</Kbd> all shortcuts
            </span>
            {!canEdit && reviewable ? <span>Read only</span> : null}
          </footer>
        </aside>
      </div>

      <ApproveDialog
        open={dialog === 'approve'}
        onOpenChange={(o) => setDialog(o ? 'approve' : null)}
        summary={summary}
        problems={problems}
        busy={busy}
        onConfirm={() => void approve()}
      />
      <RejectDialog
        open={dialog === 'reject'}
        onOpenChange={(o) => setDialog(o ? 'reject' : null)}
        busy={busy}
        problems={problems}
        onConfirm={(r) => void reject(r)}
      />
      {dialog === 'assign' ? (
        <ReassignDialog
          open
          onOpenChange={(o) => setDialog(o ? 'assign' : null)}
          staff={staff}
          me={me}
          current={detail.assigned_to}
          busy={busy}
          onConfirm={(a) => void assign(a)}
        />
      ) : null}
      <ShortcutsDialog
        open={dialog === 'help'}
        onOpenChange={(o) => setDialog(o ? 'help' : null)}
        shortcuts={SHORTCUTS}
      />
    </div>
  );
}
