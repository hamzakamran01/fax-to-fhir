/**
 * Backend for frontend: browser code calls /api/v1/..., this handler adds the
 * staff access token (refreshing it when needed) and forwards to the API's /v1/...
 * Tokens never reach the browser. State-changing methods need a same-origin Origin.
 */
import { NextResponse, type NextRequest } from 'next/server';
import { configOrError, sameOrigin } from '@/lib/auth/http';
import {
  clearedCookie,
  freshSession,
  readSession,
  SESSION_COOKIE,
  sessionCookie,
} from '@/lib/auth/session';

export const dynamic = 'force-dynamic';

const SEGMENT = /^[A-Za-z0-9._~-]+$/;
const FORWARD_REQUEST_HEADERS = ['content-type', 'idempotency-key', 'if-match'];
const FORWARD_RESPONSE_HEADERS = ['content-type', 'etag', 'location'];

async function forward(request: NextRequest, path: string[]): Promise<NextResponse> {
  const config = configOrError();
  if (config instanceof NextResponse) return config;
  if (!path.every((segment) => SEGMENT.test(segment))) {
    return NextResponse.json({ detail: { reason: 'bad_path' } }, { status: 400 });
  }
  if (request.method !== 'GET' && !sameOrigin(config, request)) {
    return NextResponse.json({ detail: { reason: 'bad_origin' } }, { status: 403 });
  }
  const session = readSession(config, request.cookies.get(SESSION_COOKIE)?.value);
  const fresh = session ? await freshSession(config, session) : null;
  if (!fresh) {
    const response = NextResponse.json({ detail: { reason: 'signed_out' } }, { status: 401 });
    const cleared = clearedCookie(config, SESSION_COOKIE);
    response.cookies.set(cleared.name, cleared.value, cleared.options);
    return response;
  }

  const target = new URL(`v1/${path.join('/')}`, config.apiUrl);
  target.search = request.nextUrl.search;
  const headers = new Headers({ Authorization: `Bearer ${fresh.session.accessToken}` });
  for (const name of FORWARD_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const hasBody = !['GET', 'HEAD'].includes(request.method);
  const upstream = await fetch(target, {
    method: request.method,
    headers,
    body: hasBody ? request.body : undefined,
    // Node fetch needs half duplex to stream a request body.
    ...(hasBody ? { duplex: 'half' } : {}),
    cache: 'no-store',
  } as RequestInit);

  const response = new NextResponse(upstream.body, { status: upstream.status });
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) response.headers.set(name, value);
  }
  if (fresh.refreshed) {
    const updated = sessionCookie(config, fresh.session);
    response.cookies.set(updated.name, updated.value, updated.options);
  }
  return response;
}

type Context = { params: Promise<{ path: string[] }> };

export async function GET(request: NextRequest, context: Context) {
  return forward(request, (await context.params).path);
}
export async function POST(request: NextRequest, context: Context) {
  return forward(request, (await context.params).path);
}
export async function PUT(request: NextRequest, context: Context) {
  return forward(request, (await context.params).path);
}
export async function PATCH(request: NextRequest, context: Context) {
  return forward(request, (await context.params).path);
}
export async function DELETE(request: NextRequest, context: Context) {
  return forward(request, (await context.params).path);
}
