import { redirect } from 'next/navigation';
import { StaffHeader } from '@/components/staff-header';
import { SyntheticDataBanner } from '@/components/synthetic-data-banner';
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
        <main className="mx-auto max-w-3xl p-8">
          <SyntheticDataBanner />
          <h1 className="mt-6 text-xl font-semibold">No role assigned</h1>
          <p className="text-muted-foreground mt-2 text-sm">
            You are signed in, but no FaxToFHIR role is assigned to your account yet. Ask an admin
            to grant one.
          </p>
          <form action="/auth/logout" method="post" className="mt-4">
            <button type="submit" className="border-border rounded-lg border px-3 py-1 text-sm">
              Sign out
            </button>
          </form>
        </main>
      );
    }
    throw error;
  }
  if (me.permissions.includes('queue:view')) redirect('/queue');
  return (
    <main className="mx-auto max-w-5xl p-8">
      <SyntheticDataBanner />
      <div className="mt-6">
        <StaffHeader me={me} displayName={session.displayName} />
      </div>
      <p className="text-muted-foreground mt-6 text-sm">
        Admin tools (configuration and staff) arrive in a later task.
      </p>
    </main>
  );
}
