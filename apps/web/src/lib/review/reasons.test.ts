import { describe, expect, it } from 'vitest';
import { checkBadge, fieldReasonLabel, reasonText, summarizeReasons } from './reasons';

describe('reasonText', () => {
  it.each([
    ['s1:patient.given_name:low_confidence', 'Given name: low confidence'],
    ['s1:patient.birth_date:missing', 'Date of birth: missing'],
    ['s2:referral.reason_icd10:invalid:unknown_code', 'ICD-10 codes: invalid, unknown code'],
    ['s1:patient_match:possible_duplicate', 'Possible duplicate patient'],
    ['patient.given_name:low_confidence', 'Given name: low confidence'],
    ['needs_refax', 'A page is unreadable, ask for a re-fax'],
    ['s1:coverage.member_id:readers_disagree', 'Member ID: two readings differ, check the page'],
    ['something_new', 'Something new'],
  ])('%s', (code, text) => {
    expect(reasonText(code)).toBe(text);
  });

  it('names the referral when asked', () => {
    expect(reasonText('s2:patient.sex:missing', { withSegment: true })).toBe(
      'Referral 2: Sex: missing',
    );
  });
});

describe('summarizeReasons', () => {
  it('groups fields that share a problem', () => {
    expect(
      summarizeReasons([
        's1:patient.given_name:low_confidence',
        's1:patient.family_name:low_confidence',
        's1:patient.birth_date:low_confidence',
        's1:coverage.member_id:low_confidence',
        's1:coverage.payer_name:missing',
        's1:patient_match:insufficient_data',
      ]),
    ).toEqual([
      'Low confidence: Given name, Family name, Date of birth +1',
      'Missing: Payer',
      'Not enough details to match the patient',
    ]);
  });

  it('names the referral only for packets', () => {
    expect(
      summarizeReasons([
        's1:patient.sex:missing',
        's2:patient.sex:missing',
        's2:patient.phone:missing',
      ]),
    ).toEqual(['Referral 1, missing: Sex', 'Referral 2, missing: Sex, Phone']);
  });
});

describe('checkBadge', () => {
  it('shows nothing for passing or unchecked values', () => {
    expect(checkBadge(null)).toBeNull();
    expect(checkBadge({ status: 'ok', code: null })).toBeNull();
    expect(checkBadge({ status: 'not_checked', code: null })).toBeNull();
    expect(checkBadge({ status: 'missing', code: null })).toBeNull();
  });

  it('flags invalid and warning results', () => {
    expect(checkBadge({ status: 'invalid', code: 'unknown_code' })).toEqual({
      tone: 'danger',
      text: 'Invalid: unknown code',
    });
    expect(checkBadge({ status: 'warning', code: 'npi_checksum' })).toEqual({
      tone: 'warning',
      text: 'Check: npi checksum',
    });
  });
});

describe('fieldReasonLabel', () => {
  it('reads like a label', () => {
    expect(fieldReasonLabel('low_confidence')).toBe('Low confidence');
    expect(fieldReasonLabel('invalid:unknown_code')).toBe('Invalid, unknown code');
    expect(fieldReasonLabel(null)).toBe('Check this value');
  });
});
