import { describe, expect, it } from 'vitest';
import { barShares, formatDuration, formatRate, formatUsd, parseWindow, totals } from './metrics';

describe('parseWindow', () => {
  it('accepts only the offered windows', () => {
    expect(parseWindow('30')).toBe(30);
    expect(parseWindow(['90', '7'])).toBe(90);
    expect(parseWindow('12')).toBe(7);
    expect(parseWindow(undefined)).toBe(7);
    expect(parseWindow('abc')).toBe(7);
  });
});

describe('formatDuration', () => {
  it('picks a readable unit', () => {
    expect(formatDuration(null)).toBe('No data');
    expect(formatDuration(420)).toBe('420 ms');
    expect(formatDuration(2_500)).toBe('2.5 s');
    expect(formatDuration(42_000)).toBe('42 s');
    expect(formatDuration(25 * 60_000)).toBe('25 min');
    expect(formatDuration(3.25 * 3_600_000)).toBe('3.3 h');
    expect(formatDuration(30 * 3_600_000)).toBe('30 h');
    expect(formatDuration(72 * 3_600_000)).toBe('3.0 d');
  });
});

describe('formatRate and formatUsd', () => {
  it('formats or says there is no data', () => {
    expect(formatRate(0.6)).toBe('60%');
    expect(formatRate(null)).toBe('No data');
    expect(formatUsd('0.012345')).toBe('$0.01');
    expect(formatUsd('0.004200')).toBe('$0.0042');
    expect(formatUsd('0')).toBe('$0.00');
    expect(formatUsd('x')).toBe('No data');
  });
});

describe('barShares and totals', () => {
  const days = [
    { date: '2026-12-09', received: 2, approved: 1, rejected: 0 },
    { date: '2026-12-10', received: 4, approved: 0, rejected: 1 },
  ];

  it('scales to the busiest day', () => {
    expect(barShares(days)).toEqual([0.5, 1]);
    expect(barShares([{ date: 'd', received: 0, approved: 0, rejected: 0 }])).toEqual([0]);
  });

  it('sums the window', () => {
    expect(totals(days)).toEqual({ received: 6, approved: 1, rejected: 1 });
  });
});
