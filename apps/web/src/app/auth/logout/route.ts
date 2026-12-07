import { NextResponse } from 'next/server';
import { configOrError, redirectTo, sameOrigin } from '@/lib/auth/http';
import { clearedCookie, SESSION_COOKIE } from '@/lib/auth/session';

export const dynamic = 'force-dynamic';

/** Sign out (POST from a same-origin form only). */
export function POST(request: Request) {
  const config = configOrError();
  if (config instanceof NextResponse) return config;
  if (!sameOrigin(config, request)) {
    return NextResponse.json({ reason: 'bad_origin' }, { status: 403 });
  }
  return redirectTo(config, '/signin?signedOut=1', [clearedCookie(config, SESSION_COOKIE)]);
}
