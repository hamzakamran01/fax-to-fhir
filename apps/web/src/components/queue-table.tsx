'use client';

import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useRef, useState } from 'react';
import { dueLabel, type QueueItem, type SlaStatus } from '@/lib/queue/types';
import { cn } from '@/lib/utils';

const SLA_STYLE: Record<SlaStatus, string> = {
  overdue: 'border-red-300 bg-red-50 text-red-900',
  due_soon: 'border-amber-300 bg-amber-50 text-amber-900',
  on_track: 'border-border bg-muted',
};

const PRIORITY_STYLE: Record<QueueItem['priority'], string> = {
  stat: 'border-red-300 bg-red-50 text-red-900 font-semibold',
  urgent: 'border-amber-300 bg-amber-50 text-amber-900',
  routine: 'border-border bg-muted',
};

const STATE_LABEL: Record<QueueItem['state'], string> = {
  NEEDS_ATTENTION: 'Needs attention',
  READY_FOR_REVIEW: 'Ready for review',
};

export const SHORTCUTS: ReadonlyArray<[string, string]> = [
  ['j / ArrowDown', 'next document'],
  ['k / ArrowUp', 'previous document'],
  ['Enter or o', 'open the selected document'],
  ['c', 'claim the selected document'],
  ['r', 'refresh the queue'],
  ['?', 'show or hide shortcuts'],
];

function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName))
  );
}

export function QueueTable({
  items,
  me,
  canClaim,
  now,
}: {
  items: QueueItem[];
  me: string;
  canClaim: boolean;
  /** Render time from the server, so SLA labels match between server and client. */
  now: number;
}) {
  const router = useRouter();
  const [selected, setSelected] = useState(0);
  const [help, setHelp] = useState(false);
  const [status, setStatus] = useState('');
  const rows = useRef<Array<HTMLTableRowElement | null>>([]);
  const open = useCallback(
    (item: QueueItem | undefined) => {
      if (item) router.push(`/documents/${item.document_id}`);
    },
    [router],
  );

  const claim = useCallback(
    async (item: QueueItem | undefined) => {
      if (!item || !canClaim) return;
      const response = await fetch(`/api/v1/documents/${item.document_id}/claim`, {
        method: 'POST',
      });
      if (response.ok) {
        setStatus('Document claimed.');
        router.refresh();
      } else {
        const body = (await response.json().catch(() => ({}))) as { detail?: { reason?: string } };
        setStatus(
          body.detail?.reason === 'assigned_to_other'
            ? 'Another reviewer already has this document.'
            : 'The document could not be claimed.',
        );
      }
    },
    [canClaim, router],
  );

  useEffect(() => {
    rows.current[selected]?.focus();
  }, [selected]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.altKey || event.ctrlKey || event.metaKey || isTyping(event.target)) return;
      const last = items.length - 1;
      switch (event.key) {
        case 'j':
        case 'ArrowDown':
          setSelected((i) => Math.min(last, i + 1));
          break;
        case 'k':
        case 'ArrowUp':
          setSelected((i) => Math.max(0, i - 1));
          break;
        case 'Enter':
        case 'o':
          open(items[selected]);
          break;
        case 'c':
          void claim(items[selected]);
          break;
        case 'r':
          router.refresh();
          break;
        case '?':
          setHelp((h) => !h);
          break;
        default:
          return;
      }
      event.preventDefault();
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [items, selected, open, claim, router]);

  if (items.length === 0) {
    return <p className="text-muted-foreground mt-6 text-sm">No documents match these filters.</p>;
  }

  return (
    <div className="mt-4">
      <p role="status" aria-live="polite" className="min-h-5 text-sm">
        {status}
      </p>
      {help ? (
        <dl
          aria-label="Keyboard shortcuts"
          className="border-border mb-3 grid grid-cols-2 gap-1 rounded-lg border p-3 text-sm"
        >
          {SHORTCUTS.map(([key, action]) => (
            <div key={key} className="contents">
              <dt className="font-mono">{key}</dt>
              <dd>{action}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      <table className="w-full border-collapse text-left text-sm">
        <caption className="sr-only">
          Review queue, sorted by priority then SLA. Press question mark for keyboard shortcuts.
        </caption>
        <thead>
          <tr className="border-border border-b">
            <th scope="col" className="py-2 pr-3">
              Priority
            </th>
            <th scope="col" className="py-2 pr-3">
              SLA
            </th>
            <th scope="col" className="py-2 pr-3">
              Patient
            </th>
            <th scope="col" className="py-2 pr-3">
              Specialty
            </th>
            <th scope="col" className="py-2 pr-3">
              Status
            </th>
            <th scope="col" className="py-2 pr-3">
              Assigned
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => (
            <tr
              key={item.document_id}
              ref={(el) => {
                rows.current[index] = el;
              }}
              tabIndex={index === selected ? 0 : -1}
              aria-selected={index === selected}
              onClick={() => setSelected(index)}
              onDoubleClick={() => open(item)}
              className={cn(
                'border-border cursor-pointer border-b outline-none focus-visible:ring-2 focus-visible:ring-black',
                index === selected && 'bg-muted',
              )}
            >
              <td className="py-2 pr-3">
                <span
                  className={cn(
                    'rounded border px-2 py-0.5 text-xs uppercase',
                    PRIORITY_STYLE[item.priority],
                  )}
                >
                  {item.priority}
                </span>
              </td>
              <td className="py-2 pr-3">
                {item.sla_status ? (
                  <span
                    className={cn('rounded border px-2 py-0.5 text-xs', SLA_STYLE[item.sla_status])}
                  >
                    {dueLabel(item, now)}
                  </span>
                ) : (
                  'No SLA'
                )}
              </td>
              <td className="py-2 pr-3">
                <a
                  href={`/documents/${item.document_id}`}
                  className="underline-offset-2 hover:underline"
                >
                  {item.patient_name ?? 'Unreadable name'}
                </a>
                {item.segment_count > 1 ? (
                  <span className="text-muted-foreground ml-1 text-xs">
                    +{item.segment_count - 1} more
                  </span>
                ) : null}
              </td>
              <td className="py-2 pr-3">{item.specialty ?? '-'}</td>
              <td className="py-2 pr-3">
                {STATE_LABEL[item.state]}
                {item.highlight_count > 0 ? (
                  <span className="text-muted-foreground ml-1 text-xs">
                    ({item.highlight_count} to check)
                  </span>
                ) : null}
              </td>
              <td className="py-2 pr-3">
                {item.assigned_to === me ? 'You' : item.assigned_to ? 'Taken' : 'Open'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
