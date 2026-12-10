import { humanize } from '@/lib/ui/format';
import { FIELD_LABELS } from './types';

/**
 * Human text for routing and validation codes from the API.
 *
 * Routing reasons look like `s1:patient.given_name:low_confidence`,
 * `s2:patient_match:possible_duplicate` or `needs_refax`; validator results
 * are `{status, code}` with status ok, warning, invalid, missing or not_checked.
 */

export type Tone = 'warning' | 'danger';

const FIELD_REASONS: Record<string, string> = {
  low_confidence: 'low confidence',
  readers_disagree: 'two readings differ, check the page',
  missing: 'missing',
};

const DOCUMENT_REASONS: Record<string, string> = {
  'patient_match:possible_duplicate': 'Possible duplicate patient',
  'patient_match:insufficient_data': 'Not enough details to match the patient',
  'classification:low_confidence': 'Document type is uncertain',
  'pages:needs_refax': 'A page is unreadable, ask for a re-fax',
  needs_refax: 'A page is unreadable, ask for a re-fax',
};

const CHECK_CODES: Record<string, string> = {
  unknown_code: 'unknown code',
  no_code_set: 'no code set loaded',
  service_code: 'not a service code',
};

function fieldReason(reason: string): string {
  if (reason.startsWith('invalid:')) {
    const code = reason.slice('invalid:'.length);
    return `invalid, ${CHECK_CODES[code] ?? humanize(code).toLowerCase()}`;
  }
  return FIELD_REASONS[reason] ?? humanize(reason).toLowerCase();
}

/** A field's own flag, for example "Low confidence" or "Invalid, unknown code". */
export function fieldReasonLabel(reason: string | null): string {
  return reason ? capitalize(fieldReason(reason)) : 'Check this value';
}

interface ParsedReason {
  segment: number | null;
  field: string | null;
  text: string;
}

export function parseReason(code: string): ParsedReason {
  const match = /^s(\d+):(.*)$/.exec(code);
  const segment = match ? Number(match[1]) : null;
  const rest = match ? match[2]! : code;
  if (DOCUMENT_REASONS[rest]) return { segment, field: null, text: DOCUMENT_REASONS[rest] };
  const split = rest.indexOf(':');
  const path = split > 0 ? rest.slice(0, split) : rest;
  if (FIELD_LABELS[path]) {
    return { segment, field: path, text: fieldReason(split > 0 ? rest.slice(split + 1) : '') };
  }
  return { segment, field: null, text: humanize(rest) };
}

/** One reason as a sentence, for example "Given name: low confidence". */
export function reasonText(code: string, { withSegment = false } = {}): string {
  const r = parseReason(code);
  const body = r.field ? `${FIELD_LABELS[r.field]}: ${r.text}` : r.text;
  return withSegment && r.segment !== null ? `Referral ${r.segment}: ${body}` : body;
}

/**
 * Group many reasons into a few chips: fields with the same problem share one
 * chip ("Low confidence: Given name, Family name +4") so a packet with twenty
 * flagged fields does not fill the banner.
 */
export function summarizeReasons(codes: string[], maxNames = 3): string[] {
  const segments = new Set(codes.map((c) => parseReason(c).segment).filter((s) => s !== null));
  const multi = segments.size > 1;
  const groups = new Map<string, string[]>();
  const order: string[] = [];
  for (const code of codes) {
    const r = parseReason(code);
    const prefix = multi && r.segment !== null ? `Referral ${r.segment}, ` : '';
    const key = `${prefix}${r.text}`;
    if (!groups.has(key)) {
      groups.set(key, []);
      order.push(key);
    }
    if (r.field) groups.get(key)!.push(FIELD_LABELS[r.field]!);
  }
  return order.map((key) => {
    const names = groups.get(key)!;
    if (names.length === 0) return capitalize(key);
    const shown = names.slice(0, maxNames).join(', ');
    const more = names.length > maxNames ? ` +${names.length - maxNames}` : '';
    return `${capitalize(key)}: ${shown}${more}`;
  });
}

/** Badge for a validator result, or null when nothing is wrong to show. */
export function checkBadge(
  check: { status: string | null; code: string | null } | null,
): { tone: Tone; text: string } | null {
  if (!check?.status) return null;
  const code = check.code ? (CHECK_CODES[check.code] ?? humanize(check.code).toLowerCase()) : '';
  switch (check.status) {
    case 'invalid':
      return { tone: 'danger', text: code ? `Invalid: ${code}` : 'Invalid' };
    case 'warning':
      return { tone: 'warning', text: code ? `Check: ${code}` : 'Check this value' };
    default:
      // ok and not_checked are not problems; missing already reads "Not found".
      return null;
  }
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
