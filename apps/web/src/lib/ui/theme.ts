export type ThemePreference = 'system' | 'light' | 'dark';
export type Density = 'comfortable' | 'compact';

export const THEME_COOKIE = 'faxfhir_theme';
export const DENSITY_COOKIE = 'faxfhir_density';
const ONE_YEAR = 31536000;

export function parseTheme(value: string | undefined): ThemePreference {
  return value === 'light' || value === 'dark' ? value : 'system';
}

export function parseDensity(value: string | undefined): Density {
  return value === 'compact' ? 'compact' : 'comfortable';
}

/** Cookie string for a display preference: readable by the server for the first paint. */
export function preferenceCookie(name: string, value: string): string {
  return `${name}=${value}; path=/; max-age=${ONE_YEAR}; samesite=lax`;
}

/** Apply a preference to the document now and remember it. Client only. */
export function applyPreference(kind: 'theme' | 'density', value: string): void {
  document.documentElement.dataset[kind] = value;
  document.cookie = preferenceCookie(kind === 'theme' ? THEME_COOKIE : DENSITY_COOKIE, value);
}
