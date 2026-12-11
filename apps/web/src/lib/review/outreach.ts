/** Missing-information outreach (F13): types and pure helpers for the review panel. */

export interface OutreachItemInfo {
  item: string;
  /** What the letter asks the referring office for. */
  request: string;
  /** Why the clinic needs it. */
  rule: string;
}

export interface OutreachSegment {
  segment_no: number;
  items: OutreachItemInfo[];
  letter: string | null;
}

export interface OutreachRequestStatus {
  request_id: string;
  reference: string;
  segment_no: number;
  items: string[];
  letter: string | null;
  requested_by: string;
  requested_at: string;
  write_state: 'pending' | 'sending' | 'written' | 'failed';
  attempts: number;
  last_error: string | null;
  written_at: string | null;
  communication_request: string | null;
  sent_by: string | null;
  sent_at: string | null;
}

export interface OutreachView {
  document_id: string;
  request_id: string;
  reference: string;
  rules_version: string;
  all_items: OutreachItemInfo[];
  segments: OutreachSegment[];
  requests: OutreachRequestStatus[];
}

/** Toggle one item, keeping the rule order the letter uses. */
export function toggleItem(order: string[], chosen: string[], item: string): string[] {
  const next = new Set(chosen);
  if (next.has(item)) next.delete(item);
  else next.add(item);
  return order.filter((i) => next.has(i));
}

export type OutreachTone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

/** Where a request stands, for its badge: the EHR record first, then the fax. */
export function outreachStatus(r: OutreachRequestStatus): { label: string; tone: OutreachTone } {
  if (r.write_state === 'failed') return { label: 'EHR record failed', tone: 'danger' };
  if (r.write_state !== 'written') return { label: 'Recording in EHR', tone: 'primary' };
  if (r.sent_at) return { label: 'Faxed', tone: 'success' };
  return { label: 'Ready to fax', tone: 'warning' };
}

export function itemLabel(all: OutreachItemInfo[], item: string): string {
  return all.find((i) => i.item === item)?.request ?? item;
}

/** Requests that still need someone to act: not faxed yet, or failed to record. */
export function openRequestCount(requests: OutreachRequestStatus[]): number {
  return requests.filter((r) => !r.sent_at || r.write_state === 'failed').length;
}
