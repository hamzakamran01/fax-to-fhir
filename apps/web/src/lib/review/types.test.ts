import { describe, expect, it } from 'vitest';
import { displayValue, problemText, sectionOf } from './types';

describe('review helpers', () => {
  it('formats values', () => {
    expect(displayValue(null)).toBe('');
    expect(displayValue(['R00.2', 'I10'])).toBe('R00.2, I10');
    expect(sectionOf('patient.address.city')).toBe('patient');
  });

  it.each([
    ['segment:1:patient_choice_required', 'Referral 1: choose the matching patient or a new one.'],
    [
      'segment:2:patient.birth_date:required',
      'Referral 2: Date of birth is required for a new patient.',
    ],
    [
      'segment:1:referral:reason_or_service_required',
      'Referral 1: add a reason, service or specialty.',
    ],
    ['weird', 'weird'],
  ])('problemText(%s)', (code, text) => {
    expect(problemText(code)).toBe(text);
  });
});
