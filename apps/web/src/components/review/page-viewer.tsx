'use client';

import { useEffect, useRef } from 'react';
import type { ReviewDetail } from '@/lib/review/types';
import { FIELD_LABELS } from '@/lib/review/types';
import { cn } from '@/lib/utils';

import type { PageBox } from '@/lib/review/workspace';
/** One page image with evidence boxes drawn in normalized (0..1) coordinates. */
export function PageViewer({
  detail,
  page,
  onPage,
  boxes,
  activeKey,
  onSelect,
}: {
  detail: ReviewDetail;
  page: number;
  onPage: (page: number) => void;
  boxes: PageBox[];
  activeKey: string | null;
  onSelect: (path: string) => void;
}) {
  const active = useRef<SVGRectElement | null>(null);
  useEffect(() => {
    active.current?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }, [activeKey, page]);
  const info = detail.pages.find((p) => p.page_no === page);

  return (
    <section aria-label="Fax pages" className="flex min-w-0 flex-col gap-2">
      <div role="tablist" aria-label="Pages" className="flex flex-wrap gap-1">
        {detail.pages.map((p) => (
          <button
            key={p.page_no}
            role="tab"
            type="button"
            aria-selected={p.page_no === page}
            onClick={() => onPage(p.page_no)}
            className={cn(
              'border-border rounded border px-2 py-0.5 text-xs',
              p.page_no === page && 'bg-primary text-primary-foreground',
            )}
          >
            Page {p.page_no}
            {p.needs_refax ? ' (poor quality)' : ''}
          </button>
        ))}
      </div>
      <p className="text-muted-foreground text-xs">
        {info?.doc_type ? info.doc_type.replaceAll('_', ' ') : 'Unclassified page'}
        {info?.segment_no ? `, referral ${info.segment_no}` : ''}
      </p>
      <div className="border-border relative max-h-[78vh] overflow-auto rounded-lg border">
        <div className="relative">
          {/* eslint-disable-next-line @next/next/no-img-element -- authenticated, uncached page image */}
          <img
            src={`/api/v1/documents/${detail.document_id}/pages/${page}/image`}
            alt={`Fax page ${page}`}
            className="block w-full select-none"
            draggable={false}
          />
          <svg
            className="absolute inset-0 h-full w-full"
            viewBox="0 0 1 1"
            preserveAspectRatio="none"
            aria-label="Evidence boxes"
            role="group"
          >
            {boxes.map((b) => {
              const [x0, y0, x1, y1] = b.box.bbox;
              const isActive = b.key === activeKey;
              return (
                <rect
                  key={b.key}
                  ref={isActive ? active : undefined}
                  x={x0}
                  y={y0}
                  width={Math.max(0.002, x1 - x0)}
                  height={Math.max(0.002, y1 - y0)}
                  vectorEffect="non-scaling-stroke"
                  strokeWidth={isActive ? 3 : 1.5}
                  className={cn(
                    'cursor-pointer',
                    isActive
                      ? 'fill-blue-500/20 stroke-blue-700'
                      : b.highlight
                        ? 'fill-amber-400/20 stroke-amber-600'
                        : 'fill-transparent stroke-emerald-600/70',
                  )}
                  onClick={() => onSelect(b.path)}
                >
                  <title>{FIELD_LABELS[b.path] ?? b.path}</title>
                </rect>
              );
            })}
          </svg>
        </div>
      </div>
    </section>
  );
}
