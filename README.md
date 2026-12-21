# FaxToFHIR

**AI referral intake: faxed referrals to verified FHIR R4 records, with a human approving every write.**

FaxToFHIR reads messy faxed referrals (scans, handwriting, multi-document packets), extracts and validates the patient, referrer, diagnosis and insurance details with evidence for every field, finds duplicate patients, and drafts a complete FHIR referral that a coordinator approves with one click. Every write is idempotent, audited and attributed with FHIR Provenance, and every accuracy number is measured on a published synthetic eval set.

> **Synthetic data only.** HIPAA-aware architecture, built and tested on synthetic data. Not a HIPAA compliant product. See [docs/SECURITY.md](docs/SECURITY.md).

**Status:** the full pipeline, the review app, exactly-once write-back, missing-information outreach, the MCP server and the ops dashboard are built and tested. Two model release runs are published; the latest has 92.8% of critical fields correct on held-out documents, below the 95% target. See [Results](#results). Roadmap: [docs/PLAN.md](docs/PLAN.md), log: [docs/PROGRESS.md](docs/PROGRESS.md).

## Screenshots

| Evidence for every field                                                                                   | Written once, with Provenance                                                                                                                                                                                                               |
| ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ![A referral letter with each extracted field boxed on the page](docs/images/review-evidence.png)          | ![The write tracker after approval: 11 FHIR resources written](docs/images/written.png)                                                                                                                                                     |
| **Replay after an outage**                                                                                 |                                                                                                                                                                                                                                             |
| ![A dead-lettered document on the operations page with a Replay button](docs/images/operations-replay.png) | Synthetic data, offline rules baseline. The first two come from the scripted walkthrough (`just demo-walkthrough`, [apps/demo](apps/demo/README.md)); the replay shot follows a simulated model outage that exhausted the classify retries. |

## How it works

```
fax in -> dedupe (SHA-256) -> prepare pages -> classify and split -> OCR -> extract with evidence (LLM, no tools)
       -> validate (NPI, ICD-10-CM, dates, formats) -> match patient -> review queue
       -> human approves -> one FHIR transaction bundle (conditional creates + Provenance) -> EHR
```

Design principles: deterministic pipeline with bounded AI, humans own every write, exactly-once effects, FHIR standards first, model-agnostic. Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Features

| Area                | What it does                                                                                                                                                             |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Ingest              | Signed fax and email webhooks (HMAC, replay window), staff upload, SHA-256 dedupe, PDF and TIFF up to 30 pages                                                           |
| Page preparation    | Split, auto-rotate, deskew, quality score, thumbnails, "needs re-fax" flag                                                                                               |
| Classification      | Page types and packet splitting, so one fax with two referrals becomes two drafts                                                                                        |
| Extraction          | Versioned prompts, schema-only model output, every value grounded in OCR text with a page and bounding box                                                               |
| Validation          | NPI check digit and NPPES lookup, ICD-10-CM code set, dates and age, phone, ZIP and state, payer normalization, OCR agreement                                            |
| Routing             | Field confidence, reason codes, urgency from explicit text only, SLA due times                                                                                           |
| Patient matching    | Precision-first matching against the EHR; possible duplicates go to a human                                                                                              |
| Review app          | Queue with SLA badges and shortcuts, side-by-side evidence viewer, inline edit, approve, reject with reason, reassign. Every screen passes the axe rules for WCAG 2.2 AA |
| Write-back          | One FHIR transaction per approval, conditional create on every entry, Provenance, outbox relay with retries, kill switch                                                 |
| Missing information | Drafts a request letter and a FHIR CommunicationRequest for staff to approve and fax                                                                                     |
| MCP server          | Staff tools for agents over OAuth, with content-bound approval tokens for the one write tool                                                                             |
| Operations          | Hash-chained audit log, OpenTelemetry tracing with PHI masking, cost per referral, ops dashboard                                                                         |

## Stack

| Layer           | Choice                                                                                             |
| --------------- | -------------------------------------------------------------------------------------------------- |
| Review app      | Next.js 16 (App Router), TypeScript, Tailwind CSS 4, shadcn/ui                                     |
| API and workers | Python 3.12, FastAPI, Pydantic v2                                                                  |
| Queue and data  | PostgreSQL 16 (SKIP LOCKED jobs, transactional outbox, hash-chained audit)                         |
| Object storage  | S3 API (SeaweedFS locally)                                                                         |
| EHR target      | Medplum (FHIR R4), HAPI FHIR as second adapter                                                     |
| AI              | Vision LLM via OpenAI or Claude on Amazon Bedrock; AWS Textract OCR with a local fallback          |
| Agent tools     | MCP server (Python MCP SDK)                                                                        |
| Tooling         | uv, pnpm, just, ruff, mypy, pytest, ESLint, Prettier, Vitest, pre-commit, gitleaks, GitHub Actions |

## Quick start

Requirements: Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22.12+ with pnpm 11, and [just](https://just.systems) (`winget install Casey.Just`, `brew install just` or `uv tool install rust-just`).

```bash
just setup     # dependencies, infra/.env, git hooks
just up        # build and start the stack, wait for every healthcheck
just health    # probe every endpoint
just check     # lint, type check, tests
```

| Service          | URL                           |
| ---------------- | ----------------------------- |
| Review app       | http://localhost:3100         |
| API docs         | http://localhost:8000/docs    |
| Medplum admin UI | http://localhost:3000         |
| Medplum FHIR API | http://localhost:8103/fhir/R4 |

### Try it without a model key

With no key set, the worker uses the offline rules baseline (OCR plus deterministic rules, [ADR 0023](docs/adr/0023-rules-baseline.md)), so the whole path works on a fresh clone: fax in, draft with evidence, review, approve, FHIR write. It is weaker than a vision model (see [Results](#results)), so most referrals arrive flagged for attention.

```bash
just up
just medplum-bootstrap
FAXFHIR_DEMO_PASSWORD=<16+ characters> just demo-staff
uv run faxfhir-fax-sim samples/faxes/*.pdf   # needs FAXFHIR_WEBHOOK_SECRETS from infra/.env
```

Sign in at http://localhost:3100 as `demo.coordinator@example.com`. To use a model, set `FAXFHIR_LLM_PROVIDER=openai`, `OPENAI_API_KEY` and `FAXFHIR_OPENAI_MODEL` in `infra/.env` (or the Bedrock variables) and restart the worker.

Medplum seeds a local admin account on first start (`admin@example.com` / `medplum_admin`). Change it before exposing the stack anywhere.

Run `just` to list every task.

## Repository layout

```
apps/web        Next.js review app
apps/api        FastAPI ingest and review API
apps/worker     pipeline workers
apps/mcp        MCP tool server for agents
packages/core   pure domain: schemas, state machine, validators, FHIR mapping
packages/platform  database, queue, audit, storage, FHIR client
evals/          synthetic data generator, eval runner, reports
infra/          docker compose, Dockerfiles, scripts
docs/           PRD, architecture, data model, AI design, evals, security, plan, ADRs
```

## Documentation

| Read this                                                               | For                                                    |
| ----------------------------------------------------------------------- | ------------------------------------------------------ |
| [PRD](docs/PRD.md)                                                      | Scope, users, requirements, acceptance targets         |
| [Architecture](docs/ARCHITECTURE.md), [Data model](docs/DATA_MODEL.md)  | Components, state machine, FHIR mapping                |
| [AI design](docs/AI_DESIGN.md), [Evals](docs/EVALS.md)                  | Prompts, schemas, bounded AI, how accuracy is measured |
| [Security](docs/SECURITY.md), [Threat model](docs/THREAT_MODEL.md)      | PHI rules, RBAC, audit, STRIDE by trust boundary       |
| [Runbook](docs/RUNBOOK.md), [Deploy](docs/DEPLOY.md)                    | Operating, recovering and deploying the stack          |
| [Audit](docs/AUDIT.md)                                                  | What a critical review found, and what is being fixed  |
| [Demo](docs/DEMO.md)                                                    | The 3-minute walkthrough                               |
| [Plan](docs/PLAN.md), [Decisions](docs/DECISIONS.md), [ADRs](docs/adr/) | Roadmap and every decision with its reason             |

## Results

Every number below is measured on synthetic data and links to how it was measured. Numbers below target are published as they are.

### System guarantees (measured)

| Measure                                                | Target | Result                                                                                       | How                                                                                                               |
| ------------------------------------------------------ | ------ | -------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Duplicate resources across 50 forced worker kills      | 0      | **0** (fake target, and three runs against live Medplum 5.2.18: 150 kills)                   | `just crash-test`, `just crash-test-live` ([ADR 0015](docs/adr/0015-exactly-once-write-original-in-own-store.md)) |
| Patient-match precision at the default threshold (dev) | >= 98% | **99.3%** (recall 81.7%, review rate 33%; 180 generated patients with twins and misread IDs) | `faxfhir-eval match-eval` ([ADR 0010](docs/adr/0010-patient-matching-stage.md))                                   |
| PHI in logs and traces                                 | none   | **none found** (log and trace canary tests in CI)                                            | [SECURITY.md](docs/SECURITY.md#canary-log-test-ci)                                                                |
| Writes after the kill switch is set                    | none   | **none** (stops new writes within about 1 s)                                                 | Kill switch integration tests                                                                                     |

### Evaluation: extraction accuracy on the held-out split

All 138 held-out documents, none of which was used for tuning. The model is `gpt-6-luna`; the baseline is OCR plus deterministic rules, with no model ([full report](evals/reports/release-2/README.md), [first run](evals/reports/release-1/README.md)).

| Measure                                      | Target | Rules baseline | `gpt-6-luna`                       |
| -------------------------------------------- | ------ | -------------- | ---------------------------------- |
| Critical fields correct                      | >= 95% | 70.2%          | **92.8%** (below)                  |
| Documents with zero critical errors          | >= 85% | 39.9%          | **78.3%** (below)                  |
| Page classification                          | >= 97% | 98.9%          | **100%**                           |
| Patient-match precision                      | >= 98% | 100%           | **100%** (recall 84.5%, see below) |
| Processing time p95                          | < 60 s | 11.5 s         | **57.7 s**                         |
| Silent critical errors (wrong, no highlight) |        | 0              | **7**                              |
| Model cost per referral                      |        | 0              | 0.002 USD                          |

| Tier                                     | Documents | Critical fields correct | Zero critical errors |
| ---------------------------------------- | --------- | ----------------------- | -------------------- |
| `clean`                                  | 33        | 99.5%                   | 97.0%                |
| `degraded`                               | 49        | 91.2%                   | 77.5%                |
| `handwritten` (half of it real ink)      | 24        | 79.2%                   | 33.3%                |
| `packets_edge_cases`                     | 16        | 100%                    | 100%                 |
| `real_world_capture` (phone, real paper) | 16        | 97.9%                   | 87.5%                |

**Where it fails:** 51 of the 59 critical errors are in the 34 handwritten or heavily degraded documents. Member IDs are the weakest field (84.7%). Match recall was first measured at 50.9%, because the test charts contradicted 54 of the 116 known patients. The same answers scored against corrected charts give 84.5%, with no wrong match ([details](evals/reports/release-2/README.md#patient-matching-half-of-this-test-contradicts-itself)).

**How the data is made:** Synthea patients rendered into referral forms, letters and packets, then degraded like real faxes. The ground truth comes from the same source, so labels are exact, and every document's checksum is committed.

**Known limits:** synthetic documents only. Half of the handwriting is drawn with fonts, half is [real ink](docs/adr/0026-real-handwriting-from-nist-sd19.md) (NIST SD19). Phone captures are printed onto [photos of real paper](docs/adr/0030-phone-captures-on-photographed-paper.md). 122 of the 138 documents were already run once before; nothing was tuned on them.

**Check it yourself:** `just eval-smoke` replays 40 recorded development documents in seconds, with no key. `just eval-full` repeats the held-out run (needs a key, about 0.30 USD).

### Measured and not yet measured

| Measured                                                                                                     | Not yet measured                                               |
| ------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------- |
| Vision model and rules baseline accuracy on held-out, per tier ([report](evals/reports/release-2/README.md)) | Other models on held-out; the optional second read on held-out |
| Wrong critical fields shown without a highlight: 7 in 138 documents (model)                                  | Matching against a real clinic's charts                        |
| Exactly-once writes under 150 forced worker kills against live Medplum                                       | Load on a server; a real EHR other than Medplum and HAPI       |
| Backup, total loss and restore: every row and file identical ([drill](docs/RUNBOOK.md#7-backup-and-restore)) | Screen reader use by a person                                  |
| Patient-match precision on generated duplicates                                                              | Reviewer time saved per referral (needs real users)            |

How the eval works, the tiers and the CI gate: [docs/EVALS.md](docs/EVALS.md).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Never include real patient data in issues or pull requests.

## License

[Apache-2.0](LICENSE) © Hamza Kamran
