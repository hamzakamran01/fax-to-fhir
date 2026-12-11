import { ShieldAlert } from 'lucide-react';
import type { Metadata } from 'next';
import { OpsDashboard, WindowPicker } from '@/components/ops/dashboard';
import { AppShell, PageHeader } from '@/components/shell/app-shell';
import { apiGet, type Me, requireSession } from '@/lib/auth/server';
import { type OperationsMetrics, parseWindow, type PipelineMetrics } from '@/lib/ops/metrics';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Operations dashboard' };

export default async function DashboardPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const days = parseWindow((await searchParams).days);
  const session = await requireSession(`/dashboard?days=${days}`);
  const me = await apiGet<Me>(session, '/v1/me');
  if (!me.permissions.includes('metrics:view')) {
    return (
      <AppShell session={session} me={me}>
        <div className="mx-auto flex max-w-md flex-col items-center gap-3 px-6 py-24 text-center">
          <ShieldAlert className="text-muted-foreground size-10" aria-hidden />
          <h1 className="text-lg font-semibold">No access to the operations dashboard</h1>
          <p className="text-muted-foreground text-sm">Supervisors and admins can see it.</p>
        </div>
      </AppShell>
    );
  }
  const [ops, pipeline] = await Promise.all([
    apiGet<OperationsMetrics>(session, `/v1/metrics/operations?days=${days}`),
    apiGet<PipelineMetrics>(session, `/v1/metrics/pipeline?days=${days}`),
  ]);
  return (
    <AppShell session={session} me={me}>
      <div className="mx-auto flex max-w-[1100px] flex-col gap-6 px-6 py-6 lg:px-8">
        <PageHeader
          title="Operations dashboard"
          description="Intake volume, turnaround, how much the pipeline drafts on its own, and what it costs. Counts only, synthetic data."
          actions={<WindowPicker days={days} />}
        />
        <OpsDashboard ops={ops} pipeline={pipeline} />
      </div>
    </AppShell>
  );
}
