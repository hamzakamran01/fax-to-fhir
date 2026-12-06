import { SyntheticDataBanner } from '@/components/synthetic-data-banner';

export default function HomePage() {
  return (
    <main className="mx-auto max-w-3xl p-8">
      <SyntheticDataBanner />
      <h1 className="mt-6 text-2xl font-semibold">FaxToFHIR</h1>
      <p className="text-muted-foreground mt-2">
        Review queue, evidence viewer and ops dashboard arrive in Phase 3. This page is a
        placeholder.
      </p>
    </main>
  );
}
