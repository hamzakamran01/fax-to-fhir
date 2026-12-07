import { ReviewWorkspace } from '@/components/review/review-workspace';
import { StaffHeader } from '@/components/staff-header';
import { SyntheticDataBanner } from '@/components/synthetic-data-banner';
import { ApiError, apiGet, type Me, requireSession } from '@/lib/auth/server';
import type { ReviewDetail } from '@/lib/review/types';

export const dynamic = 'force-dynamic';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function DocumentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const session = await requireSession(`/documents/${encodeURIComponent(id)}`);
  const me = await apiGet<Me>(session, '/v1/me');
  const shell = (body: React.ReactNode) => (
    <main className="mx-auto max-w-7xl p-6">
      <SyntheticDataBanner />
      <div className="mt-4">
        <StaffHeader me={me} displayName={session.displayName} />
      </div>
      <p className="mt-4 text-sm">
        <a href="/queue" className="underline">
          Back to the queue
        </a>
      </p>
      {body}
    </main>
  );
  if (!UUID.test(id)) return shell(<p className="mt-4 text-sm">That document does not exist.</p>);
  if (!me.permissions.includes('document:review')) {
    return shell(<p className="mt-4 text-sm">Your role does not include document review.</p>);
  }
  let detail: ReviewDetail;
  try {
    detail = await apiGet<ReviewDetail>(session, `/v1/documents/${id}`);
  } catch (error) {
    if (error instanceof ApiError) {
      return shell(
        <p className="mt-4 text-sm">
          {error.status === 404
            ? 'That document does not exist.'
            : `The document could not be loaded (${error.reason}).`}
        </p>,
      );
    }
    throw error;
  }
  let staff: string[] = [];
  if (me.permissions.includes('document:reassign')) {
    const list = await apiGet<{ items: Array<{ practitioner_id: string }> }>(session, '/v1/staff');
    staff = list.items.map((s) => s.practitioner_id);
  }
  return shell(
    <>
      <h1 className="mt-2 text-xl font-semibold">Document review</h1>
      <p className="text-muted-foreground text-xs">
        Received {new Date(detail.received_at).toUTCString()}, {detail.page_count ?? '?'} pages,{' '}
        {detail.source}
      </p>
      <ReviewWorkspace
        initial={detail}
        me={me.practitioner.replace(/^Practitioner\//, '')}
        permissions={me.permissions}
        staff={staff}
      />
    </>,
  );
}
