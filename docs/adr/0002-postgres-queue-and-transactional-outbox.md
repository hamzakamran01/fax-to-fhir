# ADR 0002: Postgres-backed job queue and transactional outbox

- Status: accepted
- Date: 2026-12-05
- Deciders: Hamza Kamran

## Context

Pipeline stages must survive crashes, retry with backoff and dead-letter poison documents (PRD section 7, reliability). FHIR writes must happen exactly once even when a worker is killed mid-write (50 crash tests, zero duplicates). The approval, its state change, its audit event and the intent to write must never diverge.

## Decision

- **Jobs** live in a Postgres `jobs` table. Workers claim with `SELECT ... FOR UPDATE SKIP LOCKED`, with a lease (`locked_at`) so a crashed worker's job becomes claimable again. `UNIQUE (document_id, stage, stage_version)` makes each stage idempotent.
- **Outbox**: the approval transaction inserts the `outbox` row together with the state change and audit event. A relay process reads the outbox and performs the FHIR write. If the relay crashes, the row is still there; the write is retried with the same idempotency key ([ADR 0007](0007-idempotency.md)).
- Implemented by hand (a few hundred lines, fully tested) rather than with Procrastinate.

## Alternatives considered

- **Redis + Celery or RQ**: a second stateful system; job state cannot commit in the same transaction as domain data, which is exactly the outbox problem.
- **Procrastinate** (Postgres-based): good library, but it owns its own connection and schema; committing the outbox row atomically with our domain writes and injecting crashes at precise points for the crash tests is harder to reason about.
- **Temporal**: excellent durability, too heavy for the scope.

## Consequences

- One fewer service to run and secure. Every piece of state is in one database and one backup.
- We own the queue code, so it needs thorough tests (lease expiry, retries, dead letter, concurrent claims).
- Throughput is far above the target volume (hundreds of faxes per month).
