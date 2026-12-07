import {
  CircleAlert,
  CircleCheck,
  FileStack,
  FileSearch,
  LogIn,
  ScrollText,
  ShieldCheck,
  UserCheck,
} from 'lucide-react';
import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { SyntheticDataBanner } from '@/components/synthetic-data-banner';
import { Button } from '@/components/ui/button';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Sign in' };

const MESSAGES: Record<string, string> = {
  state: 'The sign-in link expired or was opened in another browser. Please try again.',
  denied: 'Sign-in was cancelled.',
  exchange: 'Sign-in could not be completed. Please try again.',
};

function Point({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="bg-nav-active text-nav-foreground flex size-9 shrink-0 items-center justify-center rounded-lg [&_svg]:size-[18px]">
        {icon}
      </span>
      <span>
        <span className="text-nav-foreground block text-sm font-semibold">{title}</span>
        <span className="text-nav-muted block text-sm">{children}</span>
      </span>
    </li>
  );
}

export default async function SignInPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; signedOut?: string; returnTo?: string }>;
}) {
  const params = await searchParams;
  const message = params.error ? (MESSAGES[params.error] ?? MESSAGES.exchange) : null;
  const returnTo = params.returnTo ? `?returnTo=${encodeURIComponent(params.returnTo)}` : '';
  return (
    <div className="flex min-h-dvh flex-col">
      <SyntheticDataBanner />
      <div className="grid flex-1 lg:grid-cols-[1.1fr_1fr]">
        <section
          aria-label="About FaxToFHIR"
          className="bg-nav relative hidden flex-col justify-between overflow-hidden p-12 lg:flex"
        >
          <div
            aria-hidden
            className="pointer-events-none absolute -top-32 -right-32 size-[28rem] rounded-full opacity-40 blur-3xl"
            style={{ background: 'radial-gradient(circle, var(--primary), transparent 65%)' }}
          />
          <div className="relative flex items-center gap-3">
            <span className="bg-primary text-primary-foreground flex size-10 items-center justify-center rounded-xl">
              <FileStack className="size-5" aria-hidden />
            </span>
            <span>
              <span className="text-nav-foreground block text-base font-semibold">FaxToFHIR</span>
              <span className="text-nav-muted block text-xs">Referral intake</span>
            </span>
          </div>
          <div className="relative max-w-lg">
            <h2 className="text-nav-foreground text-3xl leading-tight font-semibold tracking-tight">
              Faxed referrals to verified EHR records, with a human on every decision.
            </h2>
            <ul className="mt-10 flex flex-col gap-6">
              <Point icon={<FileSearch aria-hidden />} title="Every value shows its evidence">
                Click any field to see exactly where it was read on the fax.
              </Point>
              <Point icon={<UserCheck aria-hidden />} title="Nothing is written without approval">
                Model output never writes to the EHR. Only a reviewer can approve.
              </Point>
              <Point icon={<ScrollText aria-hidden />} title="Provenance and audit on every write">
                Each record names the pipeline and the approver, in a tamper-evident trail.
              </Point>
            </ul>
          </div>
          <p className="text-nav-muted relative flex items-center gap-2 text-xs">
            <ShieldCheck className="size-4" aria-hidden />
            HIPAA-aware architecture, running on synthetic data only.
          </p>
        </section>
        <main className="flex items-center justify-center p-6 sm:p-12">
          <div className="w-full max-w-sm">
            <div className="mb-8 flex items-center gap-2.5 lg:hidden">
              <span className="bg-primary text-primary-foreground flex size-9 items-center justify-center rounded-lg">
                <FileStack className="size-5" aria-hidden />
              </span>
              <span className="text-base font-semibold">FaxToFHIR</span>
            </div>
            <h1 className="text-2xl font-semibold tracking-tight">Sign in to review</h1>
            <p className="text-muted-foreground mt-2 text-sm">
              Coordinators, supervisors and administrators sign in with their clinic EHR account
              (Medplum).
            </p>
            {params.signedOut ? (
              <p
                role="status"
                className="bg-success-subtle text-success-foreground mt-6 flex items-center gap-2 rounded-md px-3 py-2 text-sm"
              >
                <CircleCheck className="size-4 shrink-0" aria-hidden /> You are signed out.
              </p>
            ) : null}
            {message ? (
              <p
                role="alert"
                className="bg-danger-subtle text-danger-foreground mt-6 flex items-start gap-2 rounded-md px-3 py-2 text-sm"
              >
                <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> {message}
              </p>
            ) : null}
            <Button variant="primary" size="lg" className="mt-8 w-full" asChild>
              <a href={`/auth/login${returnTo}`}>
                <LogIn aria-hidden /> Continue with Medplum
              </a>
            </Button>
            <p className="text-subtle-foreground mt-6 text-xs leading-relaxed">
              You will be sent to the EHR sign-in page and returned here. Sessions end after 12
              hours. Access is limited to your role and every action is audited.
            </p>
          </div>
        </main>
      </div>
    </div>
  );
}
