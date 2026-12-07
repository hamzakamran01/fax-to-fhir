# ADR 0015: Exactly-once FHIR write: the original fax stays in FaxToFHIR's store, proven by crash tests

- Status: accepted
- Date: 2026-12-07
- Deciders: Hamza Kamran
- Supersedes: the "original fax is a FHIR Binary" point of [ADR 0014](0014-write-back-outbox-relay.md)

## Context

PLAN.md 3.7 asks for 50 forced worker kills mid-write with zero duplicate resources. ADR 0014 uploaded the original fax as a FHIR Binary before the transaction bundle and saved the returned `Binary/<id>` on the outbox row. Writing the crash tests showed that this step cannot be made exactly-once against Medplum 5.2.18 (each point probed live):

- Binary cannot be searched (`Cannot search on Binary resource type`), so a conditional create (`ifNoneExist`) is refused, inside a transaction too.
- There is no update-as-create: `PUT Binary/<chosen id>` answers 404.
- There is no type-level history (`GET Binary/_history` answers 404), so an orphan cannot be found afterwards.
- Inlining the fax as base64 in DocumentReference is refused at about 1 MB (`413 Request body too large`); synthetic degraded faxes are larger.

So a worker killed after Medplum stored the Binary and before our database saved its id leaves a duplicate Binary that nothing can find or clean up. Every other resource is already a conditional create.

## Decision

- **No FHIR Binary.** DocumentReference's attachment points at the original in FaxToFHIR's own content-addressed store, through the staff web origin: `{FAXFHIR_WEB_BASE_URL}/api/v1/documents/{id}/original`. It keeps `contentType`, `size` and the SHA-1 `hash`, so the bytes can be verified. The new API route serves the original to staff with `document:review`, with `Cache-Control: private, no-store`, `nosniff` and an inline disposition. The URL depends only on the document id and configuration, so the bundle is still deterministic.
- **The write is one request**: the transaction bundle, every entry conditional. A crash at any point leaves at most a replay. `BUNDLE_VERSION` is now 2; migration 0010 drops `fhir_writes.binary_reference`; `upload_binary` and the `FHIRBinaryStore` protocol are removed.
- **The lease is a relay setting** (default 5 minutes) and must outlast the FHIR request timeout, so a takeover never overlaps a dead worker's request still in flight.
- **A 200 transaction response whose entries failed is classified per entry.** Medplum's rate limiter answers HTTP 200 with every entry `429`. 429 and 5xx entries now retry like a 429 response; other failed entries are permanent. Before this, the response parser raised `ValueError` and the relay marked the write WRITE_FAILED. The live crash run found this.
- **Crash tests are part of the integration suite** (`apps/worker/tests/test_crash_writes.py`, `just crash-test`, `just crash-test-live`). Real worker processes are hard-killed (TerminateProcess or SIGKILL) at deterministic points: after the claim, with the transaction in flight, after the server committed (lost response), and after the response while recording success (held by a row lock). Random moments and double crashes are mixed in. A chaos FHIR endpoint in the test process holds requests at those points. Behind it sits either an in-memory conditional-create server that flags any non-conditional write, or the real Medplum.

## Alternatives considered

- **Keep the Binary and audit "possible orphan"**: the fax renders inside Medplum, but the duplicate is real and its id is unknowable, so it can never be removed.
- **Raise Medplum's body limit and inline the fax**: exactly-once and visible in Medplum, but every replay carries megabytes, Medplum's database grows with every fax, and a second FHIR server (HAPI, PLAN.md 5.1) has its own limits.
- **Upload the Binary after the bundle and patch DocumentReference**: moves the orphan window, does not close it.

## Consequences

- Exactly-once holds for every resource the write creates: 50 kills, zero duplicates against the fake server and against live Medplum 5.2.18, including a run throttled by Medplum's rate limiter.
- The fax does not render inside the Medplum UI; the DocumentReference link opens it in FaxToFHIR for signed-in staff. A receiving EHR that wants the bytes fetches them with a staff credential or a future service credential.
- `FAXFHIR_WEB_BASE_URL` must be the staff web origin users actually reach, or the link is dead. It is configuration, not data: changing it changes the bundle hash of later writes, while conditional creates still prevent duplicates.
- The original's retention now matters for the FHIR record too: deleting an original under the retention policy breaks the link. The retention work (SECURITY.md) has to keep originals of written documents, or replace the link with a tombstone.
