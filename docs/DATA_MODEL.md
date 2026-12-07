# Data model

Source: [PRD section 9](PRD.md). Migrations (Alembic) arrive in Phase 1. This document is the target design; the migration files are the truth once they exist.

## 1. Application tables (Postgres)

Conventions: `id` is a UUIDv7 (time-ordered). All timestamps are `timestamptz` in UTC. No table stores a raw value in a column whose name would be logged; logs reference ids only.

| Table                        | Key columns                                                                                                                             | Notes                                                                                                         |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `inbound_documents`          | id, source, received_at, `sha256` UNIQUE, storage_key, page_count, state, priority, sla_due_at, state_version, assigned_to, assigned_at | `state` is `DocumentState`. `sha256` uniqueness is the dedupe.                                                |
| `pages`                      | document_id, page_no, sha256, quality_score, doc_type, doc_type_confidence, image_key, ocr_key                                          | PK `(document_id, page_no)`. OCR is cached by page `sha256`.                                                  |
| `jobs`                       | id, document_id, stage, stage_version, state, attempts, run_after, locked_by, locked_at, last_error                                     | UNIQUE `(document_id, stage, stage_version)` makes stages idempotent. Claimed with `FOR UPDATE SKIP LOCKED`.  |
| `extraction_runs`            | id, document_id, model, prompt_version, schema_version, ocr_engine, cost_usd, latency_ms, input_tokens, output_tokens                   | Reproducibility record.                                                                                       |
| `extracted_fields`           | run_id, field_path, value, confidence, page_no, bbox, validator_status, validator_detail                                                | `value` is PHI: never logged, encrypted column in production.                                                 |
| `patient_matches`            | document_id, segment_no, matcher_version, decision, best_fhir_id, best_score, candidates (JSON), search_truncated                       | One row per segment. decision: `existing`, `possible_duplicate`, `new`, `insufficient_data`. No demographics. |
| `review_tasks`               | document_id, state, assignee, approved_by, approved_at, reject_reason                                                                   | One open task per document.                                                                                   |
| `reviewer_edits`             | task_id, field_path, before, after, editor, edited_at                                                                                   | Feeds the eval set (labeled cases).                                                                           |
| `fhir_writes`                | `idempotency_key` UNIQUE, document_id, bundle_hash, state, attempts, response_ids, last_error                                           | One row per approval.                                                                                         |
| `outbox`                     | id, kind, payload, attempts, next_attempt_at, done_at                                                                                   | Written in the same transaction as the approval.                                                              |
| `audit_events`               | id, seq, actor, action, object_ref, detail, payload_hash, prev_hash, hash, created_at                                                   | Append-only, hash-chained. See below.                                                                         |
| `settings_flags`             | key, value, updated_by, updated_at                                                                                                      | Kill switch (`writes_paused`) and similar.                                                                    |
| `eval_runs` / `eval_results` | dataset_version, split, git_sha, prompt_version, metrics_json; per-document and per-field outcomes                                      |                                                                                                               |

### Audit hash chain

`hash = sha256(canonical_json([prev_hash, seq, actor, action, object_ref, detail, payload_hash, created_at]))`. Fields are encoded as one canonical JSON array (sorted keys, no whitespace, timestamps as UTC with microseconds) so field boundaries are unambiguous. The rules live in `packages/core/src/faxfhir_core/audit_chain.py`.

- The table is insert-only: triggers reject UPDATE, DELETE and TRUNCATE. In a real deployment the app role also gets no UPDATE or DELETE grant.
- `payload_hash` is a hash of the event payload, which is never stored, so the audit table holds no PHI. `detail` is a small stored map of non-PHI facts (states, stage, counts) whose keys are allow-listed in code.
- Appends are serialized with a transaction-scoped advisory lock, so concurrent writers cannot fork the chain, and a rolled-back transaction leaves no gap.
- `faxfhir-db verify-audit` recomputes the whole chain and exits non-zero on the first break (edited, deleted or inserted rows).

## 2. FHIR R4 resource mapping

All resources are written in **one transaction bundle** per approval. Every entry that could be created twice uses a conditional create (`request.ifNoneExist`) on a stable business identifier.

Identifier systems (placeholders under a project namespace until a real deployment chooses its own):

| System                           | Used for                                                                                                              |
| -------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `http://hl7.org/fhir/sid/us-npi` | Practitioner and Organization NPI                                                                                     |
| `urn:faxfhir:referral`           | ServiceRequest, Task, DocumentReference, CommunicationRequest business id (derived from the approval idempotency key) |
| `urn:faxfhir:document-sha256`    | DocumentReference content hash                                                                                        |
| payer-specific member id system  | Coverage.identifier                                                                                                   |

| Resource                                           | Holds                                                                                                                                                                        | Write rule                                                                                                     |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| **Patient**                                        | name, birthDate, gender, telecom, address, identifiers                                                                                                                       | If matched: reference the existing id, no write. If new: conditional create on `identifier=urn:faxfhir:patient | <uuid>`, where the uuid is minted once at approval and stored with the approval, so replays reuse it. Never conditional-create on name and DOB. |
| **Organization** (payer)                           | normalized payer name                                                                                                                                                        | Conditional create on the payer alias table id.                                                                |
| **Coverage**                                       | payor, subscriberId (member id), class group, beneficiary                                                                                                                    | Conditional create on `identifier` + patient.                                                                  |
| **Practitioner**                                   | referring provider                                                                                                                                                           | Conditional create on NPI.                                                                                     |
| **PractitionerRole** + **Organization** (practice) | provider at practice, phone, fax                                                                                                                                             | Conditional create on NPI + practice.                                                                          |
| **ServiceRequest**                                 | the referral: category referral, code (specialty or service), reasonCode (ICD-10-CM), priority, requester, subject, supportingInfo -> DocumentReference                      | Conditional create on `urn:faxfhir:referral`. The core clinical object.                                        |
| **DocumentReference** + **Binary**                 | the original fax and page range                                                                                                                                              | Conditional create on the content hash.                                                                        |
| **Task**                                           | clinic workflow status of the referral; focus = ServiceRequest; owner = intake team                                                                                          | Conditional create on `urn:faxfhir:referral`.                                                                  |
| **Provenance**                                     | target = every resource above; agent 1 = the AI pipeline as a Device (with version), agent 2 = approving Practitioner; entity = source DocumentReference; recorded, activity | Created for every write.                                                                                       |
| **CommunicationRequest** (P1)                      | missing-information request to the referrer                                                                                                                                  | Created when outreach is approved.                                                                             |

PRD correction applied here (see PLAN.md): the PRD lists conditional create only for Patient and Practitioner. Without it on ServiceRequest, DocumentReference and Task, a retry after a lost response would duplicate them.

ICD-10-CM codes use system `http://hl7.org/fhir/sid/icd-10-cm`. Priority maps `routine | urgent | stat` directly to `ServiceRequest.priority`.
