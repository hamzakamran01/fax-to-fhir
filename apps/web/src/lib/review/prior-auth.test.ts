import { describe, expect, it } from 'vitest';
import {
  checklistSummary,
  confidenceText,
  outcomeBadge,
  reasonText,
  splitCandidates,
  type ChecklistEntry,
  type LinkCandidate,
} from './prior-auth';

const entry = (
  item: string,
  level: ChecklistEntry['level'],
  status: ChecklistEntry['status'],
): ChecklistEntry => ({ item, level, status, label: item, hint: '' });

const candidate = (id: string, reasons: string[]): LinkCandidate => ({
  document_id: id,
  segment_no: 1,
  patient_name: null,
  member_id: null,
  received_at: '2026-12-01T00:00:00Z',
  state: 'READY_FOR_REVIEW',
  score: reasons.length ? 0.6 : 0,
  reasons,
  strong: false,
});

describe('prior auth helpers', () => {
  it('maps outcomes to badges and falls back when unread', () => {
    expect(outcomeBadge('denied')).toEqual({ label: 'Denied', tone: 'danger' });
    expect(outcomeBadge('approved').tone).toBe('success');
    expect(outcomeBadge(null)).toEqual({ label: 'Outcome not read', tone: 'neutral' });
    expect(outcomeBadge('weird').label).toBe('Outcome not read');
  });

  it('summarizes a checklist by level', () => {
    const summary = checklistSummary([
      entry('a', 'required', 'met'),
      entry('b', 'required', 'missing'),
      entry('c', 'recommended', 'missing'),
    ]);
    expect(summary).toEqual({ requiredMissing: 1, recommendedMissing: 1, met: 1 });
  });

  it('names link reasons and splits suggestions from other referrals', () => {
    expect(reasonText(['member_id', 'name'])).toBe('Member ID, Name');
    const { suggested, others } = splitCandidates([
      candidate('x', ['member_id']),
      candidate('y', []),
    ]);
    expect(suggested.map((c) => c.document_id)).toEqual(['x']);
    expect(others.map((c) => c.document_id)).toEqual(['y']);
  });

  it('formats confidence only for values that were read', () => {
    expect(confidenceText({ value: 'X', confidence: 0.857, evidence: null })).toBe('86%');
    expect(confidenceText({ value: null, confidence: 0, evidence: null })).toBe('-');
    expect(confidenceText(undefined)).toBe('-');
  });
});
