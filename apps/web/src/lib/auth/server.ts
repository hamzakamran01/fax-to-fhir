/** Server-component helpers: the signed-in staff member and API calls on their behalf. */
import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';
import { readAuthConfig } from './config';
import { needsRefresh, readSession, SESSION_COOKIE, type Session } from './session';

export interface Me {
  practitioner: string;
  role: 'coordinator' | 'supervisor' | 'admin';
  permissions: string[];
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly reason: string,
  ) {
    super(`API answered HTTP ${status} (${reason})`);
  }
}

/** The session for this page, or a redirect to sign in or to refresh the tokens. */
export async function requireSession(returnTo: string): Promise<Session> {
  const config = readAuthConfig();
  const session = readSession(config, (await cookies()).get(SESSION_COOKIE)?.value);
  const back = encodeURIComponent(returnTo);
  if (!session) redirect(`/auth/login?returnTo=${back}`);
  if (needsRefresh(session)) redirect(`/auth/refresh?returnTo=${back}`);
  return session;
}

export async function apiGet<T>(session: Session, path: string): Promise<T> {
  const config = readAuthConfig();
  const response = await fetch(new URL(path.replace(/^\//, ''), config.apiUrl), {
    headers: { Authorization: `Bearer ${session.accessToken}` },
    cache: 'no-store',
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: { reason?: string } };
    throw new ApiError(response.status, body.detail?.reason ?? 'unknown');
  }
  return (await response.json()) as T;
}
