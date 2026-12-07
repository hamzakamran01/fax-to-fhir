/**
 * Staff session: Medplum tokens sealed in an httpOnly cookie (never readable by
 * browser scripts). Access tokens live 15 minutes and are refreshed server-side;
 * a session ends after SESSION_MAX_AGE_SECONDS whatever happens.
 */
import type { AuthConfig } from './config';
import { refreshTokens, type TokenSet } from './medplum';
import { seal, unseal } from './seal';

export const SESSION_COOKIE = 'faxfhir_session';
export const FLOW_COOKIE = 'faxfhir_auth_flow';
export const SESSION_MAX_AGE_SECONDS = 12 * 60 * 60;
export const FLOW_MAX_AGE_SECONDS = 10 * 60;
export const REFRESH_MARGIN_MS = 60_000;

export interface Session extends TokenSet {
  startedAt: number;
}

export interface AuthFlow {
  state: string;
  verifier: string;
  returnTo: string;
  startedAt: number;
}

export interface CookieSpec {
  name: string;
  value: string;
  options: {
    httpOnly: true;
    secure: boolean;
    sameSite: 'lax';
    path: string;
    maxAge: number;
  };
}

function cookie(config: AuthConfig, name: string, value: string, maxAge: number): CookieSpec {
  return {
    name,
    value,
    options: { httpOnly: true, secure: config.secureCookies, sameSite: 'lax', path: '/', maxAge },
  };
}

export function sessionCookie(config: AuthConfig, session: Session, now = Date.now()): CookieSpec {
  const remaining = Math.max(
    0,
    Math.floor((session.startedAt + SESSION_MAX_AGE_SECONDS * 1000 - now) / 1000),
  );
  return cookie(config, SESSION_COOKIE, seal(session, config.sessionSecret, 'session'), remaining);
}

export function clearedCookie(config: AuthConfig, name: string): CookieSpec {
  return cookie(config, name, '', 0);
}

export function flowCookie(config: AuthConfig, flow: AuthFlow): CookieSpec {
  return cookie(
    config,
    FLOW_COOKIE,
    seal(flow, config.sessionSecret, 'flow'),
    FLOW_MAX_AGE_SECONDS,
  );
}

export function readFlow(
  config: AuthConfig,
  raw: string | undefined,
  now = Date.now(),
): AuthFlow | null {
  const flow = unseal<AuthFlow>(raw, config.sessionSecret, 'flow');
  if (!flow || now - flow.startedAt > FLOW_MAX_AGE_SECONDS * 1000) return null;
  return flow;
}

export function readSession(
  config: AuthConfig,
  raw: string | undefined,
  now = Date.now(),
): Session | null {
  const session = unseal<Session>(raw, config.sessionSecret, 'session');
  if (!session || now - session.startedAt > SESSION_MAX_AGE_SECONDS * 1000) return null;
  return session;
}

export function needsRefresh(session: Session, now = Date.now()): boolean {
  return session.expiresAt - now < REFRESH_MARGIN_MS;
}

/** The session with a usable access token, refreshed if needed; null when it cannot be. */
export async function freshSession(
  config: AuthConfig,
  session: Session,
  fetchImpl: typeof fetch = fetch,
  now = Date.now(),
): Promise<{ session: Session; refreshed: boolean } | null> {
  if (!needsRefresh(session, now)) return { session, refreshed: false };
  if (!session.refreshToken) return null;
  try {
    const tokens = await refreshTokens(config, session.refreshToken, fetchImpl, now);
    if (tokens.practitioner !== session.practitioner) return null;
    return {
      session: {
        ...tokens,
        refreshToken: tokens.refreshToken ?? session.refreshToken,
        startedAt: session.startedAt,
      },
      refreshed: true,
    };
  } catch {
    return null;
  }
}
