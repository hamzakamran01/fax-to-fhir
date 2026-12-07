import type { Me } from '@/lib/auth/server';

const ROLE_LABELS: Record<Me['role'], string> = {
  coordinator: 'Coordinator',
  supervisor: 'Supervisor',
  admin: 'Admin',
};

/** Who is signed in, their role, and a sign-out button (same-origin POST). */
export function StaffHeader({ me, displayName }: { me: Me; displayName: string }) {
  return (
    <header className="border-border flex items-center justify-between border-b pb-4">
      <span className="font-semibold">FaxToFHIR</span>
      <div className="flex items-center gap-3 text-sm">
        <span>
          {displayName || me.practitioner}{' '}
          <span className="bg-muted rounded px-2 py-0.5 text-xs">{ROLE_LABELS[me.role]}</span>
        </span>
        <form action="/auth/logout" method="post">
          <button type="submit" className="border-border rounded-lg border px-3 py-1">
            Sign out
          </button>
        </form>
      </div>
    </header>
  );
}
