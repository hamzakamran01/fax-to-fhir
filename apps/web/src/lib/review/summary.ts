import { displayValue, type FieldValue, type ReviewDetail, type ReviewSegment } from './types';
import type { ChoiceValue } from './workspace';

export interface SegmentSummary {
  segment_no: number;
  patient:
    | { kind: 'new'; name: string; birthDate: string }
    | { kind: 'existing'; id: string }
    | { kind: 'unset' };
  referral: { title: string; priority: string; reason: string; codes: string };
  coverage: string | null;
  referrer: string | null;
  edits: number;
}

function value(segment: ReviewSegment, path: string): string {
  const field = segment.fields.find((f) => f.path === path);
  return displayValue((field?.value ?? null) as FieldValue);
}

/** What one approval will write, per referral, in reviewer terms. */
export function approvalSummary(
  detail: ReviewDetail,
  choices: Record<number, ChoiceValue>,
): SegmentSummary[] {
  return detail.segments.map((s) => {
    const choice = choices[s.segment_no] ?? { kind: 'unset' };
    const name = [value(s, 'patient.given_name'), value(s, 'patient.family_name')]
      .filter(Boolean)
      .join(' ');
    const specialty = value(s, 'referral.specialty');
    const service = value(s, 'referral.service');
    const payer = value(s, 'coverage.payer_name');
    const member = value(s, 'coverage.member_id');
    const referrer = value(s, 'referrer.name');
    const npi = value(s, 'referrer.npi');
    return {
      segment_no: s.segment_no,
      patient:
        choice.kind === 'new'
          ? {
              kind: 'new',
              name: name || 'Name missing',
              birthDate: value(s, 'patient.birth_date') || 'missing',
            }
          : choice,
      referral: {
        title: [specialty, service].filter(Boolean).join(' · ') || 'Referral',
        priority: value(s, 'referral.priority') || 'routine',
        reason: value(s, 'referral.reason_text'),
        codes: value(s, 'referral.reason_icd10'),
      },
      coverage: payer && member ? `${payer}, member ${member}` : null,
      referrer: referrer || npi ? [referrer, npi && `NPI ${npi}`].filter(Boolean).join(', ') : null,
      edits: s.fields.filter((f) => f.edited).length,
    };
  });
}

/** Counts for the field panel header. */
export function fieldStats(segment: ReviewSegment | undefined): {
  flagged: number;
  edited: number;
  empty: number;
  total: number;
} {
  const fields = segment?.fields ?? [];
  return {
    flagged: fields.filter((f) => f.highlight).length,
    edited: fields.filter((f) => f.edited).length,
    empty: fields.filter(
      (f) => f.value === null || (Array.isArray(f.value) && f.value.length === 0),
    ).length,
    total: fields.length,
  };
}
