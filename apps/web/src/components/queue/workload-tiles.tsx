import { AlarmClock, CircleDot, Clock, TriangleAlert, UserRound } from 'lucide-react';
import Link from 'next/link';
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

type Tone = 'warning' | 'primary' | 'danger' | 'neutral';

const TONE: Record<Tone, string> = {
  warning: 'bg-warning-subtle text-warning-foreground',
  primary: 'bg-primary-subtle text-primary-subtle-foreground',
  danger: 'bg-danger-subtle text-danger-foreground',
  neutral: 'bg-surface-muted text-muted-foreground',
};

function Tile({
  href,
  label,
  value,
  hint,
  icon,
  tone,
  active,
}: {
  href: string;
  label: string;
  value: number;
  hint: string;
  icon: ReactNode;
  tone: Tone;
  active: boolean;
}) {
  return (
    <Link
      href={href}
      aria-current={active ? 'true' : undefined}
      className={cn(
        'bg-surface border-border hover:border-border-strong group flex items-start gap-3 rounded-lg border p-3.5 shadow-sm transition-[border-color,box-shadow,transform] duration-(--duration-base) ease-(--ease-standard) hover:-translate-y-px hover:shadow-md focus-visible:outline-2 focus-visible:outline-offset-2 motion-reduce:hover:translate-y-0',
        active && 'border-primary ring-primary bg-primary-subtle/40 ring-1',
      )}
    >
      <span
        className={cn(
          'flex size-9 shrink-0 items-center justify-center rounded-md [&_svg]:size-[18px]',
          TONE[tone],
        )}
      >
        {icon}
      </span>
      <span className="min-w-0">
        <span className="text-muted-foreground block text-xs font-medium">{label}</span>
        <span className="block text-2xl leading-tight font-semibold tabular-nums">{value}</span>
        <span className="text-subtle-foreground block truncate text-[11px]">{hint}</span>
      </span>
    </Link>
  );
}

export function WorkloadTiles({
  counts,
  summary,
  active,
}: {
  counts: { NEEDS_ATTENTION: number; READY_FOR_REVIEW: number };
  summary: { overdue: number; due_soon: number; unassigned: number; mine: number };
  active: string | null;
}) {
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      <Tile
        href="/queue?sla=overdue"
        label="Overdue"
        value={summary.overdue}
        hint="Past the SLA due time"
        icon={<AlarmClock aria-hidden />}
        tone={summary.overdue > 0 ? 'danger' : 'neutral'}
        active={active === 'sla=overdue'}
      />
      <Tile
        href="/queue?sla=due_soon"
        label="Due within 1 h"
        value={summary.due_soon}
        hint="Review these next"
        icon={<Clock aria-hidden />}
        tone={summary.due_soon > 0 ? 'warning' : 'neutral'}
        active={active === 'sla=due_soon'}
      />
      <Tile
        href="/queue?state=NEEDS_ATTENTION"
        label="Needs attention"
        value={counts.NEEDS_ATTENTION}
        hint="Duplicates, poor pages, gaps"
        icon={<TriangleAlert aria-hidden />}
        tone={counts.NEEDS_ATTENTION > 0 ? 'warning' : 'neutral'}
        active={active === 'state=NEEDS_ATTENTION'}
      />
      <Tile
        href="/queue?state=READY_FOR_REVIEW"
        label="Ready for review"
        value={counts.READY_FOR_REVIEW}
        hint="Checks passed"
        icon={<CircleDot aria-hidden />}
        tone="primary"
        active={active === 'state=READY_FOR_REVIEW'}
      />
      <Tile
        href="/queue?assigned=me"
        label="Assigned to you"
        value={summary.mine}
        hint={`${summary.unassigned} unassigned in the queue`}
        icon={<UserRound aria-hidden />}
        tone="neutral"
        active={active === 'assigned=me'}
      />
    </div>
  );
}
