import { describe, expect, it } from 'vitest';
import { parseDensity, parseTheme, preferenceCookie } from './theme';

describe('display preferences', () => {
  it('falls back to safe defaults for unknown values', () => {
    expect(parseTheme('dark')).toBe('dark');
    expect(parseTheme('neon')).toBe('system');
    expect(parseTheme(undefined)).toBe('system');
    expect(parseDensity('compact')).toBe('compact');
    expect(parseDensity('tiny')).toBe('comfortable');
  });

  it('writes a year-long, same-site cookie', () => {
    expect(preferenceCookie('faxfhir_density', 'compact')).toBe(
      'faxfhir_density=compact; path=/; max-age=31536000; samesite=lax',
    );
  });
});
