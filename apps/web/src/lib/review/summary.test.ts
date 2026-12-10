import { describe, expect, it } from 'vitest';
import { approvalSummary, fieldStats } from './summary';
import type { ReviewDetail, ReviewField } from './types';

function f(
  path: string,
  value: ReviewField['value'],
  extra: Partial<ReviewField> = {},
): ReviewField {
  return {
    path,
    kind: 'text',
    model_value: value,
    value,
    edited: false,
    evidence: [],
    confidence: 0.9,
    critical: false,
    highlight: false,
    reason: null,
    second_reading: null,
    check: null,
    ...extra,
  };
}

const detail = {
  segments: [
    {
      segment_no: 1,
      missing: [],
      match: null,
      fields: [
        f('patient.given_name', 'Aurelia Mae', { edited: true }),
        f('patient.family_name', 'Zzquillfeather'),
        f('patient.birth_date', '1961-04-02', { highlight: true }),
        f('referral.specialty', 'Cardiology'),
        f('referral.priority', 'urgent'),
        f('referral.reason_text', 'Palpitations'),
        f('referral.reason_icd10', ['R00.2', 'I10']),
        f('coverage.payer_name', 'Aetna'),
        f('coverage.member_id', 'XQZ1'),
        f('referrer.name', null),
        f('referrer.npi', '1234567893'),
        f('patient.phone', null),
      ],
    },
  ],
} as unknown as ReviewDetail;

describe('approval summary', () => {
  it('describes a new patient referral', () => {
    const [s] = approvalSummary(detail, { 1: { kind: 'new' } });
    expect(s?.patient).toEqual({
      kind: 'new',
      name: 'Aurelia Mae Zzquillfeather',
      birthDate: '1961-04-02',
    });
    expect(s?.referral).toEqual({
      title: 'Cardiology',
      priority: 'urgent',
      reason: 'Palpitations',
      codes: 'R00.2, I10',
    });
    expect(s?.coverage).toBe('Aetna, member XQZ1');
    expect(s?.referrer).toBe('NPI 1234567893');
    expect(s?.edits).toBe(1);
  });

  it('keeps an existing or missing patient choice', () => {
    expect(approvalSummary(detail, { 1: { kind: 'existing', id: 'p9' } })[0]?.patient).toEqual({
      kind: 'existing',
      id: 'p9',
    });
    expect(approvalSummary(detail, {})[0]?.patient).toEqual({ kind: 'unset' });
  });

  it('counts field states', () => {
    expect(fieldStats(detail.segments[0])).toEqual({ flagged: 1, edited: 1, empty: 2, total: 12 });
    expect(fieldStats(undefined)).toEqual({ flagged: 0, edited: 0, empty: 0, total: 0 });
  });
});
