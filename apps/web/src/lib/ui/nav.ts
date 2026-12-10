/** One navigation model for the sidebar, the breadcrumbs and the command palette. */

export interface NavSection {
  href: string;
  label: string;
  /** Shown in the command palette. */
  description: string;
  /** Permission needed to see it. */
  permission: string;
  /** Extra words the palette matches on. */
  keywords: string[];
}

export const NAV_SECTIONS: readonly NavSection[] = [
  {
    href: '/queue',
    label: 'Review queue',
    description: 'Faxes waiting for a decision, by SLA',
    permission: 'queue:view',
    keywords: ['inbox', 'documents', 'referrals', 'faxes', 'triage'],
  },
  {
    href: '/operations',
    label: 'Write operations',
    description: 'EHR writes, retries and the kill switch',
    permission: 'queue:view',
    keywords: ['writes', 'outbox', 'fhir', 'retry', 'pause', 'kill switch'],
  },
  {
    href: '/dashboard',
    label: 'Dashboard',
    description: 'Throughput, accuracy, cost and SLA',
    permission: 'metrics:view',
    keywords: ['metrics', 'kpi', 'charts', 'stats', 'cost'],
  },
];

export function sectionsFor(permissions: readonly string[]): NavSection[] {
  return NAV_SECTIONS.filter((s) => permissions.includes(s.permission));
}

export interface Crumb {
  href: string | null;
  label: string;
}

/** Breadcrumbs for a path: the section, then the document when one is open. */
export function crumbsFor(pathname: string, documentLabel?: string): Crumb[] {
  if (pathname.startsWith('/documents/')) {
    return [
      { href: '/queue', label: 'Review queue' },
      { href: null, label: documentLabel ?? 'Document' },
    ];
  }
  const section = NAV_SECTIONS.find(
    (s) => pathname === s.href || pathname.startsWith(`${s.href}/`),
  );
  if (section) return [{ href: null, label: section.label }];
  if (pathname === '/design') return [{ href: null, label: 'Design system' }];
  return [];
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** A pasted document id (full UUID), trimmed and lower-cased, or null. */
export function documentIdFrom(query: string): string | null {
  const value = query.trim().replace(/^#/, '');
  return UUID.test(value) ? value.toLowerCase() : null;
}

/**
 * Rank items for a palette query: prefix of the label first, then a word in the
 * label, then a keyword or description match. Empty query keeps the order.
 */
export function rank<
  T extends { label: string; description?: string; keywords?: readonly string[] },
>(items: readonly T[], query: string): T[] {
  const q = query.trim().toLowerCase();
  if (!q) return [...items];
  const scored: Array<[number, number, T]> = [];
  items.forEach((item, index) => {
    const label = item.label.toLowerCase();
    let score = 0;
    if (label.startsWith(q)) score = 3;
    else if (label.split(/\s+/).some((w) => w.startsWith(q))) score = 2;
    else if (
      label.includes(q) ||
      item.description?.toLowerCase().includes(q) ||
      item.keywords?.some((k) => k.includes(q))
    )
      score = 1;
    if (score) scored.push([score, index, item]);
  });
  return scored.sort((a, b) => b[0] - a[0] || a[1] - b[1]).map(([, , item]) => item);
}
