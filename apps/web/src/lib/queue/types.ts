export type QueueState = 'NEEDS_ATTENTION' | 'READY_FOR_REVIEW';
export type Priority = 'stat' | 'urgent' | 'routine';
export type SlaStatus = 'overdue' | 'due_soon' | 'on_track';

export interface QueueItem {
  document_id: string;
  received_at: string;
  source: string;
  page_count: number | null;
  state: QueueState;
  priority: Priority;
  sla_due_at: string | null;
  sla_status: SlaStatus | null;
  attention_reason: string | null;
  reasons: string[];
  highlight_count: number;
  assigned_to: string | null;
  segment_count: number;
  patient_name: string | null;
  specialty: string | null;
}

export interface QueuePage {
  items: QueueItem[];
  total: number;
  counts: Record<QueueState, number>;
  /** Whole-queue workload, unfiltered. */
  summary: { overdue: number; due_soon: number; unassigned: number; mine: number };
  limit: number;
  offset: number;
}

export const PAGE_SIZE = 50;

/** Build the API query from the page's search params, keeping only known values. */
export function queueQuery(params: Record<string, string | string[] | undefined>): URLSearchParams {
  const query = new URLSearchParams();
  const allowed: Record<string, readonly string[]> = {
    state: ['NEEDS_ATTENTION', 'READY_FOR_REVIEW'],
    priority: ['stat', 'urgent', 'routine'],
    sla: ['overdue', 'due_soon', 'on_track'],
    assigned: ['any', 'me', 'unassigned'],
  };
  for (const [key, values] of Object.entries(allowed)) {
    const raw = params[key];
    for (const value of Array.isArray(raw) ? raw : raw ? [raw] : []) {
      if (values.includes(value)) query.append(key, value);
    }
  }
  const page = Number(Array.isArray(params.page) ? params.page[0] : params.page);
  const offset = Number.isInteger(page) && page > 1 ? (page - 1) * PAGE_SIZE : 0;
  query.set('limit', String(PAGE_SIZE));
  query.set('offset', String(offset));
  return query;
}

export function dueLabel(item: Pick<QueueItem, 'sla_due_at'>, now: number): string {
  if (!item.sla_due_at) return 'No SLA';
  const minutes = Math.round((Date.parse(item.sla_due_at) - now) / 60_000);
  const abs = Math.abs(minutes);
  const span =
    abs < 60
      ? `${abs} min`
      : abs < 48 * 60
        ? `${Math.round(abs / 60)} h`
        : `${Math.round(abs / 1440)} d`;
  return minutes < 0 ? `${span} overdue` : `due in ${span}`;
}
