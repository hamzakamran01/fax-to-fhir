import { describe, expect, it } from 'vitest';
import {
  itemLabel,
  openRequestCount,
  outreachStatus,
  toggleItem,
  type OutreachRequestStatus,
} from './outreach';

const ORDER = ['patient_identity', 'insurance', 'reason', 'clinical_notes'];

function req(overrides: Partial<OutreachRequestStatus> = {}): OutreachRequestStatus {
  return {
    request_id: 'r1',
    reference: 'MI-ABCDEF12',
    segment_no: 1,
    items: ['insurance'],
    letter: 'letter',
    requested_by: 'p1',
    requested_at: '2026-12-11T10:00:00Z',
    write_state: 'written',
    attempts: 1,
    last_error: null,
    written_at: '2026-12-11T10:00:01Z',
    communication_request: 'CommunicationRequest/1',
    sent_by: null,
    sent_at: null,
    ...overrides,
  };
}

describe('toggleItem', () => {
  it('adds in rule order and removes', () => {
    expect(toggleItem(ORDER, ['clinical_notes'], 'insurance')).toEqual([
      'insurance',
      'clinical_notes',
    ]);
    expect(toggleItem(ORDER, ['insurance', 'clinical_notes'], 'insurance')).toEqual([
      'clinical_notes',
    ]);
  });

  it('ignores items outside the known rules', () => {
    expect(toggleItem(ORDER, [], 'unknown')).toEqual([]);
  });
});

describe('outreachStatus', () => {
  it('follows the EHR record, then the fax', () => {
    expect(outreachStatus(req({ write_state: 'pending' })).label).toBe('Recording in EHR');
    expect(outreachStatus(req({ write_state: 'sending' })).tone).toBe('primary');
    expect(outreachStatus(req()).label).toBe('Ready to fax');
    expect(outreachStatus(req({ sent_at: '2026-12-11T11:00:00Z', sent_by: 'p1' }))).toEqual({
      label: 'Faxed',
      tone: 'success',
    });
    expect(outreachStatus(req({ write_state: 'failed' })).tone).toBe('danger');
  });
});

describe('openRequestCount', () => {
  it('counts unsent and failed requests', () => {
    expect(
      openRequestCount([
        req(),
        req({ sent_at: 'x', sent_by: 'p' }),
        req({ sent_at: 'x', sent_by: 'p', write_state: 'failed' }),
      ]),
    ).toBe(2);
  });
});

describe('itemLabel', () => {
  it('falls back to the code', () => {
    const all = [{ item: 'insurance', request: 'Insurance details', rule: 'r' }];
    expect(itemLabel(all, 'insurance')).toBe('Insurance details');
    expect(itemLabel(all, 'other')).toBe('other');
  });
});
