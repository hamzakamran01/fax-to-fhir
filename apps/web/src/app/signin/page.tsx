import { SyntheticDataBanner } from '@/components/synthetic-data-banner';

export const dynamic = 'force-dynamic';

const MESSAGES: Record<string, string> = {
  state: 'The sign-in link expired or was opened in another browser. Please try again.',
  denied: 'Sign-in was cancelled.',
  exchange: 'Sign-in could not be completed. Please try again.',
};

export default async function SignInPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; signedOut?: string; returnTo?: string }>;
}) {
  const params = await searchParams;
  const message = params.error ? (MESSAGES[params.error] ?? MESSAGES.exchange) : null;
  const returnTo = params.returnTo ? `?returnTo=${encodeURIComponent(params.returnTo)}` : '';
  return (
    <main className="mx-auto max-w-md p-8">
      <SyntheticDataBanner />
      <h1 className="mt-8 text-2xl font-semibold">FaxToFHIR staff sign-in</h1>
      <p className="text-muted-foreground mt-2 text-sm">
        Coordinators, supervisors and admins sign in with their clinic EHR account (Medplum).
      </p>
      {params.signedOut ? (
        <p role="status" className="mt-4 text-sm">
          You are signed out.
        </p>
      ) : null}
      {message ? (
        <p
          role="alert"
          className="mt-4 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm"
        >
          {message}
        </p>
      ) : null}
      <a
        href={`/auth/login${returnTo}`}
        className="bg-primary text-primary-foreground mt-6 inline-block rounded-lg px-4 py-2 text-sm font-medium"
      >
        Sign in
      </a>
    </main>
  );
}
