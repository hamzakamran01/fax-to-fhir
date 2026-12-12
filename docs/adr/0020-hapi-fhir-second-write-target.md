# ADR 0020: HAPI FHIR as a second write target

- Status: accepted
- Date: 2026-12-12
- Deciders: Hamza Kamran

## Context

ADR 0003 made Medplum the EHR target and promised HAPI FHIR as a second adapter (PRD F17) to show that the write path depends on FHIR R4, not on one server. Two things differ between the servers:

- **Authentication.** Medplum issues OAuth tokens to the worker's client. HAPI's JPA starter has no login; real deployments put it behind a gateway or on a private network.
- **Staff identity.** Medplum is also the staff identity provider (ADR 0012), so Provenance and CommunicationRequest reference the approver as `Practitioner/<id>`. That resource does not exist on HAPI, and HAPI enforces referential integrity on write, so the same bundle would be refused.

A live probe also showed how HAPI handles two overlapping first writes of the same conditional bundle (a lease takeover while the first send is still in flight): it keeps one copy and answers **409 Conflict** to the others. The shared client treated 409 as a permanent error, which would have failed a write that had in fact succeeded.

## Decision

- One shared REST client, `faxfhir_platform.fhir.http.FHIRHttpClient`, owns search, transactions, error classification, logging and tracing. `MedplumClient` adds client-credentials tokens; `HapiClient` adds an optional static bearer token (`FAXFHIR_HAPI_BEARER_TOKEN`) for a gateway.
- `FAXFHIR_FHIR_TARGET` (`medplum` by default, or `hapi`) picks the server the worker both searches (patient matching) and writes to. An unknown value raises at startup instead of guessing.
- Adapters declare `hosts_staff_identity`. When it is false, bundles reference staff logically: `{"type": "Practitioner", "identifier": {"system": "urn:faxfhir:staff-practitioner", "value": "<id>"}}`. The default stays literal, so Medplum bundles are byte-for-byte unchanged and `BUNDLE_VERSION` stays `2`; `fhir_writes.fhir_server` records which server each write went to.
- **409 is retryable**, like 429 and 5xx. Every entry is a conditional create, so a retry after a conflict is a replay that creates nothing.
- Compose gets an optional `hapi` profile (`hapiproject/hapi:v8.6.0-1`, in-memory H2, 127.0.0.1:8090); `just hapi-up` waits for `/fhir/metadata` because the image is distroless and has no shell for a healthcheck. `just test-hapi` runs the live contract tests.

## Alternatives considered

- **Turn off HAPI's referential integrity check**: hides the problem; the approver reference would dangle on every write.
- **Create a Practitioner for each staff member on HAPI**: copies identity data into a second server and needs its own sync; a logical reference says exactly what is known.
- **Run the 50-kill crash suite against HAPI**: the chaos harness pauses on Medplum's token request, which HAPI does not have. The live contract tests cover the cases that matter for HAPI (replay, replay races, overlapping first writes) directly; extending the harness is a follow-up.

## Consequences

- The relay, outbox, Provenance and audit trail are shared by both targets; only transport and the staff reference differ.
- Staff sign-in and the MCP server's patient search stay on Medplum even when writes go to HAPI.
- HAPI data is in memory: it is an adapter proof, not a second EHR to keep.
- Verified: unit tests for both adapters and target selection; relay integration test for the logical reference; live HAPI contract tests (replay creates nothing, six racing replays create nothing, four overlapping first writes leave one copy with the losers retrying, the matcher finds a written patient, outreach replay); live Medplum contract tests unchanged.
