import { CircleAlert, CircleCheck } from 'lucide-react';
import Link from 'next/link';
import type { ReactNode } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import {
  barShares,
  type DayVolume,
  formatDuration,
  formatRate,
  formatUsd,
  type OperationsMetrics,
  type PipelineMetrics,
  totals,
  WINDOWS,
  type WindowDays,
} from '@/lib/ops/metrics';
import { humanize } from '@/lib/ui/format';
import { cn } from '@/lib/utils';

function Tile({
  label,
  value,
  detail,
  status,
}: {
  label: string;
  value: string;
  detail?: ReactNode;
  status?: { ok: boolean; text: string };
}) {
  return (
    <div className="bg-surface border-border rounded-lg border p-4 shadow-sm">
      <p className="text-muted-foreground text-xs font-medium">{label}</p>
      <p className="mt-1 text-2xl leading-tight font-semibold tabular-nums">{value}</p>
      {detail ? <p className="text-muted-foreground mt-1 text-xs">{detail}</p> : null}
      {status ? (
        <p
          className={cn(
            'mt-2 inline-flex items-center gap-1 text-xs font-medium [&_svg]:size-3.5',
            status.ok ? 'text-success-foreground' : 'text-warning-foreground',
          )}
        >
          {status.ok ? <CircleCheck aria-hidden /> : <CircleAlert aria-hidden />}
          {status.text}
        </p>
      ) : null}
    </div>
  );
}

function shortDate(iso: string): string {
  const [, month, day] = iso.split('-');
  return `${Number(month)}/${Number(day)}`;
}

