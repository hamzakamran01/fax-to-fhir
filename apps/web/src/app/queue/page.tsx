import { QueueTable } from '@/components/queue-table';
import { WritesControl } from '@/components/review/writes-control';
import { StaffHeader } from '@/components/staff-header';
import { SyntheticDataBanner } from '@/components/synthetic-data-banner';
import { ApiError, apiGet, type Me, requireSession } from '@/lib/auth/server';
import { PAGE_SIZE, queueQuery, type QueuePage } from '@/lib/queue/types';
import { requestTime } from '@/lib/time';

export const dynamic = 'force-dynamic';

type Params = Record<string, string | string[] | undefined>;

const FILTERS: Array<{ name: string; legend: string; options: Array<[string, string]> }> = [
  {
    name: 'state',
    legend: 'Status',
    options: [
      ['NEEDS_ATTENTION', 'Needs attention'],
      ['READY_FOR_REVIEW', 'Ready for review'],
    ],
  },
  {
    name: 'priority',
    legend: 'Priority',
    options: [
      ['stat', 'STAT'],
      ['urgent', 'Urgent'],
      ['routine', 'Routine'],
    ],
  },
  {
    name: 'sla',
    legend: 'SLA',
    options: [
      ['overdue', 'Overdue'],
      ['due_soon', 'Due within 1 h'],
      ['on_track', 'On track'],
    ],
  },
];

function selected(params: Params, name: string): string[] {
  const raw = params[name];
  return Array.isArray(raw) ? raw : raw ? [raw] : [];
}

function pageHref(params: Params, page: number): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (key === 'page' || value === undefined) continue;
    for (const v of Array.isArray(value) ? value : [value]) query.append(key, v);
  }
  query.set('page', String(page));
  return `/queue?${query.toString()}`;
}

export default async function QueuePageView({ searchParams }: { searchParams: Promise<Params> }) {
  const params = await searchParams;
  const session = await requireSession('/queue');
  const me = await apiGet<Me>(session, '/v1/me');
  if (!me.permissions.includes('queue:view')) {
    return (
      <main className="mx-auto max-w-5xl p-8">
        <SyntheticDataBanner />
        <div className="mt-6">
          <StaffHeader me={me} displayName={session.displayName} />
        </div>
        <p className="mt-6 text-sm">Your role does not include the review queue.</p>
      </main>
    );
  }
  let page: QueuePage;
  try {
    page = await apiGet<QueuePage>(session, `/v1/queue?${queueQuery(params).toString()}`);
  } catch (error) {
    if (error instanceof ApiError) {
      return <p className="p-8 text-sm">The queue could not be loaded ({error.reason}).</p>;
    }
    throw error;
  }
  const writes = await apiGet<{ paused: boolean; counts: Record<string, number> }>(
    session,
    '/v1/writes',
  );
  const renderedAt = requestTime();
  const current = Math.floor(page.offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(page.total / PAGE_SIZE));
  const assigned = selected(params, 'assigned')[0] ?? 'any';

  return (
    <main className="mx-auto max-w-6xl p-8">
      <SyntheticDataBanner />
      <div className="mt-6">
        <StaffHeader me={me} displayName={session.displayName} />
      </div>
      <WritesControl
        initialPaused={writes.paused}
        counts={writes.counts}
        canPause={me.permissions.includes('writes:pause')}
      />
      <div className="mt-6 flex items-baseline justify-between">
        <h1 className="text-xl font-semibold">Review queue</h1>
        <p className="text-muted-foreground text-sm">
          {page.counts.NEEDS_ATTENTION} need attention, {page.counts.READY_FOR_REVIEW} ready for
          review. Press ? for shortcuts.
        </p>
      </div>
      <form
        method="get"
        action="/queue"
        className="border-border mt-4 flex flex-wrap items-end gap-6 rounded-lg border p-3 text-sm"
      >
        {FILTERS.map((filter) => (
          <fieldset key={filter.name} className="flex gap-3">
            <legend className="mb-1 font-medium">{filter.legend}</legend>
            {filter.options.map(([value, label]) => (
              <label key={value} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  name={filter.name}
                  value={value}
                  defaultChecked={selected(params, filter.name).includes(value)}
                />
                {label}
              </label>
            ))}
          </fieldset>
        ))}
        <label className="flex flex-col gap-1">
          <span className="font-medium">Assigned</span>
          <select
            name="assigned"
            defaultValue={assigned}
            className="border-border rounded border px-2 py-1"
          >
            <option value="any">Anyone</option>
            <option value="me">Me</option>
            <option value="unassigned">Unassigned</option>
          </select>
        </label>
        <button type="submit" className="bg-primary text-primary-foreground rounded-lg px-3 py-1">
          Apply
        </button>
        <a href="/queue" className="underline">
          Clear
        </a>
      </form>
      <QueueTable
        items={page.items}
        me={me.practitioner.replace(/^Practitioner\//, '')}
        canClaim={me.permissions.includes('document:review')}
        now={renderedAt}
      />
      <nav aria-label="Queue pages" className="mt-4 flex items-center gap-3 text-sm">
        {current > 1 ? (
          <a href={pageHref(params, current - 1)} className="underline">
            Previous
          </a>
        ) : null}
        <span>
          Page {current} of {pages} ({page.total} documents)
        </span>
        {current < pages ? (
          <a href={pageHref(params, current + 1)} className="underline">
            Next
          </a>
        ) : null}
      </nav>
    </main>
  );
}
