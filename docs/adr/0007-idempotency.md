# ADR 0007: Idempotency strategy

- Status: accepted
- Date: 2026-12-05
- Deciders: Hamza Kamran

## Context

Requirement: no duplicate patients, referrals or documents under retries and crashes (50 forced crash tests, zero duplicates). Every external effect must be idempotent or guarded.

## Decision

Four layers:

1. **Document dedupe**: SHA-256 of the received file; `inbound_documents.sha256` is UNIQUE; insert with `ON CONFLICT DO NOTHING`. A re-sent fax is acknowledged and not processed twice.
2. **Stage idempotency**: jobs are unique per `(document_id, stage, stage_version)`; stage outputs are written with upserts keyed the same way; object keys are content-addressed.
3. **Approval idempotency key**: one key per approval (UUID minted when the reviewer approves, stored on `fhir_writes` with a UNIQUE constraint). A double-click or a retried request returns the existing write.
4. **FHIR side**:
   - One **transaction bundle** per approval: all or nothing.
   - **Conditional create** (`ifNoneExist`) on **every** entry using stable business identifiers: Patient (minted patient id or the matched existing id), Practitioner (NPI), Organization (NPI or payer id), Coverage, ServiceRequest, Task and CommunicationRequest (`urn:faxfhir:referral|<key>`), DocumentReference (content hash). Provenance targets the same resources.
   - Replaying a bundle after a lost response therefore creates nothing new.

## Alternatives considered

- **Client-side "check then create"**: race conditions between check and create.
- **Relying on the HTTP layer (Idempotency-Key header)**: not part of FHIR and not supported uniformly by servers.
- **Conditional create only on Patient and Practitioner (as the PRD states)**: a lost response would duplicate ServiceRequest, DocumentReference and Task. Rejected; see PLAN.md C2.

## Consequences

- Every FHIR resource we create carries a business identifier we control.
- Crash tests kill the relay at each step (before send, after send before commit, after commit) and assert resource counts.
- Matching must decide "existing patient" before the bundle is built; the bundle never guesses.
