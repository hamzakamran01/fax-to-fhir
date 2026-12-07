/** Medplum OAuth endpoints used by the sign-in flow (authorization code + PKCE, refresh). */
import type { AuthConfig } from './config';
import { redirectUri } from './config';

export interface TokenSet {
  accessToken: string;
  refreshToken: string | null;
  expiresAt: number;
  practitioner: string;
  displayName: string;
}

export class TokenError extends Error {
  constructor(readonly status: number) {
    super(`token endpoint answered HTTP ${status}`);
  }
}

export function authorizeUrl(config: AuthConfig, state: string, challenge: string): string {
  const url = new URL('oauth2/authorize', config.medplumPublicUrl);
  url.search = new URLSearchParams({
    response_type: 'code',
    client_id: config.clientId,
    redirect_uri: redirectUri(config),
    scope: 'openid offline',
    state,
    code_challenge: challenge,
    code_challenge_method: 'S256',
  }).toString();
  return url.toString();
}

interface TokenResponse {
  access_token?: string;
  refresh_token?: string;
  expires_in?: number;
  profile?: { reference?: string; display?: string };
}

async function tokenRequest(
  config: AuthConfig,
  form: Record<string, string>,
  fetchImpl: typeof fetch,
  now: number,
): Promise<TokenSet> {
  const response = await fetchImpl(new URL('oauth2/token', config.medplumInternalUrl), {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ client_id: config.clientId, ...form }).toString(),
    cache: 'no-store',
  });
  if (!response.ok) throw new TokenError(response.status);
  const body = (await response.json()) as TokenResponse;
  const reference = body.profile?.reference ?? '';
  if (!body.access_token || !reference.startsWith('Practitioner/')) throw new TokenError(502);
  return {
    accessToken: body.access_token,
    refreshToken: body.refresh_token ?? null,
    expiresAt: now + (body.expires_in ?? 900) * 1000,
    practitioner: reference,
    displayName: body.profile?.display ?? '',
  };
}

export function exchangeCode(
  config: AuthConfig,
  code: string,
  verifier: string,
  fetchImpl: typeof fetch = fetch,
  now: number = Date.now(),
): Promise<TokenSet> {
  return tokenRequest(
    config,
    {
      grant_type: 'authorization_code',
      code,
      code_verifier: verifier,
      redirect_uri: redirectUri(config),
    },
    fetchImpl,
    now,
  );
}

export function refreshTokens(
  config: AuthConfig,
  refreshToken: string,
  fetchImpl: typeof fetch = fetch,
  now: number = Date.now(),
): Promise<TokenSet> {
  return tokenRequest(
    config,
    { grant_type: 'refresh_token', refresh_token: refreshToken },
    fetchImpl,
    now,
  );
}
