import { RotateCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Callout } from '@/components/ui/callout';

/** A side panel whose data could not be fetched: what failed and a retry. */
export function PanelError({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <div className="p-4">
      <Callout
        tone="danger"
        title={`${what} could not be loaded`}
        action={
          <Button size="xs" onClick={onRetry}>
            <RotateCw aria-hidden /> Try again
          </Button>
        }
      >
        Check the connection. Nothing was changed.
      </Callout>
    </div>
  );
}
