# FaxToFHIR

**AI referral intake: faxed referrals to verified FHIR R4 records, with a human approving every write.**

FaxToFHIR reads messy faxed referrals (scans, handwriting, multi-document packets), extracts and validates the patient, referrer, diagnosis and insurance details with evidence for every field, finds duplicate patients, and drafts a complete FHIR referral that a coordinator approves with one click. Every write is idempotent, audited and attributed with FHIR Provenance, and every accuracy number is measured on a published synthetic eval set.

> **Synthetic data only.** HIPAA-aware architecture, built and tested on synthetic data. Not a HIPAA compliant product. See [docs/SECURITY.md](docs/SECURITY.md).

**Status:** the full pipeline, the review app, exactly-once write-back, missing-information outreach, the MCP server and the ops dashboard are built and tested. The offline rules baseline is measured end to end; the model release run is pending (it needs a model API key). See [Results](#results). Roadmap: [docs/PLAN.md](docs/PLAN.md), log: [docs/PROGRESS.md](docs/PROGRESS.md).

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

| Area                | What it does                                                                                                                        |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| Ingest              | Signed fax and email webhooks (HMAC, replay window), staff upload, SHA-256 dedupe, PDF and TIFF up to 30 pages                      |
| Page preparation    | Split, auto-rotate, deskew, quality score, thumbnails, "needs re-fax" flag                                                          |
| Classification      | Page types and packet splitting, so one fax with two referrals becomes two drafts                                                   |
| Extraction          | Versioned prompts, schema-only model output, every value grounded in OCR text with a page and bounding box                          |
| Validation          | NPI check digit and NPPES lookup, ICD-10-CM code set, dates and age, phone, ZIP and state, payer normalization, OCR agreement       |
| Routing             | Field confidence, reason codes, urgency from explicit text only, SLA due times                                                      |
| Patient matching    | Precision-first matching against the EHR; possible duplicates go to a human                                                         |
| Review app          | Queue with SLA badges and shortcuts, side-by-side evidence viewer, inline edit, approve, reject with reason, reassign (WCAG 2.1 AA) |
| Write-back          | One FHIR transaction per approval, conditional create on every entry, Provenance, outbox relay with retries, kill switch            |
| Missing information | Drafts a request letter and a FHIR CommunicationRequest for staff to approve and fax                                                |
| MCP server          | Staff tools for agents over OAuth, with content-bound approval tokens for the one write tool                                        |
| Operations          | Hash-chained audit log, OpenTelemetry tracing with PHI masking, cost per referral, ops dashboard                                    |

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
| [Demo](docs/DEMO.md)                                                    | The 3-minute walkthrough                               |
| [Plan](docs/PLAN.md), [Decisions](docs/DECISIONS.md), [ADRs](docs/adr/) | Roadmap and every decision with its reason             |

## Results

Every number below is measured on synthetic data and links to how it was measured. Numbers below target are published as they are.

### System guarantees (measured)

| Measure                                                | Target | Result                                                                     | How                                                                                                               |
| ------------------------------------------------------ | ------ | -------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Duplicate resources across 50 forced worker kills      | 0      | **0** (fake target, and three runs against live Medplum 5.2.18: 150 kills) | `just crash-test`, `just crash-test-live` ([ADR 0015](docs/adr/0015-exactly-once-write-original-in-own-store.md)) |
| Patient-match precision at the default threshold (dev) | >= 98% | **100%** (recall 94%, review rate 20%, 170 generated patients)             | `faxfhir-eval match-eval` ([ADR 0010](docs/adr/0010-patient-matching-stage.md))                                   |
| PHI in logs and traces                                 | none   | **none found** (log and trace canary tests in CI)                          | [SECURITY.md](docs/SECURITY.md#canary-log-test-ci)                                                                |
| Writes after the kill switch is set                    | none   | **none** (stops new writes within about 1 s)                               | Kill switch integration tests                                                                                     |

### Extraction accuracy by tier (held-out split)

**Rules baseline, no model** ([report](evals/reports/rules-v1/README.md)): the pipeline with OCR plus deterministic rules in place of the model. It runs without an API key and is the floor the model must beat.

| Tier                 | Documents | Critical fields exact | Zero critical errors | Classification |
| -------------------- | --------- | --------------------- | -------------------- | -------------- |
| `clean`              | 33        | 96.0%                 | 75.8%                | 100%           |
| `degraded`           | 49        | 75.9%                 | 38.8%                | 95.4%          |
| `handwritten`        | 12        | 29.2%                 | 0%                   | 100%           |
| `packets_edge_cases` | 16        | 71.1%                 | 37.5%                | 100%           |
| **All**              | 110       | 76.2%                 | 45.5%                | 98.1%          |
| **Target**           |           | >= 95%                | >= 85%               | >= 97%         |

Silent critical errors: 0. Every wrong or missing critical field was routed to a person. Tier counts differ from the plan because Synthea is not yet pinned and the owner-captured `real_world_capture` tier is not rendered (see the report).

**Vision model:** pending the first live release run (PLAN 2.8 and 2.9). It needs a model API key and will be published next to the baseline under its own version.

### Measured and not yet measured

| Measured                                                                                           | Not yet measured                                                    |
| -------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| Rules baseline accuracy on dev and held-out, per tier ([report](evals/reports/rules-v1/README.md)) | Vision model accuracy: needs a model key (PLAN 2.8, 2.9)            |
| Zero silent critical errors: every wrong critical field was routed to a person                     | Physical handwritten and phone-captured faxes (PLAN 1.11)           |
| Exactly-once writes under 150 forced worker kills against live Medplum                             | Load beyond a single worker; a real EHR other than Medplum and HAPI |
| Patient-match precision on generated duplicates                                                    | Reviewer time saved per referral (needs real users)                 |

How the eval works, the tiers and the CI gate: [docs/EVALS.md](docs/EVALS.md).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Never include real patient data in issues or pull requests.

## License

[Apache-2.0](LICENSE) © Hamza Kamran
