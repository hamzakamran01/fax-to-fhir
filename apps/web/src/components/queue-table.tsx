'use client';

import { ArrowRight, FileText, Hand, Inbox, Keyboard, Layers, RefreshCw } from 'lucide-react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useRef, useState, useTransition } from 'react';
import { toast } from 'sonner';
import { PriorityBadge, SlaBadge, StateBadge } from '@/components/status';
import { Button } from '@/components/ui/button';
import { Dialog, DialogBody, DialogContent } from '@/components/ui/dialog';
import { Kbd } from '@/components/ui/kbd';
import { Tooltip } from '@/components/ui/tooltip';
import { dueLabel, type QueueItem } from '@/lib/queue/types';
import { humanize, initials, relativeTime, shortDateTime } from '@/lib/ui/format';
import { cn } from '@/lib/utils';

export const SHORTCUTS: ReadonlyArray<[string[], string]> = [
  [['j', '↓'], 'Next document'],
  [['k', '↑'], 'Previous document'],
  [['Enter', 'o'], 'Open the selected document'],
  [['c'], 'Claim the selected document'],
  [['r'], 'Refresh the queue'],
  [['?'], 'Show keyboard shortcuts'],
];

const ACCENT: Record<QueueItem['priority'], string> = {
  stat: 'before:bg-danger',
  urgent: 'before:bg-warning',
  routine: 'before:bg-transparent',
};

function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName))
  );
}

export function ShortcutsDialog({
  open,
  onOpenChange,
  shortcuts,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  shortcuts: ReadonlyArray<[string[], string]>;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Keyboard shortcuts"
        description="Work the queue without the mouse."
        size="sm"
      >
        <DialogBody>
          <dl className="divide-border divide-y">
            {shortcuts.map(([keys, action]) => (
              <div key={action} className="flex items-center justify-between py-2">
                <dt className="text-sm">{action}</dt>
                <dd className="flex gap-1">
                  {keys.map((k) => (
                    <Kbd key={k}>{k}</Kbd>
                  ))}
                </dd>
              </div>
            ))}
          </dl>
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}

function Assignee({ item, me }: { item: QueueItem; me: string }) {
  if (!item.assigned_to) {
    return <span className="text-subtle-foreground text-xs">Unassigned</span>;
  }
  const mine = item.assigned_to === me;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs">
      <span
        aria-hidden
        className={cn(
          'flex size-6 items-center justify-center rounded-full text-[10px] font-semibold',
          mine ? 'bg-primary text-primary-foreground' : 'bg-surface-sunken text-muted-foreground',
        )}
      >
        {mine ? 'You' : initials(item.assigned_to)}
      </span>
      <span className={mine ? 'font-medium' : 'text-muted-foreground'}>
        {mine ? 'You' : 'Another reviewer'}
      </span>
    </span>
  );
}

