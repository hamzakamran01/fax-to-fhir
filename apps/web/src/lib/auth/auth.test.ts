// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import { AuthConfigError, readAuthConfig, redirectUri } from './config';
import { authorizeUrl, exchangeCode, TokenError } from './medplum';
import { codeChallenge, safeReturnTo, sameToken } from './pkce';
import { seal, unseal } from './seal';
import {
  freshSession,
  readFlow,
  readSession,
  SESSION_MAX_AGE_SECONDS,
  sessionCookie,
  type Session,
} from './session';

const SECRET = 'x'.repeat(40);
const config = readAuthConfig({
  FAXFHIR_AUTH_CLIENT_IDS: 'web-client, other',
  FAXFHIR_WEB_SESSION_SECRET: SECRET,
  FAXFHIR_MEDPLUM_INTERNAL_URL: 'http://medplum-server:8103',
});

function session(overrides: Partial<Session> = {}): Session {
  return {
    accessToken: 'access-1',
    refreshToken: 'refresh-1',
    expiresAt: Date.now() + 10 * 60_000,
    practitioner: 'Practitioner/p1',
    displayName: 'Synthetic Coordinator',
    startedAt: Date.now(),
    ...overrides,
  };
}

function tokenReply(body: Record<string, unknown>, status = 200) {
  return vi.fn(
    async () => new Response(JSON.stringify(body), { status }),
  ) as unknown as typeof fetch;
}

describe('config', () => {
  it('reads defaults and the first client id', () => {
    expect(config.clientId).toBe('web-client');
    expect(config.medplumPublicUrl).toBe('http://localhost:8103/');
    expect(config.medplumInternalUrl).toBe('http://medplum-server:8103/');
    expect(config.secureCookies).toBe(false);
    expect(redirectUri(config)).toBe('http://localhost:3100/auth/callback');
  });

  it('refuses a missing client or a short secret', () => {
    expect(() => readAuthConfig({ FAXFHIR_WEB_SESSION_SECRET: SECRET })).toThrow(AuthConfigError);
    expect(() =>
      readAuthConfig({ FAXFHIR_AUTH_CLIENT_IDS: 'a', FAXFHIR_WEB_SESSION_SECRET: 'short' }),
    ).toThrow(AuthConfigError);
  });

  it('uses secure cookies behind https', () => {
    const https = readAuthConfig({
      FAXFHIR_AUTH_CLIENT_IDS: 'a',
      FAXFHIR_WEB_SESSION_SECRET: SECRET,
      FAXFHIR_WEB_BASE_URL: 'https://review.example.org',
    });
    expect(https.secureCookies).toBe(true);
  });
});

describe('seal', () => {
  it('round-trips and rejects tampering, wrong keys and wrong purposes', () => {
    const sealed = seal({ a: 1 }, SECRET, 'session');
    expect(unseal(sealed, SECRET, 'session')).toEqual({ a: 1 });
    expect(unseal(sealed, 'y'.repeat(40), 'session')).toBeNull();
    expect(unseal(sealed, SECRET, 'flow')).toBeNull();
    const flipped = sealed.slice(0, -2) + (sealed.endsWith('A') ? 'BA' : 'AA');
    expect(unseal(flipped, SECRET, 'session')).toBeNull();
    expect(unseal('garbage', SECRET, 'session')).toBeNull();
    expect(unseal(undefined, SECRET, 'session')).toBeNull();
  });

  it('does not leak the plaintext', () => {
    expect(seal({ token: 'access-1' }, SECRET, 'session')).not.toContain('access');
  });
});

describe('pkce', () => {
  it('computes the RFC 7636 S256 challenge', () => {
    // Appendix B test vector.
    expect(codeChallenge('dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk')).toBe(
      'E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM',
    );
  });

  it('compares state in constant time and by value', () => {
    expect(sameToken('abc', 'abc')).toBe(true);
    expect(sameToken('abc', 'abd')).toBe(false);
    expect(sameToken('abc', 'abcd')).toBe(false);
  });

  it.each([
    [null, '/'],
    ['/queue?x=1', '/queue?x=1'],
    ['//evil.example', '/'],
    ['https://evil.example', '/'],
    ['/\\evil.example', '/'],
  ])('safeReturnTo(%s) is %s', (input, expected) => {
    expect(safeReturnTo(input)).toBe(expected);
  });
});

