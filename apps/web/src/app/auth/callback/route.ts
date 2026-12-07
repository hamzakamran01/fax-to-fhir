import { NextResponse, type NextRequest } from 'next/server';
import { configOrError, redirectTo } from '@/lib/auth/http';
import { exchangeCode } from '@/lib/auth/medplum';
import { sameToken } from '@/lib/auth/pkce';
import { clearedCookie, FLOW_COOKIE, readFlow, sessionCookie } from '@/lib/auth/session';

export const dynamic = 'force-dynamic';

/** Finish sign-in: check state, exchange the code with the PKCE verifier, start the session. */
export async function GET(request: NextRequest) {
  const config = configOrError();
  if (config instanceof NextResponse) return config;
  const params = request.nextUrl.searchParams;
  const flow = readFlow(config, request.cookies.get(FLOW_COOKIE)?.value);
  const clearFlow = clearedCookie(config, FLOW_COOKIE);
  const state = params.get('state') ?? '';
  const code = params.get('code') ?? '';
  if (!flow || !state || !sameToken(state, flow.state)) {
    return redirectTo(config, '/signin?error=state', [clearFlow]);
  }
  if (params.get('error') || !code) {
    return redirectTo(config, '/signin?error=denied', [clearFlow]);
  }
  try {
    const tokens = await exchangeCode(config, code, flow.verifier);
    const session = sessionCookie(config, { ...tokens, startedAt: Date.now() });
    return redirectTo(config, flow.returnTo, [clearFlow, session]);
  } catch {
    return redirectTo(config, '/signin?error=exchange', [clearFlow]);
  }
}
