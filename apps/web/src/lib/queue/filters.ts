export type Params = Record<string, string | string[] | undefined>;

export function values(params: Params, key: string): string[] {
  const raw = params[key];
  return Array.isArray(raw) ? raw : raw ? [raw] : [];
}

function build(entries: Array<[string, string]>): string {
  const query = new URLSearchParams(entries);
  const text = query.toString();
  return text ? `/queue?${text}` : '/queue';
}

function entriesOf(params: Params, skip: string[]): Array<[string, string]> {
  const out: Array<[string, string]> = [];
  for (const [key, raw] of Object.entries(params)) {
    if (skip.includes(key) || raw === undefined) continue;
    for (const v of Array.isArray(raw) ? raw : [raw]) out.push([key, v]);
  }
  return out;
}

/** Link that adds or removes one value of a multi-value filter; resets paging. */
export function toggleHref(params: Params, key: string, value: string): string {
  const on = values(params, key).includes(value);
  const rest = entriesOf(params, ['page']).filter(([k, v]) => !(k === key && v === value));
  return build(on ? rest : [...rest, [key, value]]);
}

/** Link that sets a single-value filter (or clears it with ``null``); resets paging. */
export function setHref(params: Params, key: string, value: string | null): string {
  const rest = entriesOf(params, ['page', key]);
  return build(value === null ? rest : [...rest, [key, value]]);
}

/** Link to one filter only (used by the workload tiles). */
export function onlyHref(key: string, value: string): string {
  return build([[key, value]]);
}

export function pageHref(params: Params, page: number): string {
  return build([...entriesOf(params, ['page']), ['page', String(page)]]);
}

export function activeFilterCount(params: Params): number {
  return (
    ['state', 'priority', 'sla'].reduce((n, k) => n + values(params, k).length, 0) +
    (values(params, 'assigned')[0] && values(params, 'assigned')[0] !== 'any' ? 1 : 0)
  );
}
