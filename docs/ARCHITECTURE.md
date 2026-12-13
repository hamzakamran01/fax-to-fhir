# Architecture

Status: Phase 0 (foundation). Source of truth for scope: [PRD.md](PRD.md). Decisions: [adr/](adr/).

## 1. Principles

1. **Deterministic pipeline, bounded AI.** Each stage has one job, typed inputs and outputs, and its own tests. LLMs extract and explain; code validates and decides ([ADR 0004](adr/0004-deterministic-pipeline-bounded-llm.md)).
2. **Humans own every write.** No model output ever triggers an EHR write. Only a named human approval moves a document to `WRITING`.
3. **Exactly-once effects.** Idempotency keys, conditional creates, a transactional outbox and FHIR transaction bundles ([ADR 0007](adr/0007-idempotency.md)).
4. **Standards first.** FHIR R4 and US identifier systems, so any FHIR server is a target ([ADR 0003](adr/0003-medplum-ehr-target-hapi-second-adapter.md)).
5. **Model and vendor agnostic.** Ports and adapters: `packages/core` defines Protocols, apps implement them ([ADR 0005](adr/0005-llm-provider-abstraction.md), [ADR 0006](adr/0006-ocr-textract-with-local-fallback.md)).
6. **PHI never leaves its lane.** No PHI in logs or traces; minimum necessary data to models ([SECURITY.md](SECURITY.md)).

## 2. Components

```mermaid
flowchart LR
  subgraph Sources
    FAX[eFax webhook]
    EMAIL[Email-to-PDF]
    UP[Upload / simulator]
  end

  subgraph FaxToFHIR
    API[Ingest API<br/>FastAPI]
    PG[(App Postgres<br/>documents, jobs,<br/>outbox, audit)]
    S3[(Object storage<br/>SeaweedFS / S3)]
    W[Pipeline workers<br/>prepare, classify, OCR,<br/>extract, validate, match, route]
    OB[Outbox relay<br/>FHIR writer]
    WEB[Review app<br/>Next.js]
    MCP[MCP server<br/>P1]
  end

  subgraph External
    LLM[LLM provider<br/>OpenAI / Bedrock]
    OCR[OCR provider<br/>Textract / local]
    NPPES[NPPES NPI Registry]
    EHR[(FHIR server<br/>Medplum / HAPI)]
  end

  FAX & EMAIL & UP --> API
  API --> S3
  API --> PG
  PG <--> W
  W --> S3
  W --> OCR
  W --> LLM
  W --> NPPES
  W -- patient search, read-only --> EHR
  WEB <--> API
  API -- approval inserts outbox row --> PG
  PG --> OB
  OB -- transaction bundle --> EHR
  MCP --> API
```

| Component            | Code                         | Responsibility                                                                                                                                                                                            |
| -------------------- | ---------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Ingest API           | `apps/api`                   | Webhooks (signature verified), uploads, email ingest, SHA-256 dedupe, storage, creates the document and enqueues the first job. Also serves the review app's API and records approvals.                   |
| Pipeline workers     | `apps/worker`                | One module per stage. Each stage is an idempotent job keyed by `(document_id, stage, stage_version)`.                                                                                                     |
| Job queue and outbox | Postgres                     | `SELECT ... FOR UPDATE SKIP LOCKED`, retries with backoff, dead letter, outbox rows committed in the same transaction as state changes ([ADR 0002](adr/0002-postgres-queue-and-transactional-outbox.md)). |
| Object storage       | SeaweedFS locally, S3 in AWS | Originals, page images, OCR JSON. Content-addressed keys.                                                                                                                                                 |
| FHIR server          | Medplum (self-hosted)        | Acts as the clinic EHR. HAPI FHIR is the second adapter (P2).                                                                                                                                             |
| Review app           | `apps/web`                   | Staff sign-in (PKCE, backend for frontend, ADR 0013), queue, side-by-side evidence viewer, approve and reject, ops dashboard.                                                                             |
| MCP server           | `apps/mcp`                   | Least-privilege staff tools over OAuth (P1).                                                                                                                                                              |
| Shared domain        | `packages/core`              | Schemas, state machine, provider Protocols. No I/O.                                                                                                                                                       |
| Evals                | `evals/`                     | Synthetic data generator, runner, metrics, HTML report, CI gate.                                                                                                                                          |

## 3. Document state machine

Defined in `packages/core/src/faxfhir_core/state.py` and tested. Every transition writes an audit event.

