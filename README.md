# FaxToFHIR

**AI referral intake: faxed referrals to verified FHIR R4 records, with a human approving every write.**

FaxToFHIR reads messy faxed referrals (scans, handwriting, multi-document packets), extracts and validates the patient, referrer, diagnosis and insurance details with evidence for every field, finds duplicate patients, and drafts a complete FHIR referral that a coordinator approves with one click. Every write is idempotent, audited and attributed with FHIR Provenance, and every accuracy number is measured on a published synthetic eval set.

> **Synthetic data only.** HIPAA-aware architecture, built and tested on synthetic data. Not a HIPAA compliant product. See [docs/SECURITY.md](docs/SECURITY.md).

**Status:** Phase 0 (foundation) complete. See [docs/PLAN.md](docs/PLAN.md) and [docs/PROGRESS.md](docs/PROGRESS.md).

## How it works

```
fax in -> dedupe (SHA-256) -> prepare pages -> classify and split -> OCR -> extract with evidence (LLM, no tools)
       -> validate (NPI, ICD-10-CM, dates, formats) -> match patient -> review queue
       -> human approves -> one FHIR transaction bundle (conditional creates + Provenance) -> EHR
```

Design principles: deterministic pipeline with bounded AI, humans own every write, exactly-once effects, FHIR standards first, model-agnostic. Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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

Medplum seeds a local admin account on first start (`admin@example.com` / `medplum_admin`). Change it before exposing the stack anywhere.

Run `just` to list every task.

## Repository layout

```
apps/web        Next.js review app
apps/api        FastAPI ingest API
apps/worker     pipeline workers
apps/mcp        MCP tool server (P1)
packages/core   shared schemas, state machine, provider interfaces
evals/          synthetic data generator, eval runner, reports
infra/          docker compose, Dockerfiles, scripts
docs/           PRD, architecture, data model, AI design, evals, security, plan, ADRs
```

## Documentation

[PRD](docs/PRD.md) · [Architecture](docs/ARCHITECTURE.md) · [Data model](docs/DATA_MODEL.md) · [AI design](docs/AI_DESIGN.md) · [Evals](docs/EVALS.md) · [Security](docs/SECURITY.md) · [Plan](docs/PLAN.md) · [Decisions](docs/DECISIONS.md) · [ADRs](docs/adr/)

## Results

Eval results by difficulty tier will be published here after Phase 2, including numbers below target.

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Never include real patient data in issues or pull requests.

## License

[Apache-2.0](LICENSE) © Hamza Kamran
