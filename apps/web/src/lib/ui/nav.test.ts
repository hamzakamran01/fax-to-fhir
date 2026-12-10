import { describe, expect, it } from 'vitest';
import { crumbsFor, documentIdFrom, rank, sectionsFor } from './nav';

describe('navigation model', () => {
  it('shows only sections the role may open', () => {
    expect(sectionsFor(['queue:view']).map((s) => s.href)).toEqual(['/queue', '/operations']);
    expect(sectionsFor(['metrics:view']).map((s) => s.href)).toEqual(['/dashboard']);
    expect(sectionsFor([])).toEqual([]);
  });

  it('builds breadcrumbs for sections and documents', () => {
    expect(crumbsFor('/queue')).toEqual([{ href: null, label: 'Review queue' }]);
    expect(crumbsFor('/documents/abc', 'Fax #abc')).toEqual([
      { href: '/queue', label: 'Review queue' },
      { href: null, label: 'Fax #abc' },
    ]);
    expect(crumbsFor('/elsewhere')).toEqual([]);
  });

  it('recognizes a pasted document id', () => {
    const id = '0B7E3C4A-1D2F-4A5B-8C9D-0E1F2A3B4C5D';
    expect(documentIdFrom(` #${id} `)).toBe(id.toLowerCase());
    expect(documentIdFrom('queue')).toBeNull();
  });

  it('ranks label prefixes above word and keyword matches', () => {
    const items = [
      { label: 'Write operations', keywords: ['retry'] },
      { label: 'Review queue', keywords: ['inbox'] },
      { label: 'Dashboard', description: 'queue health' },
    ];
    expect(rank(items, 're').map((i) => i.label)).toEqual(['Review queue', 'Write operations']);
    expect(rank(items, 'queue').map((i) => i.label)).toEqual(['Review queue', 'Dashboard']);
    expect(rank(items, 'retry').map((i) => i.label)).toEqual(['Write operations']);
    expect(rank(items, '').length).toBe(3);
    expect(rank(items, 'zzz')).toEqual([]);
  });
});
