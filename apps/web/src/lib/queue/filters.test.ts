import { describe, expect, it } from 'vitest';
import { activeFilterCount, onlyHref, pageHref, setHref, toggleHref } from './filters';

describe('queue filter links', () => {
  it('toggles a value and resets paging', () => {
    expect(toggleHref({ priority: 'stat', page: '3' }, 'priority', 'urgent')).toBe(
      '/queue?priority=stat&priority=urgent',
    );
    expect(toggleHref({ priority: ['stat', 'urgent'] }, 'priority', 'stat')).toBe(
      '/queue?priority=urgent',
    );
    expect(toggleHref({ sla: 'overdue' }, 'sla', 'overdue')).toBe('/queue');
  });

  it('sets, clears and pages', () => {
    expect(setHref({ state: 'NEEDS_ATTENTION' }, 'state', null)).toBe('/queue');
    expect(setHref({ assigned: 'me', sla: 'overdue' }, 'assigned', 'unassigned')).toBe(
      '/queue?sla=overdue&assigned=unassigned',
    );
    expect(onlyHref('sla', 'overdue')).toBe('/queue?sla=overdue');
    expect(pageHref({ sla: 'overdue', page: '1' }, 2)).toBe('/queue?sla=overdue&page=2');
  });

  it('counts active filters', () => {
    expect(activeFilterCount({})).toBe(0);
    expect(activeFilterCount({ priority: ['stat', 'urgent'], assigned: 'me' })).toBe(3);
    expect(activeFilterCount({ assigned: 'any' })).toBe(0);
  });
});
