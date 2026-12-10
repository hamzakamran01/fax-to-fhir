/** Patient confirmation by SMS (F19): types and pure helpers for the review panel. */

import type { Tone } from './prior-auth';

export type ConfirmationState = 'pending' | 'sending' | 'sent' | 'failed' | 'unknown';
export type ReplyClass = 'confirmed' | 'wrong_number' | 'opted_out' | 'other';

export interface ConfirmationSegment {
  segment_no: number;
  phone: string | null;
  can_send: boolean;
  blocked_reason: string | null;
}

export interface ConfirmationStatus {
  confirmation_id: string;
  segment_no: number;
  phone: string;
  state: ConfirmationState;
  attempts: number;
  provider: string | null;
  simulated: boolean;
  last_error: string | null;
  requested_by: string;
  requested_at: string;
  sent_at: string | null;
  resolved_by: string | null;
  reply: ReplyClass | null;
  replied_at: string | null;
}

export interface ConfirmationView {
  document_id: string;
  eligible: boolean;
  provider: string | null;
  message: string;
  template_version: string;
  confirmation_id: string;
  segments: ConfirmationSegment[];
  confirmations: ConfirmationStatus[];
}

/** Document states in which a referral has been approved by a person. */
export const CONFIRMABLE_STATES = ['APPROVED', 'WRITING', 'WRITTEN'];

const BLOCKED: Record<string, string> = {
  no_phone: 'No patient phone number was approved for this referral.',
  invalid_phone: 'The approved phone number is not a valid US number.',
  opted_out: 'This number replied STOP. It will not be texted again.',
  already_requested: 'A confirmation for this referral is already queued or sent.',
};

/** Why a segment cannot be texted, in plain words. */
export function blockedText(reason: string | null): string | null {
  if (!reason) return null;
  return BLOCKED[reason] ?? 'This referral cannot be texted.';
}

/** Badge for a confirmation: the reply wins over the delivery state once it exists. */
export function confirmationBadge(c: Pick<ConfirmationStatus, 'state' | 'reply'>): {
  label: string;
  tone: Tone;
} {
  switch (c.reply) {
    case 'confirmed':
      return { label: 'Patient confirmed', tone: 'success' };
    case 'wrong_number':
      return { label: 'Wrong number', tone: 'danger' };
    case 'opted_out':
      return { label: 'Opted out', tone: 'danger' };
    case 'other':
      return { label: 'Replied', tone: 'primary' };
    default:
      break;
  }
  switch (c.state) {
    case 'pending':
    case 'sending':
      return { label: 'Queued', tone: 'neutral' };
    case 'sent':
      return { label: 'Sent, no reply yet', tone: 'primary' };
    case 'failed':
      return { label: 'Not sent', tone: 'danger' };
    case 'unknown':
      return { label: 'Check delivery', tone: 'warning' };
  }
}

/** Human text for the error class a failed or unknown send recorded. */
export function errorText(error: string | null): string | null {
  if (!error) return null;
  if (error === 'LeaseExpired') return 'The worker stopped while sending.';
  if (error === 'Twilio21211') return 'The provider says the number is invalid.';
  if (error === 'Twilio21610') return 'The recipient has unsubscribed at the provider.';
  if (/Timeout/.test(error)) return 'The provider did not answer in time.';
  return `Provider error (${error}).`;
}
