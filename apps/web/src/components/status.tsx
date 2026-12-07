import {
  AlarmClock,
  ArrowUp,
  CheckCircle2,
  CircleDashed,
  CircleDot,
  Clock,
  LoaderCircle,
  Minus,
  Send,
  Siren,
  TriangleAlert,
  XCircle,
} from 'lucide-react';
import type { ReactNode } from 'react';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import type { Priority, SlaStatus } from '@/lib/queue/types';

interface Look {
  tone: BadgeTone;
  icon: ReactNode;
  label: string;
}

const PRIORITY: Record<Priority, Look> = {
  stat: { tone: 'solidDanger', icon: <Siren aria-hidden />, label: 'STAT' },
  urgent: { tone: 'warning', icon: <ArrowUp aria-hidden />, label: 'Urgent' },
  routine: { tone: 'neutral', icon: <Minus aria-hidden />, label: 'Routine' },
};

export function PriorityBadge({ priority }: { priority: Priority }) {
  const look = PRIORITY[priority] ?? PRIORITY.routine;
  return (
    <Badge tone={look.tone}>
      {look.icon}
      {look.label}
    </Badge>
  );
}

const SLA: Record<SlaStatus, { tone: BadgeTone; icon: ReactNode }> = {
  overdue: { tone: 'danger', icon: <AlarmClock aria-hidden /> },
  due_soon: { tone: 'warning', icon: <Clock aria-hidden /> },
  on_track: { tone: 'neutral', icon: <Clock aria-hidden /> },
};

export function SlaBadge({ status, label }: { status: SlaStatus | null; label: string }) {
  if (!status) return <span className="text-subtle-foreground text-xs">No SLA</span>;
  const look = SLA[status];
  return (
    <Badge tone={look.tone} className="tabular-nums">
      {look.icon}
      {label}
    </Badge>
  );
}

const STATE: Record<string, Look> = {
  NEEDS_ATTENTION: {
    tone: 'warning',
    icon: <TriangleAlert aria-hidden />,
    label: 'Needs attention',
  },
  READY_FOR_REVIEW: { tone: 'primary', icon: <CircleDot aria-hidden />, label: 'Ready for review' },
  APPROVED: { tone: 'primary', icon: <Send aria-hidden />, label: 'Approved' },
  WRITING: {
    tone: 'primary',
    icon: <LoaderCircle aria-hidden className="animate-spin" />,
    label: 'Writing to EHR',
  },
  WRITTEN: { tone: 'success', icon: <CheckCircle2 aria-hidden />, label: 'Written to EHR' },
  WRITE_FAILED: { tone: 'danger', icon: <XCircle aria-hidden />, label: 'Write failed' },
  REJECTED: { tone: 'neutral', icon: <XCircle aria-hidden />, label: 'Rejected' },
};

export function StateBadge({ state }: { state: string }) {
  const look = STATE[state] ?? {
    tone: 'neutral' as const,
    icon: <CircleDashed aria-hidden />,
    label: state.replaceAll('_', ' ').toLowerCase(),
  };
  return (
    <Badge tone={look.tone}>
      {look.icon}
      {look.label}
    </Badge>
  );
}
