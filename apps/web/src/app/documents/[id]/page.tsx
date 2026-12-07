import { SyntheticDataBanner } from '@/components/synthetic-data-banner';
import { requireSession } from '@/lib/auth/server';

export const dynamic = 'force-dynamic';

export default async function DocumentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireSession(`/documents/${encodeURIComponent(id)}`);
  return (
    <main className="mx-auto max-w-5xl p-8">
      <SyntheticDataBanner />
      <p className="mt-6 text-sm">
        <a href="/queue" className="underline">
          Back to the queue
        </a>
      </p>
      <h1 className="mt-4 text-xl font-semibold">Document review</h1>
      <p className="text-muted-foreground mt-2 text-sm">
        The evidence viewer arrives with task 3.3.
      </p>
    </main>
  );
}