/** Documents received per day: one series, bars from the baseline, a tooltip per bar. */
function VolumeChart({ days }: { days: DayVolume[] }) {
  const shares = barShares(days);
  const labelEvery = Math.ceil(days.length / 10);
  return (
    <figure>
      <div
        className="border-border relative flex h-48 items-end gap-0.5 border-b"
        role="img"
        aria-label={`Documents received per day, ${days.length} days. A table follows.`}
      >
        {days.map((d, i) => (
          <div
            key={d.date}
            tabIndex={0}
            className="group relative flex h-full min-w-0 flex-1 items-end outline-none"
          >
            <div
              className={cn(
                'bg-primary group-hover:bg-primary-hover group-focus-visible:bg-primary-hover w-full rounded-t-[4px]',
                d.received === 0 && 'bg-transparent',
              )}
              style={{ height: `${Math.max(shares[i]! * 100, d.received ? 2 : 0)}%` }}
            />
            <div className="bg-surface border-border pointer-events-none invisible absolute bottom-full left-1/2 z-10 mb-1 -translate-x-1/2 rounded-md border px-2.5 py-1.5 text-xs whitespace-nowrap shadow-md group-hover:visible group-focus-visible:visible">
              <p className="font-medium">{d.date}</p>
              <p className="tabular-nums">Received {d.received}</p>
              <p className="text-muted-foreground tabular-nums">
                Approved {d.approved} · Rejected {d.rejected}
              </p>
            </div>
          </div>
        ))}
      </div>
      <div className="text-muted-foreground mt-1 flex gap-0.5 text-[11px] tabular-nums">
        {days.map((d, i) => (
          <span key={d.date} className="min-w-0 flex-1 truncate text-center">
            {i % labelEvery === 0 ? shortDate(d.date) : ''}
          </span>
        ))}
      </div>
      <details className="mt-3 text-sm">
        <summary className="text-muted-foreground cursor-pointer text-xs">Show as a table</summary>
        <table className="mt-2 w-full text-xs tabular-nums">
          <thead className="text-muted-foreground text-left">
            <tr>
              <th className="py-1 font-medium">Day (UTC)</th>
              <th className="py-1 text-right font-medium">Received</th>
              <th className="py-1 text-right font-medium">Approved</th>
              <th className="py-1 text-right font-medium">Rejected</th>
            </tr>
          </thead>
          <tbody className="divide-border divide-y">
            {days.map((d) => (
              <tr key={d.date}>
                <td className="py-1">{d.date}</td>
                <td className="py-1 text-right">{d.received}</td>
                <td className="py-1 text-right">{d.approved}</td>
                <td className="py-1 text-right">{d.rejected}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

export function WindowPicker({ days }: { days: WindowDays }) {
  return (
    <nav aria-label="Time window" className="bg-surface-muted inline-flex rounded-md p-0.5 text-sm">
      {WINDOWS.map((w) => (
        <Link
          key={w}
          href={`/dashboard?days=${w}`}
          aria-current={w === days ? 'page' : undefined}
          className={cn(
            'rounded px-3 py-1 font-medium',
            w === days
              ? 'bg-surface text-foreground shadow-sm'
              : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {w} days
        </Link>
      ))}
    </nav>
  );
}

export function OpsDashboard({
  ops,
  pipeline,
}: {
  ops: OperationsMetrics;
  pipeline: PipelineMetrics;
}) {
  const sum = totals(ops.volume_by_day);
  const decision = ops.turnaround.received_to_decision;
  const written = ops.turnaround.received_to_written;
  const backlog = ops.backlog;
  return (
    <div className="flex flex-col gap-6">
      <section aria-label="Key figures" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Tile
          label="Referrals received"
          value={String(sum.received)}
          detail={`${sum.approved} approved, ${sum.rejected} rejected`}
        />
        <Tile
          label="Received to decision (median)"
          value={formatDuration(decision.p50_ms)}
          detail={`p90 ${formatDuration(decision.p90_ms)} · ${decision.count} decided · to EHR ${formatDuration(written.p50_ms)}`}
        />
        <Tile
          label="Urgent backlog"
          value={String(backlog.urgent_open)}
          detail={
            backlog.oldest_urgent_age_minutes === null
              ? `${backlog.open} open in total`
              : `${backlog.open} open in total · oldest urgent ${formatDuration(backlog.oldest_urgent_age_minutes * 60_000)}`
          }
          status={
            backlog.urgent_overdue
              ? { ok: false, text: `${backlog.urgent_overdue} past SLA` }
              : { ok: true, text: 'None past SLA' }
          }
        />
        <Tile
          label="Auto-draft rate"
          value={formatRate(ops.auto_draft.rate)}
          detail={`${ops.auto_draft.auto_drafted} of ${ops.auto_draft.reached_review} reached review without needing attention`}
        />
        <Tile
          label="Field edit rate"
          value={formatRate(ops.edits.field_edit_rate)}
          detail={`${ops.edits.edited_fields} of ${ops.edits.fields} fields changed · ${formatRate(ops.edits.documents_with_edits_rate)} of approved referrals edited`}
        />
        <Tile
          label="Cost per referral (median)"
          value={formatUsd(ops.cost.per_document_p50_usd)}
          detail={`p95 ${formatUsd(ops.cost.per_document_p95_usd)} · ${formatUsd(ops.cost.total_usd)} over ${ops.cost.documents} referrals`}
        />
      </section>

      <Card>
        <CardHeader>
          <CardTitle>Referrals received per day</CardTitle>
        </CardHeader>
        <CardContent>
          <VolumeChart days={ops.volume_by_day} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Pipeline stages</CardTitle>
        </CardHeader>
        <CardContent>
          {pipeline.stages.length ? (
            <table className="density-rows w-full text-sm tabular-nums">
              <thead className="text-muted-foreground text-left text-xs">
                <tr>
                  <th className="py-1.5 font-medium">Stage</th>
                  <th className="py-1.5 text-right font-medium">Runs</th>
                  <th className="py-1.5 text-right font-medium">Failed</th>
                  <th className="py-1.5 text-right font-medium">Median</th>
                  <th className="py-1.5 text-right font-medium">p95</th>
                  <th className="py-1.5 text-right font-medium">Cost</th>
                </tr>
              </thead>
              <tbody className="divide-border divide-y">
                {pipeline.stages.map((s) => (
                  <tr key={s.stage}>
                    <td className="py-1.5">{humanize(s.stage)}</td>
                    <td className="py-1.5 text-right">{s.runs}</td>
                    <td className="py-1.5 text-right">{s.failed_runs}</td>
                    <td className="py-1.5 text-right">{formatDuration(s.p50_ms)}</td>
                    <td className="py-1.5 text-right">{formatDuration(s.p95_ms)}</td>
                    <td className="py-1.5 text-right">{formatUsd(s.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="text-muted-foreground text-sm">No pipeline runs in this window.</p>
          )}
          <p className="text-muted-foreground mt-3 text-xs">
            Approval to EHR write: median{' '}
            {formatDuration(pipeline.writes.approval_to_written_p50_ms)}, p95{' '}
            {formatDuration(pipeline.writes.approval_to_written_p95_ms)} over{' '}
            {pipeline.writes.written} writes.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
