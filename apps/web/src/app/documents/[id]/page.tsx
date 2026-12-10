import { FileQuestion, ShieldAlert } from 'lucide-react';
import type { Metadata } from 'next';
import Link from 'next/link';
import type { ReactNode } from 'react';
import { ReviewWorkspace } from '@/components/review/review-workspace';
import { AppShell } from '@/components/shell/app-shell';
import { shortId } from '@/lib/ui/format';
import { Button } from '@/components/ui/button';
import { ApiError, apiGet, type Me, requireSession } from '@/lib/auth/server';
import type { ReviewDetail } from '@/lib/review/types';
import { requestTime } from '@/lib/time';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Document review' };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function Notice({
  icon,
  title,
  children,
}: {
  icon: ReactNode;
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 px-6 py-24 text-center">
      <span className="text-muted-foreground [&_svg]:size-10">{icon}</span>
      <h1 className="text-lg font-semibold">{title}</h1>
      <p className="text-muted-foreground text-sm">{children}</p>
      <Button variant="outline" asChild>
        <Link href="/queue">Back to the queue</Link>
      </Button>
    </div>
  );
}

export default async function DocumentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const session = await requireSession(`/documents/${encodeURIComponent(id)}`);
  const me = await apiGet<Me>(session, '/v1/me');
  if (!me.permissions.includes('document:review')) {
    return (
      <AppShell session={session} me={me}>
        <Notice icon={<ShieldAlert aria-hidden />} title="No access to document review">
          Your role does not include reviewing referrals.
        </Notice>
      </AppShell>
    );
  }
  let detail: ReviewDetail | null = null;
  let problem: string | null = null;
  if (UUID.test(id)) {
    try {
      detail = await apiGet<ReviewDetail>(session, `/v1/documents/${id}`);
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      problem = error.status === 404 ? null : error.reason;
    }
  }
  if (!detail) {
    return (
      <AppShell session={session} me={me}>
        <Notice
          icon={<FileQuestion aria-hidden />}
          title={problem ? 'The document could not be loaded' : 'Document not found'}
        >
          {problem
            ? `The server answered: ${problem}. Try again in a moment.`
            : 'It may have been removed, or the link is wrong.'}
        </Notice>
      </AppShell>
    );
  }
  let staff: string[] = [];
  if (me.permissions.includes('document:reassign')) {
    const list = await apiGet<{ items: Array<{ practitioner_id: string }> }>(
      session,
      '/v1/staff',
    ).catch(() => ({ items: [] }));
    staff = list.items.map((s) => s.practitioner_id);
  }
  return (
    <AppShell
      session={session}
      me={me}
      fullHeight
      documentLabel={`Fax #${shortId(detail.document_id)}`}
    >
      <ReviewWorkspace
        initial={detail}
        me={me.practitioner.replace(/^Practitioner\//, '')}
        permissions={me.permissions}
        staff={staff}
        now={requestTime()}
      />
    </AppShell>
  );
}
