import Link from 'next/link';
import { StatusPage } from '@/components/status-page';
import { Button } from '@/components/ui/button';

export default function NotFound() {
  return (
    <StatusPage
      code="404"
      title="This page does not exist"
      actions={
        <Button variant="primary" asChild>
          <Link href="/queue">Go to the review queue</Link>
        </Button>
      }
    >
      The link may be out of date or mistyped. Check the address, or start again from the review
      queue.
    </StatusPage>
  );
}
