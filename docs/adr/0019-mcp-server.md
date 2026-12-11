# ADR 0019: MCP server as a credential-less proxy, with approval-gated writes

- Status: accepted
- Date: 2026-12-11
- Deciders: Hamza Kamran

## Context

PRD F14 asks for an MCP tool server so staff can work the referral queue from Claude Desktop, an IDE or any MCP client: `search_patient`, `list_review_queue`, `get_referral_draft` and `request_missing_info`, least privilege, OAuth-scoped, with write tools requiring an approval token. An assistant connected to clinical data is a new path for PHI to leave the system and for a model to cause a write, so the design has to keep every existing guarantee: only a human approves a write, roles are checked on every request, every write is idempotent and audited, and logs never hold PHI.

Facts that shaped the design (MCP Python SDK 2.3.0, Medplum 5.2.18):

- The SDK can act as an OAuth protected resource (RFC 9728 metadata, `WWW-Authenticate` with `resource_metadata`) given a token verifier; it does not need to be an authorization server.
- Medplum publishes OAuth metadata, supports PKCE and dynamic client registration, and issues tokens whose `client_id` names the client application.
- On protocol 2026-07-28 connections a server cannot send requests to the client in the middle of a tool call; it returns an `input_required` result and the client retries with the answers. Handshake-era connections use `elicitation/create`.

## Decision

- **No credentials of its own.** The MCP server holds no database, object store or FHIR credentials. Every tool call forwards the caller's Medplum access token: to the FaxToFHIR API, which checks the role, applies idempotency and writes the audit chain, or for `search_patient` straight to Medplum's FHIR API, so the EHR's own access policy and audit apply. A compromised MCP server can do no more than the signed-in user.
- **OAuth through Medplum.** Over HTTP the server is a protected resource whose authorization server is Medplum. Bootstrap registers a public PKCE client `faxfhir-mcp` (15-minute tokens); the API accepts tokens from it and from the web client only, so a dynamically registered client is refused. The token verifier asks the API (`GET /v1/me`), keeping one implementation of signature, issuer, client and role checks, and caches the answer for 30 seconds by token hash.
- **Scopes are RBAC permissions.** Medplum does not issue per-application scopes, so the caller's FaxToFHIR permissions are the token's scopes and each tool requires one: `queue:view` for the queue, `document:review` for drafts and patient search, `outreach:request` for the write tool.
- **Minimum necessary output.** No OCR text, evidence boxes or page images. Patients come back as id, name, birth date and gender, at most ten, and a search needs a family name plus a given name or birth date.
- **Writes take two calls and an approval token.** `request_missing_info` without a token returns the drafted letter and an HMAC token bound to the user, document, segment, items, letter hash, request id and a ten-minute expiry. The second call must present it; the server re-drafts the letter and refuses if anything changed, asks the person to confirm when the client supports elicitation (both protocol generations), and submits with the bound request id as the idempotency key. The request still only records an intent: staff print and fax the letter, and the outreach relay writes the CommunicationRequest (ADR 0018).
- **Logs.** The shared redacting JSON logger, with tool name, outcome and count only; `httpx` stays at WARNING because a search URL holds a name and birth date; on stdio, logs go to stderr.

## Alternatives considered

- **MCP server with its own service account and database access**: simpler calls, but every request would act with more rights than the user and a second place would need RBAC and audit.
- **A write tool that only needs the client's own tool-approval prompt**: the approval happens in a client we do not control and may be auto-accepted; the token binds the exact content and identity, and the confirmation is asked again by the server.
- **Approval in the web app only (MCP prepares, staff click Approve there)**: strongest separation, but it leaves the PRD's assistant workflow half done. The Missing info tab remains the place staff fax from, so a human still acts before anything leaves the clinic.
- **Verifying JWTs in the MCP server**: duplicates the API's checks and still needs the role from the database.

## Consequences

- Positive: the assistant path inherits every server-side guarantee; RBAC, idempotency, audit and the kill switch are enforced in one place.
- Positive: works with any MCP client that does OAuth with a pre-registered client id, on either protocol generation.
- Negative: one extra API call per new token (cached), and role changes apply within 30 seconds rather than at once.
- Negative: the audit chain records the staff member, not which application acted for them. Recording the token's `client_id` in audit details is a follow-up.
- Negative: MCP clients must be configured with the `faxfhir-mcp` client id and a redirect URI registered in bootstrap; dynamic registration is deliberately not accepted.