describe('medplum', () => {
  it('builds the authorize URL with PKCE and state', () => {
    const url = new URL(authorizeUrl(config, 'st', 'ch'));
    expect(url.origin + url.pathname).toBe('http://localhost:8103/oauth2/authorize');
    expect(Object.fromEntries(url.searchParams)).toMatchObject({
      response_type: 'code',
      client_id: 'web-client',
      redirect_uri: 'http://localhost:3100/auth/callback',
      state: 'st',
      code_challenge: 'ch',
      code_challenge_method: 'S256',
    });
  });

  it('exchanges a code at the internal token endpoint', async () => {
    const fetchImpl = tokenReply({
      access_token: 'a',
      refresh_token: 'r',
      expires_in: 900,
      profile: { reference: 'Practitioner/p1', display: 'Synthetic Coordinator' },
    });
    const tokens = await exchangeCode(config, 'code', 'verifier', fetchImpl, 1_000);
    expect(tokens).toEqual({
      accessToken: 'a',
      refreshToken: 'r',
      expiresAt: 901_000,
      practitioner: 'Practitioner/p1',
      displayName: 'Synthetic Coordinator',
    });
    const [target, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(String(target)).toBe('http://medplum-server:8103/oauth2/token');
    expect(String(init?.body)).toContain('code_verifier=verifier');
  });

  it('refuses non-staff profiles and HTTP errors', async () => {
    await expect(
      exchangeCode(
        config,
        'c',
        'v',
        tokenReply({ access_token: 'a', profile: { reference: 'Patient/x' } }),
      ),
    ).rejects.toBeInstanceOf(TokenError);
    await expect(exchangeCode(config, 'c', 'v', tokenReply({}, 400))).rejects.toMatchObject({
      status: 400,
    });
  });
});

describe('session', () => {
  it('round-trips through the cookie and expires after the maximum age', () => {
    const s = session();
    const cookie = sessionCookie(config, s);
    expect(cookie.options).toMatchObject({ httpOnly: true, sameSite: 'lax', path: '/' });
    expect(readSession(config, cookie.value)).toEqual(s);
    const later = s.startedAt + SESSION_MAX_AGE_SECONDS * 1000 + 1;
    expect(readSession(config, cookie.value, later)).toBeNull();
  });

  it('does not accept a session cookie as a flow cookie', () => {
    expect(readFlow(config, sessionCookie(config, session()).value)).toBeNull();
  });

  it('keeps a fresh token and refreshes one about to expire', async () => {
    const current = session();
    expect(await freshSession(config, current, tokenReply({}))).toEqual({
      session: current,
      refreshed: false,
    });
    const expiring = session({ expiresAt: Date.now() + 10_000 });
    const refreshed = await freshSession(
      config,
      expiring,
      tokenReply({
        access_token: 'a2',
        expires_in: 900,
        profile: { reference: 'Practitioner/p1' },
      }),
    );
    expect(refreshed?.refreshed).toBe(true);
    expect(refreshed?.session.accessToken).toBe('a2');
    expect(refreshed?.session.refreshToken).toBe('refresh-1');
    expect(refreshed?.session.startedAt).toBe(expiring.startedAt);
  });

  it('ends the session when refresh fails or switches practitioner', async () => {
    const expiring = session({ expiresAt: Date.now() });
    expect(await freshSession(config, expiring, tokenReply({}, 400))).toBeNull();
    expect(
      await freshSession(
        config,
        expiring,
        tokenReply({ access_token: 'a', profile: { reference: 'Practitioner/other' } }),
      ),
    ).toBeNull();
    expect(await freshSession(config, session({ expiresAt: 0, refreshToken: null }))).toBeNull();
  });
});
