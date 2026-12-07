'use client';

import {
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  ImageOff,
  Maximize2,
  PanelLeft,
  TriangleAlert,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Kbd } from '@/components/ui/kbd';
import { Tooltip } from '@/components/ui/tooltip';
import { FIELD_LABELS, type ReviewDetail } from '@/lib/review/types';
import type { PageBox } from '@/lib/review/workspace';
import { humanize } from '@/lib/ui/format';
import { cn } from '@/lib/utils';

export const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5];

export function zoomStep(current: number, direction: 1 | -1): number {
  const index = ZOOM_STEPS.findIndex((z) => z >= current - 1e-6);
  const at = index === -1 ? ZOOM_STEPS.length - 1 : index;
  const next = Math.min(ZOOM_STEPS.length - 1, Math.max(0, at + direction));
  return ZOOM_STEPS[next]!;
}

function pageImage(documentId: string, page: number): string {
  return `/api/v1/documents/${documentId}/pages/${page}/image`;
}

/** Fax pages with evidence boxes (normalized 0..1 coordinates) over the stored page image. */
export function DocumentViewer({
  detail,
  page,
  onPage,
  boxes,
  activePath,
  activeLabel,
  onSelect,
  zoom,
  onZoom,
}: {
  detail: ReviewDetail;
  page: number;
  onPage: (page: number) => void;
  boxes: PageBox[];
  activePath: string | null;
  activeLabel: string | null;
  onSelect: (path: string) => void;
  zoom: number;
  onZoom: (zoom: number) => void;
}) {
  const [showBoxes, setShowBoxes] = useState(true);
  const [thumbs, setThumbs] = useState(true);
  const [failed, setFailed] = useState<Record<number, boolean>>({});
  const activeRef = useRef<HTMLButtonElement | null>(null);
  const pages = detail.pages;
  const index = pages.findIndex((p) => p.page_no === page);
  const info = pages[index];
  const active = boxes.find((b) => b.path === activePath);

  useEffect(() => {
    activeRef.current?.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
  }, [activePath, page, zoom]);

  return (
    <section aria-label="Fax document" className="bg-surface-sunken flex h-full min-w-0 flex-col">
      <div
        role="toolbar"
        aria-label="Document tools"
        className="bg-surface border-border flex h-11 shrink-0 items-center gap-1 border-b px-2"
      >
        <Tooltip content={thumbs ? 'Hide page thumbnails' : 'Show page thumbnails'}>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-pressed={thumbs}
            aria-label="Page thumbnails"
            onClick={() => setThumbs((t) => !t)}
          >
            <PanelLeft />
          </Button>
        </Tooltip>
        <span className="bg-border mx-1 h-5 w-px" aria-hidden />
        <Tooltip
          content={
            <>
              Previous page <Kbd>[</Kbd>
            </>
          }
        >
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Previous page"
            disabled={index <= 0}
            onClick={() => onPage(pages[index - 1]!.page_no)}
          >
            <ChevronLeft />
          </Button>
        </Tooltip>
        <span className="min-w-20 text-center text-xs font-medium tabular-nums" aria-live="polite">
          Page {page} of {pages.length}
        </span>
        <Tooltip
          content={
            <>
              Next page <Kbd>]</Kbd>
            </>
          }
        >
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Next page"
            disabled={index < 0 || index >= pages.length - 1}
            onClick={() => onPage(pages[index + 1]!.page_no)}
          >
            <ChevronRight />
          </Button>
        </Tooltip>
        <span className="bg-border mx-1 h-5 w-px" aria-hidden />
        <Tooltip
          content={
            <>
              Zoom out <Kbd>-</Kbd>
            </>
          }
        >
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Zoom out"
            onClick={() => onZoom(zoomStep(zoom, -1))}
            disabled={zoom <= ZOOM_STEPS[0]!}
          >
            <ZoomOut />
          </Button>
        </Tooltip>
        <span className="min-w-11 text-center font-mono text-xs tabular-nums">
          {Math.round(zoom * 100)}%
        </span>
        <Tooltip
          content={
            <>
              Zoom in <Kbd>+</Kbd>
            </>
          }
        >
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Zoom in"
            onClick={() => onZoom(zoomStep(zoom, 1))}
            disabled={zoom >= ZOOM_STEPS.at(-1)!}
          >
            <ZoomIn />
          </Button>
        </Tooltip>
        <Tooltip
          content={
            <>
              Fit to width <Kbd>0</Kbd>
            </>
          }
        >
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Fit to width"
            onClick={() => onZoom(1)}
          >
            <Maximize2 />
          </Button>
        </Tooltip>
        <span className="bg-border mx-1 h-5 w-px" aria-hidden />
        <Button
          variant="ghost"
          size="sm"
          aria-pressed={showBoxes}
          onClick={() => setShowBoxes((s) => !s)}
        >
          {showBoxes ? <Eye /> : <EyeOff />}
          <span className="hidden xl:inline">Evidence</span>
        </Button>
        <div
          className="text-muted-foreground ml-auto hidden items-center gap-3 pr-1 text-[11px] 2xl:flex"
          aria-label="Legend"
        >
          <span className="inline-flex items-center gap-1">
            <span
              className="border-evidence-active bg-evidence-active/15 size-3 rounded-sm border-2"
              aria-hidden
            />{' '}
            Selected
          </span>
          <span className="inline-flex items-center gap-1">
            <span
              className="border-evidence-flag bg-evidence-flag/15 size-3 rounded-sm border-2"
              aria-hidden
            />{' '}
            Needs check
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="border-evidence size-3 rounded-sm border" aria-hidden /> Evidence
          </span>
        </div>
      </div>
      <div className="flex min-h-0 flex-1">
        {thumbs && pages.length > 0 ? (
          <nav
            aria-label="Pages"
            className="bg-surface border-border w-28 shrink-0 overflow-y-auto border-r p-2"
          >
            <ol className="flex flex-col gap-2">
              {pages.map((p) => (
                <li key={p.page_no}>
                  <button
                    type="button"
                    onClick={() => onPage(p.page_no)}
                    aria-current={p.page_no === page ? 'page' : undefined}
                    aria-label={`Page ${p.page_no}${p.needs_refax ? ', poor quality' : ''}`}
                    className={cn(
                      'group block w-full rounded-md border-2 p-1 text-left transition-colors',
                      p.page_no === page
                        ? 'border-primary bg-primary-subtle/50'
                        : 'hover:border-border-strong border-transparent',
                    )}
                  >
                    <span className="bg-surface-sunken relative block aspect-[17/22] overflow-hidden rounded-sm border">
                      {failed[p.page_no] ? (
                        <ImageOff
                          className="text-subtle-foreground absolute inset-0 m-auto size-5"
                          aria-hidden
                        />
                      ) : (
                        // eslint-disable-next-line @next/next/no-img-element -- authenticated, uncached page image
                        <img
                          src={pageImage(detail.document_id, p.page_no)}
                          alt=""
                          loading="lazy"
                          className="h-full w-full object-cover object-top"
                          onError={() => setFailed((f) => ({ ...f, [p.page_no]: true }))}
                        />
                      )}
                      {p.needs_refax ? (
                        <TriangleAlert
                          className="text-warning-foreground bg-warning-subtle absolute top-1 right-1 size-4 rounded p-0.5"
                          aria-hidden
                        />
                      ) : null}
                    </span>
                    <span className="text-muted-foreground mt-1 block text-center text-[11px] tabular-nums">
                      {p.page_no}
                    </span>
                  </button>
                </li>
              ))}
            </ol>
          </nav>
        ) : null}
        <div
          className="min-w-0 flex-1 overflow-auto"
          tabIndex={0}
          aria-label={`Page ${page} image, scrollable`}
        >
          <div className="flex min-h-full flex-col items-center gap-3 p-6">
            <div
              className="text-muted-foreground flex w-full max-w-full items-center justify-between gap-3 text-xs"
              style={{ width: `${Math.round(zoom * 100)}%` }}
            >
              <span>
                {info?.doc_type ? humanize(info.doc_type) : 'Unclassified page'}
                {info?.segment_no ? ` · referral ${info.segment_no}` : ''}
              </span>
              {info?.needs_refax ? (
                <span className="text-warning-foreground inline-flex items-center gap-1 font-medium">
                  <TriangleAlert className="size-3.5" aria-hidden /> Poor scan quality
                </span>
              ) : info?.quality_score !== null && info?.quality_score !== undefined ? (
                <span>Scan quality {Math.round(info.quality_score * 100)}%</span>
              ) : null}
            </div>
            <div
              className="bg-surface relative shrink-0 shadow-lg ring-1 ring-black/5"
              style={{
                width: `${Math.round(zoom * 100)}%`,
                maxWidth: zoom <= 1 ? '900px' : undefined,
                minWidth: '320px',
              }}
            >
              {failed[page] ? (
                <div className="text-muted-foreground flex aspect-[17/22] flex-col items-center justify-center gap-2 text-sm">
                  <ImageOff className="size-8" aria-hidden />
                  The page image could not be loaded.
                </div>
              ) : (
                // eslint-disable-next-line @next/next/no-img-element -- authenticated, uncached page image
                <img
                  src={pageImage(detail.document_id, page)}
                  alt={`Fax page ${page} of ${pages.length}`}
                  className="block w-full select-none"
                  draggable={false}
                  onError={() => setFailed((f) => ({ ...f, [page]: true }))}
                />
              )}
              {showBoxes ? (
                <div className="absolute inset-0" role="group" aria-label="Evidence boxes">
                  {boxes.map((b) => {
                    const [x0, y0, x1, y1] = b.box.bbox;
                    const isActive = b.path === activePath;
                    const label = FIELD_LABELS[b.path] ?? b.path;
                    return (
                      <button
                        key={b.key}
                        type="button"
                        ref={isActive ? activeRef : undefined}
                        onClick={() => onSelect(b.path)}
                        aria-label={`Evidence for ${label}`}
                        aria-pressed={isActive}
                        tabIndex={-1}
                        className={cn(
                          'absolute rounded-[3px] transition-[box-shadow,background-color] duration-150',
                          isActive
                            ? 'border-evidence-active bg-evidence-active/15 z-10 border-2 shadow-[0_0_0_4px_color-mix(in_oklch,var(--evidence-active)_25%,transparent)]'
                            : b.highlight
                              ? 'border-evidence-flag bg-evidence-flag/15 hover:bg-evidence-flag/25 border-2'
                              : 'border-evidence/80 hover:bg-evidence/15 border',
                        )}
                        style={{
                          left: `${x0 * 100}%`,
                          top: `${y0 * 100}%`,
                          width: `${Math.max(0.4, (x1 - x0) * 100)}%`,
                          height: `${Math.max(0.4, (y1 - y0) * 100)}%`,
                        }}
                      />
                    );
                  })}
                  {active && activeLabel ? (
                    <div
                      className="bg-evidence-active pointer-events-none absolute z-20 -translate-y-full rounded-md px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap text-primary-foreground shadow-md"
                      style={{
                        left: `${active.box.bbox[0] * 100}%`,
                        top: `calc(${active.box.bbox[1] * 100}% - 4px)`,
                      }}
                      aria-hidden
                    >
                      {activeLabel}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
