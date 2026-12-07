import type { MatchInfo, ReviewDetail, ReviewField } from './types';

export interface PageBox {
  key: string;
  path: string;
  box: ReviewField['evidence'][number];
  highlight: boolean;
}

/** A field is addressed by segment and path. */
export function fieldKey(segmentNo: number, path: string): string {
  return `${segmentNo}:${path}`;
}

/** Evidence boxes of one segment that sit on ``page``. */
export function boxesOnPage(detail: ReviewDetail, segmentNo: number, page: number): PageBox[] {
  const segment = detail.segments.find((s) => s.segment_no === segmentNo);
  if (!segment) return [];
  const boxes: PageBox[] = [];
  for (const field of segment.fields) {
    field.evidence.forEach((box, i) => {
      if (box.page === page) {
        boxes.push({
          key: `${fieldKey(segmentNo, field.path)}#${i}`,
          path: field.path,
          box,
          highlight: field.highlight,
        });
      }
    });
  }
  return boxes;
}

/** The page to show for a field: where its first evidence is, else the current page. */
export function pageForField(field: ReviewField | undefined, current: number): number {
  return field?.evidence[0]?.page ?? current;
}

/**
 * Patient choice offered by default: the matcher's existing patient, else a new one.
 * A possible duplicate has no default: the reviewer must choose.
 */
export type ChoiceValue = { kind: 'existing'; id: string } | { kind: 'new' } | { kind: 'unset' };

export function defaultChoice(match: MatchInfo | null): ChoiceValue {
  if (!match) return { kind: 'new' };
  if (match.decision === 'existing' && match.best_fhir_id) {
    return { kind: 'existing', id: match.best_fhir_id };
  }
  if (match.decision === 'possible_duplicate') return { kind: 'unset' };
  return { kind: 'new' };
}

/** Field paths in review order: flagged ones first, then the rest, keeping schema order. */
export function reviewOrder(fields: ReviewField[]): string[] {
  return [...fields.filter((f) => f.highlight), ...fields.filter((f) => !f.highlight)].map(
    (f) => f.path,
  );
}

/** Next (``step`` 1) or previous (``step`` -1) path, wrapping. */
export function stepField(order: string[], current: string | null, step: 1 | -1): string | null {
  if (order.length === 0) return null;
  const at = current === null ? -1 : order.indexOf(current);
  if (at === -1) return step === 1 ? order[0]! : order[order.length - 1]!;
  return order[(at + step + order.length) % order.length]!;
}

export function writeLabel(state: string | undefined): string {
  switch (state) {
    case 'pending':
      return 'Queued for writing to the FHIR server';
    case 'sending':
      return 'Writing to the FHIR server';
    case 'written':
      return 'Written to the FHIR server';
    case 'failed':
      return 'The FHIR write failed';
    default:
      return 'Not approved yet';
  }
}
