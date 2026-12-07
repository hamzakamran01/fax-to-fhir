# ADR 0013: Web sign-in as a backend for frontend, tokens in a sealed cookie

- Status: accepted
- Date: 2026-12-07
- Deciders: Hamza Kamran

## Context

ADR 0012 made Medplum the staff identity provider and the API a verifier of Medplum access tokens. The review web app needs a sign-in flow, token refresh and a way to call the API. Reviewers see synthetic stand-ins for PHI, so the design must hold up as if the data were real: an XSS bug must not be able to steal tokens.

## Decision

- **Backend for frontend.** Next.js route handlers run the OAuth authorization code flow with PKCE (S256) against Medplum's public client `faxfhir-web`: `/auth/login` creates `state` and the verifier and sends the browser to Medplum; `/auth/callback` checks `state` in constant time, exchanges the code in-network and starts the session; `/auth/logout` ends it (same-origin POST only).
- **Tokens never reach browser JavaScript.** Access and refresh tokens live in an httpOnly, SameSite=Lax cookie sealed with AES-256-GCM. The key is derived per purpose with HKDF from `FAXFHIR_WEB_SESSION_SECRET`, so the short-lived sign-in flow cookie cannot be replayed as a session cookie. `Secure` is set whenever the app runs on https. `just medplum-bootstrap` creates the secret once in `infra/.env.web`, which only the web container loads.
- **API calls go through the server.** Browser code calls `/api/v1/...`, which adds the bearer token and forwards to the API's `/v1/...`. Path segments are restricted to a safe character set, and state-changing methods need an `Origin` equal to the app (CSRF). Server components call the API directly with the session token.
- **Refresh.** Access tokens live 15 minutes and are refreshed server-side one minute before expiry: in the API proxy, and for pages through a `/auth/refresh` redirect (pages cannot set cookies). A refresh that fails, or returns a different Practitioner, ends the session. A session ends after 12 hours regardless.
- **No Next.js `proxy.ts`.** It buffers request bodies and silently truncates them past 10 MB, which would corrupt fax uploads; refresh is done in route handlers instead.
- `returnTo` after sign-in accepts same-origin relative paths only (no open redirect).

## Alternatives considered

- **SPA with tokens in memory or localStorage**: simpler, but any XSS can read and exfiltrate tokens.
- **Server-side session store (Postgres or Redis)**: allows server-side revocation of web sessions, at the cost of another table or service. API role revocation is already instant (ADR 0012), so the sealed cookie is enough.
- **NextAuth (Auth.js)**: a sizable dependency for one provider; the flow above is about 300 lines with unit tests and RFC 7636 vectors.

## Consequences

- The cookie is about 3 KB; Medplum token size growth would need watching against the 4 KB cookie limit.
- Signing out ends the app session, not the Medplum browser session; a later sign-in may complete without a password prompt while the Medplum session lasts.
- Rotating `FAXFHIR_WEB_SESSION_SECRET` signs every staff member out, which is the intended effect.
