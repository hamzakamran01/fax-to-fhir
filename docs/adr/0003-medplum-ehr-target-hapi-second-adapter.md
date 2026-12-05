# ADR 0003: Medplum as EHR target, HAPI FHIR as second adapter

- Status: accepted
- Date: 2026-12-05
- Deciders: Hamza Kamran

## Context

The project must prove FHIR R4 write-back end to end against something that behaves like a clinic EHR, runnable locally and in a demo, without vendor contracts.

## Decision

- **Medplum** (Apache-2.0, FHIR R4, OAuth 2.0, SMART on FHIR, access policies, admin UI) self-hosted via Docker Compose, pinned to `5.2.18`, following Medplum's own `docker-compose.full-stack.yml` (Postgres 16, Valkey 8.1).
- All FHIR access goes through the `FHIRAdapter` Protocol in `packages/core`. The adapter only exposes `search` and `transact(bundle, idempotency_key)`.
- **HAPI FHIR** becomes the second adapter in Phase 5 (F17) to prove portability.

## Alternatives considered

- **HAPI FHIR first**: solid reference server but no built-in auth, access policies or admin UI, so the demo shows less.
- **Vendor sandboxes (Epic, Cerner)**: write access needs app registration and approvals; read-only checks remain a P2 option.
- **Cloud FHIR services (AWS HealthLake, Google, Azure)**: cost and setup for a demo; adapter keeps the door open.

## Consequences

- The demo shows created Patient, ServiceRequest, DocumentReference and Provenance in a real FHIR UI.
- Medplum adds three containers (server, app, Postgres, plus Valkey). Its first start seeds an admin user; credentials are documented in the README and must be changed for any shared deployment.
- Adapter tests run against Medplum in integration tests; unit tests use a fake adapter.
