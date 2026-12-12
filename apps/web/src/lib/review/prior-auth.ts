/** Prior auth packet (F18): types and pure helpers for the review panel. */

export type Outcome = 'approved' | 'partially_approved' | 'denied' | 'pended';
export type Tone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

export interface ChecklistEntry {
  item: string;
  level: 'required' | 'recommended';
  status: 'met' | 'missing';
  label: string;
  hint: string;
}

export interface LinkedDetermination {
  document_id: string;
  segment_no: number;
  outcome: Outcome | null;
  reference_number: string | null;
  linked_at: string | null;
}

export interface ReferralPriorAuth {
  segment_no: number;
  rules_version: string;
  ready: boolean;
  checklist: ChecklistEntry[];
  determinations: LinkedDetermination[];
}

export interface DeterminationField {
  value: string | null;
  confidence: number;
  evidence: { page: number; bbox: [number, number, number, number]; raw_text: string } | null;
}

export interface LinkCandidate {
  document_id: string;
  segment_no: number;
  patient_name: string | null;
  member_id: string | null;
  received_at: string;
  state: string;
  score: number;
  reasons: string[];
  strong: boolean;
}

export interface DeterminationView {
  segment_no: number;
  parser_version: string;
  fields: Record<string, DeterminationField>;
  link: { document_id: string; segment_no: number; linked_by: string; linked_at: string } | null;
  candidates: LinkCandidate[];
}

export interface PriorAuthView {
  document_id: string;
  referrals: ReferralPriorAuth[];
  determinations: DeterminationView[];
}

const OUTCOMES: Record<Outcome, { label: string; tone: Tone }> = {
  approved: { label: 'Approved', tone: 'success' },
  partially_approved: { label: 'Partially approved', tone: 'warning' },
  denied: { label: 'Denied', tone: 'danger' },
  pended: { label: 'Pended', tone: 'warning' },
};

/** Badge text and tone for a payer outcome; unknown when the fax did not say. */
export function outcomeBadge(outcome: string | null | undefined): { label: string; tone: Tone } {
  if (outcome && outcome in OUTCOMES) return OUTCOMES[outcome as Outcome];
  return { label: 'Outcome not read', tone: 'neutral' };
}

/** Field order and labels for a parsed determination. */
export const DETERMINATION_FIELDS: ReadonlyArray<{ key: string; label: string }> = [
  { key: 'outcome', label: 'Decision' },
  { key: 'reference_number', label: 'Reference number' },
  { key: 'member_name', label: 'Member' },
  { key: 'member_id', label: 'Member ID' },
  { key: 'requesting_npi', label: 'Requesting NPI' },
  { key: 'service', label: 'Service' },
  { key: 'notice_date', label: 'Notice date' },
];

const REASONS: Record<string, string> = {
  member_id: 'Member ID',
  name: 'Name',
  requesting_provider: 'Requesting provider',
};

/** "Member ID, Name" for the signals behind a suggestion. */
export function reasonText(reasons: string[]): string {
  return reasons.map((r) => REASONS[r] ?? r).join(', ');
}

/** Counts that drive the tab badge and the summary line. */
export function checklistSummary(entries: ChecklistEntry[]): {
  requiredMissing: number;
  recommendedMissing: number;
  met: number;
} {
  let requiredMissing = 0;
  let recommendedMissing = 0;
  let met = 0;
  for (const e of entries) {
    if (e.status === 'met') met += 1;
    else if (e.level === 'required') requiredMissing += 1;
    else recommendedMissing += 1;
  }
  return { requiredMissing, recommendedMissing, met };
}

/** Suggested candidates first (as the server ranked them), then the rest. */
export function splitCandidates(candidates: LinkCandidate[]): {
  suggested: LinkCandidate[];
  others: LinkCandidate[];
} {
  return {
    suggested: candidates.filter((c) => c.reasons.length > 0),
    others: candidates.filter((c) => c.reasons.length === 0),
  };
}

/** Confidence as a short percentage, or a dash when nothing was read. */
export function confidenceText(field: DeterminationField | undefined): string {
  if (!field || field.value === null) return '-';
  return `${Math.round(field.confidence * 100)}%`;
}
