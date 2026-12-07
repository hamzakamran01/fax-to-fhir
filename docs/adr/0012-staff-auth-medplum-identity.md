# ADR 0012: Staff identity from Medplum, roles in the application database

- Status: accepted
- Date: 2026-12-07
- Deciders: Hamza Kamran

## Context

PRD F8 and SECURITY.md section 3 need staff roles (coordinator, supervisor, admin), short-lived tokens, and an approver identity that can be named in every FHIR Provenance. Options were app-owned password auth, a separate OIDC server (Keycloak), or Medplum, which already runs as the EHR and is an OAuth 2.0 and OpenID Connect server.

## Decision

- **Identity: Medplum.** A staff member is a Medplum `Practitioner` user in the project `FaxToFHIR EHR (local)`. The web app signs in with OAuth authorization code plus PKCE through a dedicated public client, `faxfhir-web` (created by `just medplum-bootstrap`, PKCE required, 15-minute access tokens, redirect to the web callback). The app stores no passwords.
- **Verification in the API** (`faxfhir_api.auth`): ES384 signature against Medplum's JWKS (cached, refetched on an unknown key id at most once a minute), issuer, expiry (30 s leeway), `client_id` in the allow-list (`FAXFHIR_AUTH_CLIENT_IDS`) and a `Practitioner/` profile. Worker tokens (a `ClientApplication` profile) and tokens issued to any other client are refused. The issuer is the browser-facing URL; the JWKS is fetched over the internal network.
- **Roles: application database** (`staff_roles`, keyed by Practitioner id). Medplum project admin and access policies stay about FHIR data access; workflow roles are ours, audited in the hash chain (`staff.role_granted`, `staff.role_revoked`), and read on every request, so revocation is immediate. `faxfhir-staff` (or `just staff`) manages them until an admin screen exists.
- **Permissions, not roles, in routes** (`faxfhir_core.rbac`): routes depend on `require(Permission.X)`. Supervisor is a superset of coordinator. Admin manages configuration and staff but cannot review, approve or upload (separation of duties).
- **Attribution**: the authenticated actor is `Practitioner/<id>`, used in audit events now and as the Provenance agent when writes land (3.5).
- **Failure shape**: 401 (with `WWW-Authenticate: Bearer`) or 403 or 503, body is a reason code only. Tokens and claims are never logged.
- The temporary unauthenticated upload switch (`FAXFHIR_ALLOW_UNAUTHENTICATED_UPLOAD`) is removed.

## Alternatives considered

- **App-owned passwords and JWTs**: more security surface we would own (hashing, reset, lockout, rotation), and a second identity to link to a Practitioner for Provenance.
- **Keycloak**: the standard enterprise pattern, but another heavy service and configuration for no gain at this scale; a hosted deployment can still put an OIDC provider in front of Medplum.
- **Roles from Medplum access policies or project admin flag**: couples workflow permissions to FHIR permissions and is not audited in our chain.

## Consequences

- Sign-in depends on Medplum being up; the API answers 503 for staff routes when auth is not configured or the JWKS cannot be fetched.
- One indexed database read per staff request for the role; acceptable at review-queue volumes, and it buys instant revocation.
- Refresh tokens stay with the web client (3.1 web sign-in); the API only sees access tokens.
