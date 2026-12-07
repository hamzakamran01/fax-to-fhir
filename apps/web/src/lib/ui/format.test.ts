import { describe, expect, it } from 'vitest';
import { humanize, initials, relativeTime, shortId } from './format';
import { parseTheme } from './theme';

describe('format helpers', () => {
  const now = Date.parse('2026-12-07T12:00:00Z');
  it.each([
    ['2026-12-07T11:59:40Z', 'just now'],
    ['2026-12-07T11:35:00Z', '25 min ago'],
    ['2026-12-07T06:00:00Z', '6 h ago'],
    ['2026-12-01T12:00:00Z', '6 d ago'],
  ])('relativeTime(%s)', (iso, text) => {
    expect(relativeTime(iso, now)).toBe(text);
  });

  it('humanizes codes and builds initials', () => {
    expect(humanize('patient_match:possible_duplicate')).toBe('Patient match: possible duplicate');
    expect(initials('Demo Reviewer')).toBe('DR');
    expect(initials('a1d65e16-28de')).toBe('A1');
    expect(shortId('a1d65e16-28de-466a')).toBe('a1d65e16');
  });

  it('parses the theme cookie defensively', () => {
    expect(parseTheme('dark')).toBe('dark');
    expect(parseTheme('neon')).toBe('system');
    expect(parseTheme(undefined)).toBe('system');
  });
});