```mermaid
stateDiagram-v2
  [*] --> RECEIVED
  RECEIVED --> PREPARED
  PREPARED --> CLASSIFIED
  CLASSIFIED --> EXTRACTED
  EXTRACTED --> VALIDATED
  VALIDATED --> READY_FOR_REVIEW
  VALIDATED --> NEEDS_ATTENTION
  RECEIVED --> NEEDS_ATTENTION: unreadable, needs re-fax
  PREPARED --> NEEDS_ATTENTION
  CLASSIFIED --> NEEDS_ATTENTION: model failed twice
  EXTRACTED --> NEEDS_ATTENTION
  READY_FOR_REVIEW --> APPROVED: human
  READY_FOR_REVIEW --> REJECTED: human
  NEEDS_ATTENTION --> APPROVED: human
  NEEDS_ATTENTION --> REJECTED: human
  APPROVED --> WRITING
  WRITING --> WRITTEN
  WRITING --> WRITE_FAILED
  WRITE_FAILED --> WRITING: retry, same idempotency key
  RECEIVED --> DEAD_LETTER
  PREPARED --> DEAD_LETTER
  CLASSIFIED --> DEAD_LETTER
  EXTRACTED --> DEAD_LETTER
  WRITTEN --> [*]
  REJECTED --> [*]
  DEAD_LETTER --> RECEIVED: supervisor replay
  DEAD_LETTER --> PREPARED: supervisor replay
  DEAD_LETTER --> CLASSIFIED: supervisor replay
  DEAD_LETTER --> EXTRACTED: supervisor replay
```

Rules:

- Only `APPROVED` (or a retry from `WRITE_FAILED`) reaches `WRITING`. A test asserts no other path exists.
- `DEAD_LETTER` is added to the PRD's list to satisfy the reliability requirement (poison documents never loop). A supervisor replay returns it to the state it left, so the failed stage runs again and the result still goes to review ([RUNBOOK](RUNBOOK.md#dead-lettered-documents)).
- Matching is its own read-only stage between validate and route ([ADR 0010](adr/0010-patient-matching-stage.md)); there is no separate `MATCHED` state, the document stays `VALIDATED`.

## 4. A fax from receipt to FHIR write

```mermaid
sequenceDiagram
  autonumber
  participant Src as eFax / upload
  participant API as Ingest API
  participant DB as App Postgres
  participant S3 as Object storage
  participant W as Worker
  participant AI as OCR + LLM
  participant UI as Review app
  participant Coord as Coordinator
  participant OB as Outbox relay
  participant EHR as Medplum (FHIR)

  Src->>API: POST file (signed webhook)
  API->>API: sha256(file)
  API->>DB: INSERT document ON CONFLICT (sha256) DO NOTHING
  alt duplicate hash
    API-->>Src: 200 (already received)
  else new
    API->>S3: put original (key = sha256)
    API->>DB: job(prepare) + audit(RECEIVED), one transaction
    API-->>Src: 202
  end
  W->>DB: claim job (SKIP LOCKED)
  W->>S3: page images, thumbnails
  W->>AI: classify pages, OCR (cached by page hash), extract with evidence (no tools)
  W->>W: validators, confidence, patient match (FHIR search, read-only)
  W->>DB: fields + state READY_FOR_REVIEW or NEEDS_ATTENTION + audit
  Coord->>UI: open document, review evidence, edit
  UI->>API: approve(document, idempotency_key)
  API->>DB: state APPROVED + fhir_writes row (approved values) + audit, one transaction
  OB->>DB: claim fhir_writes row (SKIP LOCKED, lease), state WRITING
  OB->>DB: check kill switch again
  OB->>EHR: transaction bundle (conditional creates, Provenance)
  EHR-->>OB: bundle response
  OB->>DB: fhir_writes(response ids) + state WRITTEN + audit
  Note over OB,EHR: Crash anywhere: retry with the same key.<br/>Conditional creates make the replay a no-op.<br/>The bundle is the only write; the original fax stays in our store (ADR 0015).<br/>50 hard kills, zero duplicates (crash tests, PLAN 3.7).
```

## 5. Runtime topology (local)

`just up` starts everything defined in [`infra/docker-compose.yml`](../infra/docker-compose.yml). All ports bind to `127.0.0.1`.

| Service                | Host port | Health                   |
| ---------------------- | --------- | ------------------------ |
| app-postgres           | 5433      | `pg_isready`             |
| s3 (SeaweedFS)         | 8333      | master `/cluster/status` |
| medplum-server         | 8103      | `/healthcheck`           |
| medplum-app (admin UI) | 3000      | HTTP 200                 |
| api                    | 8000      | `/healthz`               |
| worker                 | 8001      | `/healthz`               |
| web                    | 3100      | `/api/health`            |

## 6. Cross-cutting concerns

- **Configuration:** environment variables only, documented in `infra/.env.example`. Prompts, schema versions and thresholds are versioned files in the repo.
- **Observability (F12):** OpenTelemetry traces over OTLP (off until `OTEL_EXPORTER_OTLP_ENDPOINT` is set; Jaeger in the `observability` compose profile), masked by an allow-list exporter at the only exit. Spans per stage attempt, relay write and FHIR call. Per-stage latency, tokens, OCR pages and cost go to `stage_runs`; `GET /v1/metrics/pipeline` reports latency percentiles, cost per document and approval-to-write latency ([ADR 0016](adr/0016-tracing-and-cost.md)). Logs are structured, carry ids and never values.
- **Kill switch (F10):** a row in Postgres read by the outbox relay before claiming and again right before every send ([ADR 0014](adr/0014-write-back-outbox-relay.md)). It stops new writes within one second. A request already sent to the FHIR server cannot be recalled; idempotency makes it safe to finish.
- **Deploy (demo):** the same Compose stack on one small VM behind TLS. Terraform is P2.
