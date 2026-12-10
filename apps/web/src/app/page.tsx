import { Settings2 } from 'lucide-react';
import Link from 'next/link';
import { redirect } from 'next/navigation';
import { AppShell } from '@/components/shell/app-shell';
import { StatusPage } from '@/components/status-page';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';
import { ApiError, apiGet, type Me, requireSession } from '@/lib/auth/server';

export const dynamic = 'force-dynamic';

export default async function HomePage() {
  const session = await requireSession('/');
  let me: Me;
  try {
    me = await apiGet<Me>(session, '/v1/me');
  } catch (error) {
    if (error instanceof ApiError && error.status === 403) {
      return (
        <StatusPage
          title="No role assigned yet"
          actions={
            <form action="/auth/logout" method="post">
              <Button type="submit" variant="outline">
                Sign out
              </Button>
            </form>
          }
        >
          You are signed in, but no FaxToFHIR role is assigned to your account. Ask an administrator
          to grant one, then sign in again.
        </StatusPage>
      );
    }
    throw error;
  }
  if (me.permissions.includes('queue:view')) redirect('/queue');
  return (
    <AppShell session={session} me={me}>
      <EmptyState
        className="py-24"
        icon={<Settings2 />}
        title={<span className="text-lg">Administration</span>}
        action={
          <>
            {me.permissions.includes('metrics:view') ? (
              <Button variant="primary" asChild>
                <Link href="/dashboard">Open the dashboard</Link>
              </Button>
            ) : null}
            <Button asChild>
              <Link href="/design">Design system</Link>
            </Button>
          </>
        }
      >
        Staff roles are managed with <code className="font-mono text-xs">just staff</code> (see the
        runbook). In-app configuration is not part of this release.
      </EmptyState>
    </AppShell>
  );
}
