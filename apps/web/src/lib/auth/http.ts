/** Shared helpers for the auth route handlers. */
import { NextResponse } from 'next/server';
import { type AuthConfig, AuthConfigError, readAuthConfig } from './config';
import type { CookieSpec } from './session';

export function configOrError(): AuthConfig | NextResponse {
  try {
    return readAuthConfig();
  } catch (error) {
    if (error instanceof AuthConfigError) {
      return NextResponse.json({ reason: 'auth_not_configured' }, { status: 503 });
    }
    throw error;
  }
}

export function redirectTo(
  config: AuthConfig,
  path: string,
  cookies: CookieSpec[] = [],
): NextResponse {
  const response = NextResponse.redirect(new URL(path, config.baseUrl), 303);
  for (const c of cookies) response.cookies.set(c.name, c.value, c.options);
  return response;
}

/** CSRF guard for state-changing requests: the Origin must be this app. */
export function sameOrigin(config: AuthConfig, request: Request): boolean {
  const origin = request.headers.get('origin');
  return origin !== null && origin === new URL(config.baseUrl).origin;
}
