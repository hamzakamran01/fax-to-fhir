import { Check, X } from 'lucide-react';
import Link from 'next/link';
import { activeFilterCount, type Params, setHref, toggleHref, values } from '@/lib/queue/filters';
import { cn } from '@/lib/utils';

const GROUPS: Array<{ key: string; label: string; options: Array<[string, string]> }> = [
  {
    key: 'priority',
    label: 'Priority',
    options: [
      ['stat', 'STAT'],
      ['urgent', 'Urgent'],
      ['routine', 'Routine'],
    ],
  },
  {
    key: 'sla',
    label: 'SLA',
    options: [
      ['overdue', 'Overdue'],
      ['due_soon', 'Due within 1 h'],
      ['on_track', 'On track'],
    ],
  },
];

function Chip({ href, on, children }: { href: string; on: boolean; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      aria-pressed={on}
      role="button"
      className={cn(
        'inline-flex h-7 items-center gap-1 rounded-full border px-2.5 text-xs font-medium transition-colors',
        on
          ? 'border-primary bg-primary-subtle text-primary-subtle-foreground'
          : 'border-border-strong bg-surface text-muted-foreground hover:text-foreground hover:bg-surface-muted',
      )}
    >
      {on ? <Check className="size-3" aria-hidden /> : null}
      {children}
    </Link>
  );
}

export function FilterBar({
  params,
  counts,
  total,
}: {
  params: Params;
  counts: { NEEDS_ATTENTION: number; READY_FOR_REVIEW: number };
  total: number;
}) {
  const state = values(params, 'state');
  const stateValue = state.length === 1 ? state[0] : null;
  const assigned = values(params, 'assigned')[0] ?? 'any';
  const active = activeFilterCount(params);
  const tabs: Array<[string | null, string, number]> = [
    [null, 'All', counts.NEEDS_ATTENTION + counts.READY_FOR_REVIEW],
    ['NEEDS_ATTENTION', 'Needs attention', counts.NEEDS_ATTENTION],
    ['READY_FOR_REVIEW', 'Ready for review', counts.READY_FOR_REVIEW],
  ];

  return (
    <div className="flex flex-col gap-3">
      <nav aria-label="Queue status" className="border-border flex items-center gap-1 border-b">
        {tabs.map(([value, label, count]) => {
          const on = value === stateValue || (value === null && state.length !== 1);
          return (
            <Link
              key={label}
              href={setHref(params, 'state', value)}
              aria-current={on ? 'page' : undefined}
              className={cn(
                'text-muted-foreground hover:text-foreground relative inline-flex h-10 items-center gap-2 px-3 text-sm font-medium transition-colors',
                on &&
                  'text-foreground after:bg-primary after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full',
              )}
            >
              {label}
              <span
                className={cn(
                  'rounded-full px-1.5 text-[11px] leading-5 tabular-nums',
                  on
                    ? 'bg-primary text-primary-foreground'
                    : 'bg-surface-sunken text-muted-foreground',
                )}
              >
                {count}
              </span>
            </Link>
          );
        })}
      </nav>
      <div
        className="flex flex-wrap items-center gap-x-5 gap-y-2"
        role="group"
        aria-label="Filters"
      >
        {GROUPS.map((group) => (
          <div key={group.key} className="flex items-center gap-1.5">
            <span className="text-muted-foreground mr-0.5 text-xs font-medium">{group.label}</span>
            {group.options.map(([value, label]) => (
              <Chip
                key={value}
                href={toggleHref(params, group.key, value)}
                on={values(params, group.key).includes(value)}
              >
                {label}
              </Chip>
            ))}
          </div>
        ))}
        <div className="flex items-center gap-1.5">
          <span className="text-muted-foreground mr-0.5 text-xs font-medium">Assignee</span>
          {(
            [
              ['any', 'Anyone'],
              ['me', 'Me'],
              ['unassigned', 'Unassigned'],
            ] as const
          ).map(([value, label]) => (
            <Chip
              key={value}
              href={setHref(params, 'assigned', value === 'any' ? null : value)}
              on={assigned === value}
            >
              {label}
            </Chip>
          ))}
        </div>
        <div className="text-muted-foreground ml-auto flex items-center gap-3 text-xs">
          <span aria-live="polite">
            {total} {total === 1 ? 'document' : 'documents'}
          </span>
          {active > 0 ? (
            <Link
              href="/queue"
              className="text-primary inline-flex items-center gap-1 font-medium hover:underline"
            >
              <X className="size-3" aria-hidden />
              Clear {active} {active === 1 ? 'filter' : 'filters'}
            </Link>
          ) : null}
        </div>
      </div>
    </div>
  );
}
