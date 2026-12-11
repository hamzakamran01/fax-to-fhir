/** Operations dashboard (F16): API types and pure formatting helpers. */

export interface DayVolume {
  date: string;
  received: number;
  approved: number;
  rejected: number;
}

export interface Percentiles {
  count: number;
  p50_ms: number | null;
  p90_ms: number | null;
}

export interface OperationsMetrics {
  since: string;
  now: string;
  volume_by_day: DayVolume[];
  turnaround: { received_to_decision: Percentiles; received_to_written: Percentiles };
  auto_draft: { reached_review: number; auto_drafted: number; rate: number | null };
  edits: {
    approved_documents: number;
    fields: number;
    edited_fields: number;
    field_edit_rate: number | null;
    documents_with_edits_rate: number | null;
  };
  backlog: {
    open: number;
    open_overdue: number;
    urgent_open: number;
    urgent_overdue: number;
    oldest_urgent_age_minutes: number | null;
  };
  cost: {
    documents: number;
    total_usd: string;
    per_document_p50_usd: string;
    per_document_p95_usd: string;
  };
}

export interface StageMetrics {
  stage: string;
  runs: number;
  failed_runs: number;
  p50_ms: number | null;
  p95_ms: number | null;
  cost_usd: string;
}

export interface PipelineMetrics {
  stages: StageMetrics[];
  writes: {
    written: number;
    approval_to_written_p50_ms: number | null;
    approval_to_written_p95_ms: number | null;
  };
}

export const WINDOWS = [7, 30, 90] as const;
export type WindowDays = (typeof WINDOWS)[number];

export function parseWindow(raw: string | string[] | undefined): WindowDays {
  const n = Number(Array.isArray(raw) ? raw[0] : raw);
  return (WINDOWS as readonly number[]).includes(n) ? (n as WindowDays) : 7;
}

/** A duration at the precision people talk about it: ms, s, min, h, d. */
export function formatDuration(ms: number | null): string {
  if (ms === null) return 'No data';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)} s`;
  const min = s / 60;
  if (min < 60) return `${Math.round(min)} min`;
  const h = min / 60;
  if (h < 48) return `${h.toFixed(h < 10 ? 1 : 0)} h`;
  return `${(h / 24).toFixed(1)} d`;
}

export function formatRate(rate: number | null): string {
  return rate === null ? 'No data' : `${Math.round(rate * 100)}%`;
}

export function formatUsd(value: string): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return 'No data';
  return n < 0.01 && n > 0 ? `$${n.toFixed(4)}` : `$${n.toFixed(2)}`;
}

/** Bar heights as a share of the busiest day (0 for an empty window). */
export function barShares(days: DayVolume[]): number[] {
  const max = Math.max(0, ...days.map((d) => d.received));
  return days.map((d) => (max === 0 ? 0 : d.received / max));
}

export function totals(days: DayVolume[]): Omit<DayVolume, 'date'> {
  return days.reduce(
    (t, d) => ({
      received: t.received + d.received,
      approved: t.approved + d.approved,
      rejected: t.rejected + d.rejected,
    }),
    { received: 0, approved: 0, rejected: 0 },
  );
}
