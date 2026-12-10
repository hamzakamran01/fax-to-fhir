'use client';

import Link from 'next/link';
import { StatusPage } from '@/components/status-page';
import { Button } from '@/components/ui/button';

/** Last-resort boundary. Shows the digest (an opaque id) so support can find the server log. */
export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <StatusPage
      code="ERROR"
      title="Something went wrong"
      actions={
        <>
          <Button variant="primary" onClick={reset}>
            Try again
          </Button>
          <Button asChild>
            <Link href="/queue">Back to the queue</Link>
          </Button>
        </>
      }
    >
      <p>
        Trying again is safe: an approval is either recorded on the server or not made at all, and
        EHR writes are never sent twice.
      </p>
      {error.digest ? <p className="mt-2 font-mono text-xs">Reference {error.digest}</p> : null}
    </StatusPage>
  );
}
