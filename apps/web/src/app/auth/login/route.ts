import { NextResponse, type NextRequest } from 'next/server';
import { configOrError } from '@/lib/auth/http';
import { authorizeUrl } from '@/lib/auth/medplum';
import { codeChallenge, randomToken, safeReturnTo } from '@/lib/auth/pkce';
import { flowCookie } from '@/lib/auth/session';

export const dynamic = 'force-dynamic';

/** Start sign-in: remember state and verifier in a sealed cookie, send the browser to Medplum. */
export function GET(request: NextRequest) {
  const config = configOrError();
  if (config instanceof NextResponse) return config;
  const state = randomToken();
  const verifier = randomToken(48);
  const flow = flowCookie(config, {
    state,
    verifier,
    returnTo: safeReturnTo(request.nextUrl.searchParams.get('returnTo')),
    startedAt: Date.now(),
  });
  const response = NextResponse.redirect(authorizeUrl(config, state, codeChallenge(verifier)), 303);
  response.cookies.set(flow.name, flow.value, flow.options);
  return response;
}
