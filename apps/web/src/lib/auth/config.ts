/**
 * Server-side configuration for staff sign-in (ADR 0013). Never imported by client code.
 *
 * The browser talks to Medplum's public URL (authorize) and to this app; this app's
 * server talks to Medplum's token endpoint and to the FaxToFHIR API, which may be
 * internal URLs inside compose.
 */

export interface AuthConfig {
  baseUrl: string;
  medplumPublicUrl: string;
  medplumInternalUrl: string;
  clientId: string;
  apiUrl: string;
  sessionSecret: string;
  secureCookies: boolean;
}

export class AuthConfigError extends Error {}

const MIN_SECRET_LENGTH = 32;

function withSlash(url: string): string {
  return url.endsWith('/') ? url : `${url}/`;
}

export function readAuthConfig(env: Record<string, string | undefined> = process.env): AuthConfig {
  const clientId = (env.FAXFHIR_AUTH_CLIENT_IDS ?? '').split(',')[0]?.trim() ?? '';
  const sessionSecret = env.FAXFHIR_WEB_SESSION_SECRET ?? '';
  if (!clientId) {
    throw new AuthConfigError('FAXFHIR_AUTH_CLIENT_IDS is not set (run just medplum-bootstrap)');
  }
  if (sessionSecret.length < MIN_SECRET_LENGTH) {
    throw new AuthConfigError(
      `FAXFHIR_WEB_SESSION_SECRET must be at least ${MIN_SECRET_LENGTH} characters`,
    );
  }
  const baseUrl = withSlash(env.FAXFHIR_WEB_BASE_URL ?? 'http://localhost:3100/');
  const medplumPublicUrl = withSlash(env.FAXFHIR_MEDPLUM_PUBLIC_URL ?? 'http://localhost:8103/');
  return {
    baseUrl,
    medplumPublicUrl,
    medplumInternalUrl: withSlash(env.FAXFHIR_MEDPLUM_INTERNAL_URL ?? medplumPublicUrl),
    clientId,
    apiUrl: withSlash(env.FAXFHIR_API_URL ?? 'http://localhost:8000/'),
    sessionSecret,
    secureCookies: baseUrl.startsWith('https://'),
  };
}

export function redirectUri(config: AuthConfig): string {
  return new URL('auth/callback', config.baseUrl).toString();
}
