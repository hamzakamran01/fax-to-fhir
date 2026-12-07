'use client';

import { Badge } from '@/components/ui/badge';
import type { ReviewDetail } from '@/lib/review/types';
import { humanize, shortDateTime } from '@/lib/ui/format';

/** Document facts and page list (the third tab of the side panel). */
export function DocumentPanel({
  detail,
  me,
  onPage,
}: {
  detail: ReviewDetail;
  me: string;
  onPage: (page: number) => void;
}) {
  return (
    <div className="p-4">
      <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-2 text-sm">
        <dt className="text-muted-foreground">Received</dt>
        <dd>{shortDateTime(detail.received_at)}</dd>
        <dt className="text-muted-foreground">Source</dt>
        <dd className="capitalize">{detail.source}</dd>
        <dt className="text-muted-foreground">SLA due</dt>
        <dd>{detail.sla_due_at ? shortDateTime(detail.sla_due_at) : 'None'}</dd>
        <dt className="text-muted-foreground">Document id</dt>
        <dd className="font-mono text-xs break-all">{detail.document_id}</dd>
        {detail.reviewed_by ? (
          <>
            <dt className="text-muted-foreground">Decided by</dt>
            <dd className="font-mono text-xs">
              {detail.reviewed_by === me ? 'You' : detail.reviewed_by}
            </dd>
          </>
        ) : null}
        {detail.write ? (
          <>
            <dt className="text-muted-foreground">Approval key</dt>
            <dd className="font-mono text-xs break-all">{detail.write.idempotency_key}</dd>
          </>
        ) : null}
      </dl>
      <h3 className="mt-6 mb-2 text-sm font-semibold">Pages</h3>
      <ul className="border-border divide-border divide-y rounded-lg border">
        {detail.pages.map((p) => (
          <li key={p.page_no}>
            <button
              type="button"
              onClick={() => onPage(p.page_no)}
              className="hover:bg-surface-muted flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm"
            >
              <span>
                Page {p.page_no} · {p.doc_type ? humanize(p.doc_type) : 'Unclassified'}
                {p.segment_no ? (
                  <span className="text-muted-foreground"> · referral {p.segment_no}</span>
                ) : null}
              </span>
              {p.needs_refax ? (
                <Badge tone="warning">Poor quality</Badge>
              ) : p.quality_score !== null ? (
                <span className="text-muted-foreground text-xs tabular-nums">
                  {Math.round(p.quality_score * 100)}% quality
                </span>
              ) : null}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
