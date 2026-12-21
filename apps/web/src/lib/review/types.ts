export type FieldValue = string | string[] | null;

export interface EvidenceBox {
  page: number;
  bbox: [number, number, number, number];
  raw_text: string;
  confidence: number;
}

export interface ReviewField {
  path: string;
  kind: 'text' | 'date' | 'sex' | 'priority' | 'codes';
  model_value: FieldValue;
  value: FieldValue;
  edited: boolean;
  evidence: EvidenceBox[];
  confidence: number | null;
  critical: boolean;
  highlight: boolean;
  reason: string | null;
  /** What the second reader saw, set only when it differs from the first. */
  second_reading: string | null;
  check: { status: string | null; code: string | null } | null;
}

export interface MatchInfo {
  decision: 'existing' | 'possible_duplicate' | 'new' | 'insufficient_data';
  best_fhir_id: string | null;
  best_score: number | null;
  candidates: Array<{ fhir_id: string; score: number }>;
}

export interface ReviewSegment {
  segment_no: number;
  fields: ReviewField[];
  missing: Array<{ field_path: string; rule: string }>;
  match: MatchInfo | null;
}

export interface WriteStatus {
  idempotency_key: string;
  state: 'pending' | 'sending' | 'written' | 'failed';
  attempts: number;
  last_error: string | null;
  written_at: string | null;
  created_count: number | null;
  existing_count: number | null;
  resource_ids: Record<string, string> | null;
}

export interface ReviewDetail {
  document_id: string;
  state: string;
  state_version: number;
  priority: string;
  received_at: string;
  sla_due_at: string | null;
  source: string;
  page_count: number | null;
  attention_reason: string | null;
  reasons: string[];
  assigned_to: string | null;
  reviewed_by: string | null;
  reject_reason: string | null;
  /** Set when retention deleted the pages and values of this fax. */
  purged_at?: string | null;
  pages: Array<{
    page_no: number;
    doc_type: string | null;
    segment_no: number | null;
    quality_score: number | null;
    needs_refax: boolean;
  }>;
  segments: ReviewSegment[];
  write: WriteStatus | null;
}

export const FIELD_LABELS: Record<string, string> = {
  'patient.given_name': 'Given name',
  'patient.family_name': 'Family name',
  'patient.birth_date': 'Date of birth',
  'patient.sex': 'Sex',
  'patient.phone': 'Phone',
  'patient.address.line': 'Address',
  'patient.address.city': 'City',
  'patient.address.state': 'State',
  'patient.address.postal_code': 'ZIP',
  'coverage.payer_name': 'Payer',
  'coverage.member_id': 'Member ID',
  'coverage.group_number': 'Group number',
  'referrer.name': 'Referring provider',
  'referrer.npi': 'NPI',
  'referrer.practice': 'Practice',
  'referrer.phone': 'Practice phone',
  'referrer.fax': 'Practice fax',
  'referral.specialty': 'Specialty',
  'referral.service': 'Service',
  'referral.reason_text': 'Reason',
  'referral.reason_icd10': 'ICD-10 codes',
  'referral.priority': 'Priority',
};

export const SECTION_LABELS: Record<string, string> = {
  patient: 'Patient',
  coverage: 'Coverage',
  referrer: 'Referrer',
  referral: 'Referral',
};

export const REJECT_REASONS: Array<[string, string]> = [
  ['not_a_referral', 'Not a referral'],
  ['duplicate', 'Duplicate of another referral'],
  ['wrong_recipient', 'Sent to the wrong clinic'],
  ['unreadable', 'Unreadable, ask for a re-fax'],
  ['missing_information', 'Missing information'],
  ['patient_declined', 'Patient declined'],
  ['other', 'Other'],
];

export const REVIEWABLE_STATES = ['READY_FOR_REVIEW', 'NEEDS_ATTENTION'];

export function displayValue(value: FieldValue): string {
  if (value === null) return '';
  return Array.isArray(value) ? value.join(', ') : value;
}

export function sectionOf(path: string): string {
  return path.split('.')[0] ?? path;
}

/** Human text for an approval problem code from the API. */
export function problemText(code: string): string {
  const [, segment, ...rest] = code.split(':');
  const detail = rest.join(':');
  if (detail === 'patient_choice_required')
    return `Referral ${segment}: choose the matching patient or a new one.`;
  if (detail === 'patient_not_a_candidate')
    return `Referral ${segment}: that patient was not a match candidate.`;
  if (detail === 'referral:reason_or_service_required')
    return `Referral ${segment}: add a reason, service or specialty.`;
  if (detail.endsWith(':required')) {
    const path = detail.replace(/:required$/, '');
    return `Referral ${segment}: ${FIELD_LABELS[path] ?? path} is required for a new patient.`;
  }
  return code;
}
