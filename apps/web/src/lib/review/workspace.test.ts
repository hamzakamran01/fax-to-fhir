import { describe, expect, it } from 'vitest';
import type { ReviewDetail, ReviewField } from './types';
import { boxesOnPage, defaultChoice, pageForField, reviewOrder, stepField } from './workspace';

function field(path: string, page: number | null, highlight = false): ReviewField {
  return {
    path,
    kind: 'text',
    model_value: 'x',
    value: 'x',
    edited: false,
    evidence:
      page === null ? [] : [{ page, bbox: [0.1, 0.1, 0.2, 0.2], raw_text: 'x', confidence: 0.9 }],
    confidence: 0.9,
    critical: false,
    highlight,
    reason: null,
    second_reading: null,
    check: null,
  };
}

const detail = {
  segments: [
    {
      segment_no: 1,
      fields: [
        field('patient.given_name', 1),
        field('patient.birth_date', 2, true),
        field('referral.service', null),
      ],
      missing: [],
      match: null,
    },
  ],
} as unknown as ReviewDetail;

describe('workspace helpers', () => {
  it('keeps only the boxes on the page', () => {
    expect(boxesOnPage(detail, 1, 1).map((b) => b.path)).toEqual(['patient.given_name']);
    expect(boxesOnPage(detail, 1, 2)[0]?.highlight).toBe(true);
    expect(boxesOnPage(detail, 9, 1)).toEqual([]);
  });

  it('jumps to the page holding a field', () => {
    expect(pageForField(field('a', 2), 1)).toBe(2);
    expect(pageForField(field('a', null), 3)).toBe(3);
  });

  it('chooses a default patient only when the matcher is sure', () => {
    expect(defaultChoice(null)).toEqual({ kind: 'new' });
    expect(
      defaultChoice({ decision: 'existing', best_fhir_id: 'p1', best_score: 0.99, candidates: [] }),
    ).toEqual({ kind: 'existing', id: 'p1' });
    expect(
      defaultChoice({
        decision: 'possible_duplicate',
        best_fhir_id: 'p1',
        best_score: 0.9,
        candidates: [],
      }),
    ).toEqual({ kind: 'unset' });
  });

  it('walks flagged fields first and wraps', () => {
    const order = reviewOrder(detail.segments[0]!.fields);
    expect(order).toEqual(['patient.birth_date', 'patient.given_name', 'referral.service']);
    expect(stepField(order, null, 1)).toBe('patient.birth_date');
    expect(stepField(order, 'referral.service', 1)).toBe('patient.birth_date');
    expect(stepField(order, 'patient.birth_date', -1)).toBe('referral.service');
    expect(stepField([], null, 1)).toBeNull();
  });
});
