import { ShieldAlert } from 'lucide-react';
import type { Metadata } from 'next';
import { type FailedWrite, WritesConsole } from '@/components/operations/writes-console';
import { AppShell, PageHeader, type WritesSummary } from '@/components/shell/app-shell';
import { apiGet, type Me, requireSession } from '@/lib/auth/server';
import { requestTime } from '@/lib/time';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Write operations' };

export default async function OperationsPage() {
  const session = await requireSession('/operations');
  const me = await apiGet<Me>(session, '/v1/me');
  if (!me.permissions.includes('queue:view')) {
    return (
      <AppShell session={session} me={me}>
        <div className="mx-auto flex max-w-md flex-col items-center gap-3 px-6 py-24 text-center">
          <ShieldAlert className="text-muted-foreground size-10" aria-hidden />
          <h1 className="text-lg font-semibold">No access to write operations</h1>
        </div>
      </AppShell>
    );
  }
  const canOperate = me.permissions.includes('writes:pause');
  const [writes, failed] = await Promise.all([
    apiGet<WritesSummary>(session, '/v1/writes'),
    canOperate
      ? apiGet<{ items: FailedWrite[] }>(session, '/v1/writes/failed').then((r) => r.items)
      : Promise.resolve(null),
  ]);
  return (
    <AppShell session={session} me={me}>
      <div className="mx-auto flex max-w-[1100px] flex-col gap-6 px-6 py-6 lg:px-8">
        <PageHeader
          title="Write operations"
          description="The outbox between human approval and the EHR: kill switch, throughput and failures."
        />
        <WritesConsole
          paused={writes.paused}
          counts={writes.counts}
          failed={failed}
          canOperate={canOperate}
          now={requestTime()}
        />
      </div>
    </AppShell>
  );
}
