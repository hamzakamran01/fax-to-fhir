# ADR 0017: Public demo on one VM behind Caddy, set up before any port opens

- Status: accepted
- Date: 2026-12-11
- Deciders: Hamza Kamran

## Context

PRD section 8 and PLAN 3.9 ask for a clickable public demo on one small instance, with TLS and synthetic data, at demo-cut cost. The local compose stack binds every port to 127.0.0.1 and uses `http://localhost` URLs, Medplum's documented super admin password, open self-registration and no staff accounts. A public deploy changes three things at once: browsers reach Medplum (staff sign-in is Medplum's PKCE flow, ADR 0012 and 0013), the token issuer becomes a public URL, and anything left at a default is reachable from the internet.

Three facts found while rehearsing on a fresh Medplum 5.2.18 shaped the design:

- With `MEDPLUM_REGISTER_ENABLED=false`, Medplum refuses `auth/newproject` even for the super admin ("Registration is disabled"), so the project cannot be created on a closed server.
- Medplum rate-limits `/auth` and `/oauth2` per client address (`defaultAuthRateLimit`); a setup run signs in about a dozen times a minute and gets HTTP 429 with a `RateLimit: "requests";r=0;t=N` header.
- Caddy's `query` log filter has no wildcard, so OAuth `code` and `state` values reached the access log until a regexp filter replaced every query string.

## Decision

- **Compose overlay, not a second stack.** `infra/docker-compose.demo.yml` changes only public URLs and adds services. Local, CI and demo run the same images and the same base file.
- **Caddy 2.10 as the only public entry point** (ports 80 and 443, automatic Let's Encrypt). Three hostnames under `DEMO_DOMAIN`: `app.` (review app), `fhir.` (Medplum API and OAuth, the token issuer) and `ehr.` (Medplum sign-in and admin pages). The API, worker, databases and object store have no public route; the browser reaches the API only through the web app's proxy, which keeps its same-origin check. HSTS, nosniff, frame denial, a strict referrer policy, no `Server` header; access logs drop headers and every query string.
- **Setup before exposure.** `just demo-init` builds, starts everything except Caddy with Medplum's self-registration on, replaces the super admin password (`faxfhir-demo secure-admin`, idempotent), creates the project and sign-in clients for the public callback URL (`faxfhir-medplum-bootstrap`), recreates Medplum with registration off, creates the demo coordinator and supervisor with roles (`faxfhir-demo staff`), and starts Caddy last. Rerunning it is the update path; it stops Caddy for the window in which registration is on.
- **Secrets stay in a tools container.** Only `demo-admin` (profile `tools`, never a running service) sees the Medplum admin and demo passwords. `infra/scripts/demo_env.py` writes the VM's `infra/.env` with a fresh random value for every placeholder.
- **Setup clients retry 429** after `Retry-After` or the `RateLimit` window (capped at 60 s, five retries). Only refused requests are retried, so nothing is applied twice.
- **Demo identities are synthetic** (`demo.coordinator@example.com`, `demo.supervisor@example.com`) with one shared password shown to visitors. Everything they can see or write is synthetic.

## Alternatives considered

- **Kubernetes, ECS or a PaaS**: more moving parts and cost than a demo needs; the PRD names one small instance. The Terraform module (PLAN 5.4) can target the same overlay later.
- **nginx with certbot**: two processes and a renewal timer where Caddy renews on its own.
- **Exposing the API directly**: a second public surface and CORS for the browser; the web proxy already holds tokens server side (ADR 0013).
- **One hostname with path routing to Medplum**: Medplum's server and app expect their own origins; separate hostnames keep its redirects and CORS untouched.
- **Creating the Medplum project with a direct FHIR `Project` write as super admin**: bypasses Medplum's own project setup (memberships, defaults); a short closed window with registration on uses the supported path.

## Consequences

- The owner provides a VM, a domain with three DNS records and the `OPENAI_API_KEY` for live extraction; [DEPLOY.md](../DEPLOY.md) is the runbook. Without the key, faxes stop before extraction, as locally.
- Rehearsed end to end on this machine with `DEMO_DOMAIN=demo.localhost` (Caddy's internal CA): fresh volumes, `demo-init` steps, PKCE sign-in through Caddy to `/v1/me` as the demo coordinator with Secure httpOnly cookies, cross-origin POST refused, default admin password refused, self sign-up refused, seeding through the signed webhook.
- Visitors share one demo account per role, so the demo needs a periodic reset (volumes down and `demo-init`) if it stays up for long.
- Medplum's admin pages are public at `ehr.`; they are behind the rotated super admin password and the demo staff have project-level access only.
