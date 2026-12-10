import { describe, expect, it } from 'vitest';
import { blockedText, confirmationBadge, errorText } from './confirmation';

describe('confirmation helpers', () => {
  it('explains why a referral cannot be texted', () => {
    expect(blockedText(null)).toBeNull();
    expect(blockedText('opted_out')).toMatch(/STOP/);
    expect(blockedText('something_new')).toBe('This referral cannot be texted.');
  });

  it('lets the reply win over the delivery state', () => {
    expect(confirmationBadge({ state: 'sent', reply: 'confirmed' })).toEqual({
      label: 'Patient confirmed',
      tone: 'success',
    });
    expect(confirmationBadge({ state: 'sent', reply: null }).label).toBe('Sent, no reply yet');
    expect(confirmationBadge({ state: 'unknown', reply: null }).tone).toBe('warning');
    expect(confirmationBadge({ state: 'failed', reply: null }).label).toBe('Not sent');
    expect(confirmationBadge({ state: 'pending', reply: null }).label).toBe('Queued');
  });

  it('describes provider errors without codes where it can', () => {
    expect(errorText(null)).toBeNull();
    expect(errorText('LeaseExpired')).toMatch(/stopped/);
    expect(errorText('ReadTimeout')).toMatch(/in time/);
    expect(errorText('HTTPStatus500')).toBe('Provider error (HTTPStatus500).');
  });
});
