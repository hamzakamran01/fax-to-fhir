import { NextResponse, type NextRequest } from 'next/server';
import { configOrError, redirectTo } from '@/lib/auth/http';
import { safeReturnTo } from '@/lib/auth/pkce';
import {
  clearedCookie,
  freshSession,
  readSession,
  SESSION_COOKIE,
  sessionCookie,
} from '@/lib/auth/session';

export const dynamic = 'force-dynamic';

/**
 * Pages cannot set cookies, so a page whose access token is about to expire
 * redirects here; this refreshes the tokens and sends the browser back.
 */
export async function GET(request: NextRequest) {
  const config = configOrError();
  if (config instanceof NextResponse) return config;
  const returnTo = safeReturnTo(request.nextUrl.searchParams.get('returnTo'));
  const session = readSession(config, request.cookies.get(SESSION_COOKIE)?.value);
  const fresh = session ? await freshSession(config, session) : null;
  if (!fresh) {
    const signIn = `/auth/login?returnTo=${encodeURIComponent(returnTo)}`;
    return redirectTo(config, signIn, [clearedCookie(config, SESSION_COOKIE)]);
  }
  return redirectTo(
    config,
    returnTo,
    fresh.refreshed ? [sessionCookie(config, fresh.session)] : [],
  );
}
