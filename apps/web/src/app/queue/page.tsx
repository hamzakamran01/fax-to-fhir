import { ChevronLeft, ChevronRight, ShieldAlert } from 'lucide-react';
import type { Metadata } from 'next';
import Link from 'next/link';
import { FilterBar } from '@/components/queue/filter-bar';
import { WorkloadTiles } from '@/components/queue/workload-tiles';
import { QueueTable } from '@/components/queue-table';
import { AppShell, PageHeader } from '@/components/shell/app-shell';
import { Button } from '@/components/ui/button';
import { Callout } from '@/components/ui/callout';
import { EmptyState } from '@/components/ui/empty-state';
import { ApiError, apiGet, type Me, requireSession } from '@/lib/auth/server';
import { activeFilterCount, pageHref, type Params, values } from '@/lib/queue/filters';
import { PAGE_SIZE, queueQuery, type QueuePage } from '@/lib/queue/types';
import { requestTime } from '@/lib/time';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Review queue' };

function activeTile(params: Params): string | null {
  if (activeFilterCount(params) !== 1) return null;
  for (const key of ['sla', 'state', 'assigned']) {
    const v = values(params, key);
    if (v.length === 1) return `${key}=${v[0]}`;
  }
  return null;
}

export default async function QueuePageView({ searchParams }: { searchParams: Promise<Params> }) {
  const params = await searchParams;
  const session = await requireSession('/queue');
  const me = await apiGet<Me>(session, '/v1/me');
  if (!me.permissions.includes('queue:view')) {
    return (
      <AppShell session={session} me={me}>
        <EmptyState
          className="py-24"
          icon={<ShieldAlert />}
          title={<span className="text-lg">No access to the review queue</span>}
        >
          Your role does not include reviewing referrals. Ask a supervisor if you need access.
        </EmptyState>
      </AppShell>
    );
  }
  let page: QueuePage;
  try {
    page = await apiGet<QueuePage>(session, `/v1/queue?${queueQuery(params).toString()}`);
  } catch (error) {
    if (error instanceof ApiError) {
      return (
        <AppShell session={session} me={me}>
          <div className="mx-auto max-w-xl p-8">
            <Callout tone="danger" title="The queue could not be loaded">
              Try again in a moment. Reference: {error.reason}.
            </Callout>
          </div>
        </AppShell>
      );
    }
    throw error;
  }
  const renderedAt = requestTime();
  const current = Math.floor(page.offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(page.total / PAGE_SIZE));
  const filtered = activeFilterCount(params) > 0;

  return (
    <AppShell session={session} me={me}>
      <div className="mx-auto flex max-w-[1400px] flex-col gap-6 px-6 py-6 lg:px-8">
        <PageHeader
          title="Review queue"
          description="Faxed referrals waiting for a human decision. Nothing is written to the EHR until you approve it."
        />
        <WorkloadTiles counts={page.counts} summary={page.summary} active={activeTile(params)} />
        <FilterBar params={params} counts={page.counts} total={page.total} />
        <QueueTable
          items={page.items}
          me={me.practitioner.replace(/^Practitioner\//, '')}
          canClaim={me.permissions.includes('document:review')}
          now={renderedAt}
          emptyHint={
            filtered
              ? 'No documents match these filters. Clear a filter to see more.'
              : 'The queue is clear. New referrals appear here as soon as they are processed.'
          }
        />
        {pages > 1 ? (
          <nav aria-label="Queue pages" className="flex items-center justify-between text-sm">
            <span className="text-muted-foreground">
              Page {current} of {pages} · {page.total} documents
            </span>
            <div className="flex gap-2">
              <Button size="sm" variant="outline" asChild={current > 1} disabled={current <= 1}>
                {current > 1 ? (
                  <Link href={pageHref(params, current - 1)}>
                    <ChevronLeft aria-hidden /> Previous
                  </Link>
                ) : (
                  <>
                    <ChevronLeft aria-hidden /> Previous
                  </>
                )}
              </Button>
              <Button
                size="sm"
                variant="outline"
                asChild={current < pages}
                disabled={current >= pages}
              >
                {current < pages ? (
                  <Link href={pageHref(params, current + 1)}>
                    Next <ChevronRight aria-hidden />
                  </Link>
                ) : (
                  <>
                    Next <ChevronRight aria-hidden />
                  </>
                )}
              </Button>
            </div>
          </nav>
        ) : null}
      </div>
    </AppShell>
  );
}