export function QueueTable({
  items,
  me,
  canClaim,
  now,
  emptyHint,
}: {
  items: QueueItem[];
  me: string;
  canClaim: boolean;
  /** Render time from the server, so SLA labels match between server and client. */
  now: number;
  emptyHint?: React.ReactNode;
}) {
  const router = useRouter();
  const [selected, setSelected] = useState(0);
  const [help, setHelp] = useState(false);
  const [pending, startTransition] = useTransition();
  const rows = useRef<Array<HTMLTableRowElement | null>>([]);
  const focusRows = useRef(false);

  const open = useCallback(
    (item: QueueItem | undefined) => {
      if (item) router.push(`/documents/${item.document_id}`);
    },
    [router],
  );

  const refresh = useCallback(() => startTransition(() => router.refresh()), [router]);

  const claim = useCallback(
    async (item: QueueItem | undefined) => {
      if (!item || !canClaim) return;
      const response = await fetch(`/api/v1/documents/${item.document_id}/claim`, {
        method: 'POST',
      }).catch(() => null);
      if (response?.ok) {
        toast.success('Document claimed', {
          description: `${item.patient_name ?? 'The referral'} is now assigned to you.`,
          action: { label: 'Open', onClick: () => open(item) },
        });
        refresh();
        return;
      }
      const body = (await response?.json().catch(() => ({}))) as { detail?: { reason?: string } };
      toast.error(
        body?.detail?.reason === 'assigned_to_other'
          ? 'Another reviewer already has this document.'
          : 'The document could not be claimed.',
      );
    },
    [canClaim, open, refresh],
  );

  useEffect(() => {
    if (focusRows.current) rows.current[selected]?.focus();
  }, [selected]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.altKey || event.ctrlKey || event.metaKey || isTyping(event.target)) return;
      if (document.querySelector('[role="dialog"]')) return;
      const last = items.length - 1;
      switch (event.key) {
        case 'j':
        case 'ArrowDown':
          focusRows.current = true;
          setSelected((i) => Math.min(last, i + 1));
          break;
        case 'k':
        case 'ArrowUp':
          focusRows.current = true;
          setSelected((i) => Math.max(0, i - 1));
          break;
        case 'Enter':
        case 'o':
          if (
            event.target instanceof HTMLAnchorElement ||
            event.target instanceof HTMLButtonElement
          ) {
            return;
          }
          open(items[selected]);
          break;
        case 'c':
          void claim(items[selected]);
          break;
        case 'r':
          refresh();
          break;
        case '?':
          setHelp(true);
          break;
        default:
          return;
      }
      event.preventDefault();
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [items, selected, open, claim, refresh]);

  return (
    <div className="bg-surface border-border overflow-hidden rounded-lg border shadow-sm">
      <div className="border-border flex items-center justify-between gap-3 border-b px-4 py-2.5">
        <p className="text-muted-foreground text-xs">
          Sorted by priority, then SLA due time, then arrival.
        </p>
        <div className="flex items-center gap-1">
          <Tooltip content="Refresh (r)">
            <Button variant="ghost" size="icon-sm" onClick={refresh} aria-label="Refresh the queue">
              <RefreshCw className={cn(pending && 'animate-spin')} />
            </Button>
          </Tooltip>
          <Tooltip content="Keyboard shortcuts (?)">
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={() => setHelp(true)}
              aria-label="Keyboard shortcuts"
            >
              <Keyboard />
            </Button>
          </Tooltip>
        </div>
      </div>
      {items.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 px-6 py-16 text-center">
          <span className="bg-success-subtle text-success-foreground flex size-12 items-center justify-center rounded-full">
            <Inbox className="size-6" aria-hidden />
          </span>
          <p className="text-base font-semibold">Nothing here</p>
          <p className="text-muted-foreground max-w-sm text-sm">
            {emptyHint ?? 'No documents match these filters.'}
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="density-rows w-full border-collapse text-left text-sm">
            <caption className="sr-only">
              Review queue, sorted by priority then SLA. Press question mark for keyboard shortcuts.
            </caption>
            <thead className="bg-surface-muted/95 text-muted-foreground sticky top-0 z-(--z-sticky) text-xs backdrop-blur-sm">
              <tr className="border-border border-b">
                <th scope="col" className="py-2 pr-3 pl-5 font-medium">
                  Priority
                </th>
                <th scope="col" className="py-2 pr-3 font-medium">
                  Patient and referral
                </th>
                <th scope="col" className="py-2 pr-3 font-medium">
                  Status
                </th>
                <th scope="col" className="py-2 pr-3 font-medium">
                  Received
                </th>
                <th scope="col" className="py-2 pr-3 font-medium">
                  SLA
                </th>
                <th scope="col" className="py-2 pr-3 font-medium">
                  Assignee
                </th>
                <th scope="col" className="py-2 pr-4 text-right font-medium">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((item, index) => {
                const isSelected = index === selected;
                const claimable = canClaim && !item.assigned_to;
                return (
                  <tr
                    key={item.document_id}
                    ref={(el) => {
                      rows.current[index] = el;
                    }}
                    tabIndex={isSelected ? 0 : -1}
                    aria-selected={isSelected}
                    onClick={() => setSelected(index)}
                    onDoubleClick={() => open(item)}
                    className={cn(
                      'border-border group relative cursor-pointer border-b transition-colors outline-none last:border-b-0 hover:bg-surface-muted/70',
                      isSelected && 'bg-primary-subtle/50 hover:bg-primary-subtle/60',
                      'focus-visible:bg-primary-subtle/60 focus-visible:ring-ring focus-visible:ring-2 focus-visible:ring-inset',
                    )}
                  >
                    <td
                      className={cn(
                        'relative py-3 pr-3 pl-5 align-top before:absolute before:inset-y-0 before:left-0 before:w-[3px]',
                        ACCENT[item.priority],
                      )}
                    >
                      <PriorityBadge priority={item.priority} />
                    </td>
                    <td className="py-3 pr-3 align-top">
                      <Link
                        href={`/documents/${item.document_id}`}
                        className="text-foreground font-semibold underline-offset-2 hover:underline"
                      >
                        {item.patient_name ?? (
                          <span className="text-muted-foreground italic">Name not read</span>
                        )}
                      </Link>
                      <div className="text-muted-foreground mt-0.5 flex flex-wrap items-center gap-x-2 text-xs">
                        <span>{item.specialty ?? 'Specialty not read'}</span>
                        {item.segment_count > 1 ? (
                          <span className="inline-flex items-center gap-1">
                            <Layers className="size-3" aria-hidden />
                            {item.segment_count} referrals
                          </span>
                        ) : null}
                        {item.page_count ? (
                          <span className="inline-flex items-center gap-1">
                            <FileText className="size-3" aria-hidden />
                            {item.page_count} {item.page_count === 1 ? 'page' : 'pages'}
                          </span>
                        ) : null}
                      </div>
                    </td>
                    <td className="py-3 pr-3 align-top">
                      <StateBadge state={item.state} />
                      <div className="text-muted-foreground mt-1 text-xs">
                        {item.highlight_count > 0
                          ? `${item.highlight_count} ${item.highlight_count === 1 ? 'field' : 'fields'} to check`
                          : 'No flagged fields'}
                        {item.attention_reason ? ` · ${humanize(item.attention_reason)}` : ''}
                      </div>
                    </td>
                    <td className="py-3 pr-3 align-top text-xs whitespace-nowrap">
                      <time dateTime={item.received_at} title={shortDateTime(item.received_at)}>
                        {relativeTime(item.received_at, now)}
                      </time>
                      <div className="text-subtle-foreground capitalize">{item.source}</div>
                    </td>
                    <td className="py-3 pr-3 align-top">
                      <SlaBadge status={item.sla_status} label={dueLabel(item, now)} />
                    </td>
                    <td className="py-3 pr-3 align-top">
                      <Assignee item={item} me={me} />
                    </td>
                    <td className="py-3 pr-4 text-right align-top whitespace-nowrap">
                      <div className="flex justify-end gap-1.5">
                        {claimable ? (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={(e) => {
                              e.stopPropagation();
                              void claim(item);
                            }}
                          >
                            <Hand aria-hidden />
                            Claim
                          </Button>
                        ) : null}
                        <Button size="sm" variant={isSelected ? 'primary' : 'secondary'} asChild>
                          <Link href={`/documents/${item.document_id}`}>
                            Review
                            <ArrowRight aria-hidden />
                          </Link>
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <ShortcutsDialog open={help} onOpenChange={setHelp} shortcuts={SHORTCUTS} />
    </div>
  );
}
