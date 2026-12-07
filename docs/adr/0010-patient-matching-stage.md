# ADR 0010: Patient matching as a read-only stage against the EHR

- Status: accepted
- Date: 2026-12-07
- Deciders: Hamza Kamran

## Context

PRD F7 asks whether each referral is about a patient the clinic's EHR already has. A wrong "existing" merges two people's records, so precision comes first (target >= 98%). The matcher itself (weighted Jaro-Winkler features, task 2.7 part 1) is pure code. This ADR covers where it runs, how candidates are found, what is stored, and how the worker authenticates to Medplum.

## Decision

- **Own stage, no new state.** `match` runs between `validate` and `route` on `VALIDATED` documents and does not change the state (the state machine has no `MATCHED`). Validate enqueues match; match enqueues route; route refuses a segment without a match row.
- **Per segment.** A packet can hold two patients, so each extraction segment gets one `patient_matches` row (migration 0006): decision, matcher version, best candidate id and score, and every scored candidate as JSON (`fhir_id`, `score`, per-feature similarities). No demographics are stored; the data model's one-row-per-candidate sketch became one JSON column per segment because candidates are always read together.
- **Blocking queries** (`faxfhir_core.patient_search`), each `_count=50` with `_revinclude=Coverage:beneficiary`: exact birth date; birth date with day and month swapped; family-name prefix (3 letters) plus given initial; the same with names swapped. A full page is stored as `search_truncated`.
- **`insufficient_data` decision.** Without a birth date or a usable family name the stage does not search and records `insufficient_data`; route sends it to `NEEDS_ATTENTION`. Recording `new` there would invite a duplicate patient.
- **Fail loud.** A FHIR timeout, 429 or 5xx fails the job, which retries with backoff and finally dead-letters. The stage never records `new` because a search could not run.
- **Read-only, human-approved.** Matching only searches. The bundle builder references an existing Patient only after a human approves (ADR 0007).
- **Auth.** OAuth2 client credentials for a `faxfhir-worker` client application in a dedicated Medplum project, `FaxToFHIR EHR (local)`, so synthetic clinic data never lands in the super admin project. `just medplum-bootstrap` creates both idempotently and writes the credentials to gitignored `infra/.env.medplum`, which compose loads for the worker. Without credentials the match stage is not registered and documents wait at it.
- **Audit and logs.** One `patient_match.decided` audit event per segment (decision and candidate count in `detail`, candidates only hashed). Search logs carry resource type, status, count and duration, never parameters.

## Alternatives considered

- **Match inside validate or route** (the original ARCHITECTURE.md note): mixes network I/O into stages that are pure database work today, and a FHIR outage would block validation results from being stored.
- **Medplum `Patient/$match`**: server-specific scoring that the reviewer cannot explain and the eval cannot tune; HAPI FHIR (ADR 0003 second adapter) scores differently.
- **Fuzzy server-side search (`:contains`, phonetic)**: not portable across FHIR servers, and the birth date query already catches spelling errors.

## Consequences

- Patient matching adds up to four FHIR searches per segment to the pipeline latency budget; they run sequentially today and can run concurrently if p95 needs it.
- A record whose name prefix and birth date are both misread is not found and the referral is treated as a new patient; the reviewer still sees demographics before approving. The eval (2.8) measures this on the degraded tier.
- Matcher thresholds are still code defaults (`faxfhir_core.matching.Thresholds`); moving them into the versioned thresholds file is part of tuning in 2.8. `MATCHER_VERSION` must be bumped with any scoring or blocking change.
