# ADR 0014: Approval write-back through an outbox relay, conditional bundles and a kill switch

- Status: accepted
- Date: 2026-12-07
- Deciders: Hamza Kamran

## Context

PRD F8 to F10: a reviewer approves an extracted referral, and only then is it written to the EHR as FHIR R4, with Provenance and an audit trail. ADR 0002 chose a transactional outbox and ADR 0007 chose conditional creates. This ADR fixes the remaining design: what an approval stores, how the relay sends it, how replays stay safe when a response is lost, and how an operator stops all writes at once.

## Decision

- **Approval is the only trigger.** `approve` moves a document from READY_FOR_REVIEW or NEEDS_ATTENTION to APPROVED and, in the same transaction, inserts one `fhir_writes` row keyed by the client's `Idempotency-Key`. The row stores the approved values (model output plus reviewer edits) and the patient choice per segment, so later edits cannot change what was approved. Replaying the key returns the earlier result; another key on an approved document is refused. The reviewer's `state_version` guards against approving a stale view.
- **Patient choice is explicit.** The matcher's existing patient is the default; a possible duplicate has no default and must be chosen from the matcher's candidates; a new patient needs given name, family name and birth date.
- **One transaction bundle per approval**, rebuilt deterministically on every attempt (`faxfhir_core.fhir_bundle`, `BUNDLE_VERSION`): Device (the pipeline), Patient (new only), DocumentReference, payer Organization and Coverage, Practitioner, practice Organization and PractitionerRole, ServiceRequest, Task and Provenance. Every entry is a POST with `ifNoneExist` on a business identifier; fullUrls are uuid5 values derived from the key. Provenance has no identifier, so it is made conditional on a meta tag `urn:faxfhir:approval|<key>`.
- **The original fax is a FHIR Binary**, uploaded once before the first send; its reference is saved on the row so retries never upload it again. DocumentReference carries its size and SHA-1 (FHIR `Attachment.hash`). **Superseded by [ADR 0015](0015-exactly-once-write-original-in-own-store.md)**: a Binary cannot be created exactly-once on Medplum, so the original now stays in FaxToFHIR's store and DocumentReference links to it.
- **Dedicated relay loop** in the worker, not the job queue: each round it claims the oldest due row with `FOR UPDATE SKIP LOCKED` (or a `sending` row whose 5 minute lease expired), moves the document to WRITING, reads the kill switch again immediately before sending, then sends. Success stores resource ids, created and existing counts and the bundle hash, moves the document to WRITTEN and appends `fhir.written` to the audit chain.
- **Failure classes.** 429, 5xx and transport errors retry with full jitter backoff (2 s base, 5 min cap, 8 attempts). Other 4xx and bundle errors fail at once. Exhaustion or a permanent error marks the row failed, the document WRITE_FAILED and audits `fhir.write_failed`. A supervisor can retry (`fhir.write_retry_requested`).
- **Kill switch.** `writes_paused` (feature flag, fails closed, audited) is checked before claiming and again right before sending. When it flips mid-attempt the claim is released and the attempt is given back. The worker polls at most every second, so no new write starts more than about a second after a pause. A write already on the wire finishes.

## Alternatives considered

- **Send the bundle from the API request**: no retries, and a timeout leaves the reviewer guessing whether the record exists.
- **Reuse the pipeline job queue**: a pause would burn attempts and dead-letter writes; a separate loop can hold writes indefinitely without cost.
- **Inline the PDF as base64 in DocumentReference**: bloats every replay and the bundle hash; the Binary is uploaded once.
- **Read-before-write search instead of conditional creates**: two round trips and a race window; conditional creates make the server enforce uniqueness inside the transaction.

## Consequences

- A lost response is harmless: the replay creates nothing and returns the same ids (verified live against Medplum 5.2.18 and in the contract test `test_transaction_replay_creates_nothing_new`).
- Conditional create depends on the server's search index for each identifier system; a second adapter (HAPI) must pass the same contract test.
- An orphan Binary was possible (a crash between upload and saving its id); ADR 0015 removed the Binary.
- Changing the mapping changes `BUNDLE_VERSION`; rows store the version they were written with.
