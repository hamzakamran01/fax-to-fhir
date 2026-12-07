import { describe, expect, it } from 'vitest';
import { dueLabel, queueQuery } from './types';

describe('queueQuery', () => {
  it('keeps known filters and pages', () => {
    const q = queueQuery({
      state: 'NEEDS_ATTENTION',
      priority: ['stat', 'bogus'],
      page: '3',
      evil: 'x',
    });
    expect(q.getAll('state')).toEqual(['NEEDS_ATTENTION']);
    expect(q.getAll('priority')).toEqual(['stat']);
    expect(q.get('offset')).toBe('100');
    expect(q.has('evil')).toBe(false);
  });

  it('defaults to the first page', () => {
    expect(queueQuery({}).get('offset')).toBe('0');
    expect(queueQuery({ page: '-2' }).get('offset')).toBe('0');
  });
});

describe('dueLabel', () => {
  const now = Date.parse('2026-12-07T12:00:00Z');
  it.each([
    ['2026-12-07T12:30:00Z', 'due in 30 min'],
    ['2026-12-07T09:00:00Z', '3 h overdue'],
    ['2026-12-10T12:00:00Z', 'due in 3 d'],
  ])('%s -> %s', (due, label) => {
    expect(dueLabel({ sla_due_at: due }, now)).toBe(label);
  });
  it('handles a missing SLA', () => {
    expect(dueLabel({ sla_due_at: null }, now)).toBe('No SLA');
  });
});
