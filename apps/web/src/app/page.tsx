import { ShieldQuestion } from 'lucide-react';
import { redirect } from 'next/navigation';
import { AppShell } from '@/components/shell/app-shell';
import { SyntheticDataBanner } from '@/components/synthetic-data-banner';
import { Button } from '@/components/ui/button';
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
        <div className="flex min-h-dvh flex-col">
          <SyntheticDataBanner />
          <main className="mx-auto flex max-w-md flex-1 flex-col items-center justify-center gap-3 px-6 text-center">
            <ShieldQuestion className="text-muted-foreground size-10" aria-hidden />
            <h1 className="text-lg font-semibold">No role assigned yet</h1>
            <p className="text-muted-foreground text-sm">
              You are signed in, but no FaxToFHIR role is assigned to your account. Ask an
              administrator to grant one, then sign in again.
            </p>
            <form action="/auth/logout" method="post" className="mt-2">
              <Button type="submit" variant="outline">
                Sign out
              </Button>
            </form>
          </main>
        </div>
      );
    }
    throw error;
  }
  if (me.permissions.includes('queue:view')) redirect('/queue');
  return (
    <AppShell session={session} me={me}>
      <div className="mx-auto max-w-md px-6 py-24 text-center">
        <h1 className="text-lg font-semibold">Administration</h1>
        <p className="text-muted-foreground mt-2 text-sm">
          Configuration and staff tools arrive in a later task.
        </p>
      </div>
    </AppShell>
  );
}
