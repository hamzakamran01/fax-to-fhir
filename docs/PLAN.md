# Plan

Phased roadmap. Each task is sized for one working session, ends with green `just check`, a push, and a checkbox ticked here. Progress notes go in [PROGRESS.md](PROGRESS.md); decisions in [DECISIONS.md](DECISIONS.md).

**Timeline.** The PRD estimates about 100 focused hours (demo cut at the end of week 3, complete at the end of week 4, at about 25 hours a week). A 2-week finish is tracked as a stretch goal only. If time runs short, cut in this order: **F15, then F16, then F14**. Never cut evals, idempotency or the audit trail.

Legend: `[ ]` todo, `[~]` in progress, `[x]` done, `[-]` deferred.

---

## Phase 0: Foundation (done when this file exists and `just check` is green)

- [x] 0.1 PRD converted; public edition in `docs/PRD.md`, full edition kept private
- [x] 0.2 Monorepo: uv workspace (Python 3.12) and pnpm workspace (Next.js 16)
- [x] 0.3 `packages/core` stubs: extraction schema, `DocumentState`, provider Protocols, tests
- [x] 0.4 API, worker, MCP and evals scaffolds with health endpoints and tests
- [x] 0.5 Docker Compose: app Postgres, SeaweedFS, Medplum (server, app, Postgres, Valkey), api, worker, web (`just up` and `just health` verified 2026-12-06, all six endpoints healthy; `just up` is rerunnable)
- [x] 0.6 Tooling: ruff, mypy (strict core), pytest, ESLint, Prettier, tsc, Vitest, pre-commit, gitleaks, repo guard
- [x] 0.7 CI skeleton (lint, typecheck, tests, secret scan, eval smoke placeholder)
- [x] 0.8 Docs, ADRs 0001 to 0008, contribution and security policies
- [x] 0.9 First commit pushed on `chore/project-foundation`

## Phase 1: Ingest and data (PRD week 1)

Goal: a fax dropped into the simulator becomes a document with page thumbnails; 340 labeled synthetic documents exist.

- [x] 1.1 **Database layer**: SQLAlchemy 2 + psycopg 3 + Alembic; migrations for `inbound_documents`, `pages`, `jobs`, `audit_events`, `settings_flags`; integration test fixture against compose Postgres
- [x] 1.2 **Audit log skeleton**: append-only hash-chained `audit_events` (insert-only trigger, chain verifier), `record_event()` API, tests including tamper detection
- [x] 1.3 **Job queue**: `SKIP LOCKED` claim, retries with backoff, dead letter, stage idempotency key; crash-safety tests
- [x] 1.4 **Object storage adapter**: boto3 `ObjectStore` against SeaweedFS, content-addressed keys
- [x] 1.5 **F1 ingest**: upload endpoint and simulator; PDF and TIFF up to 30 pages; SHA-256 dedupe; signed webhook endpoint (HMAC) with replay window; email-to-PDF stub (the 30-page limit is enforced by the prepare stage, 1.7, which parses the file)
- [x] 1.6 **Logging foundation**: structured logging with allow-list redaction; canary PHI log test in CI (formatter-level canary now; whole-pipeline canary extends it once stages exist)
- [x] 1.7 **F2 page preparation**: split, auto-rotate, deskew, quality score, thumbnails; "needs re-fax" flag (180-degree flips are left to the OCR engine's orientation output in 2.1)
- [x] 1.8 **Generator part 1**: Synthea patients, synthetic NPIs with valid check digits, payer alias table, ground truth JSON model (`faxfhir-eval generate`: seed 42 gives 340 cases from 170 Synthea patients)
- [x] 1.9 **Generator part 2**: 6 referral layouts (Jinja2 + WeasyPrint in Docker), clean tier (`just data-render --tier clean --count 80`: 80 PDFs, page counts checked against ground truth)
- [x] 1.10 **Generator part 3**: Augraphy degradation, handwriting fonts, packets and edge cases; split manifest with fixed seed (`just data-build`: 270 generated documents, 70 owner documents planned with truth and print kits, patient-grouped splits committed in `evals/splits/seed-42.json`)
- [x] 1.11 **Phone captures without a phone**: the 40 planned documents are printed onto photographs of real folded and crumpled paper ([ADR 0030](adr/0030-phone-captures-on-photographed-paper.md)). All 340 documents rebuild byte for byte and the other 300 kept their checksums.
- [x] 1.12 **Real handwriting**: the 30 forms planned for filling in by hand are written with real ink from NIST SD19, one person per document ([ADR 0026](adr/0026-real-handwriting-from-nist-sd19.md))

Acceptance:

- Uploading the same file twice creates one document.
- Simulator fax shows page thumbnails and quality scores.
- 340 documents with exact ground truth; tier counts match `TIER_TARGET_COUNTS`.
- Canary log test passes in CI.

## Phase 2: Extraction brain (PRD week 2)

Goal: first honest eval report on the held-out set, with per-tier numbers.

- [x] 2.1 **OCR providers**: local engine adapter (choice via ADR) and Textract adapter; OCR cache by page hash (Tesseract 5 in the worker image, ADR 0009; Textract on recorded responses)
- [x] 2.2 **LLM providers**: OpenAI (Structured Outputs) and Bedrock adapters behind `LLMProvider`; recording and replay for evals (both tested offline; prompts as versioned package data)
- [x] 2.3 **F3 classification and packet splitting**, versioned prompt `classify_page/v1` (classify stage: OCR, one model call per document, deterministic split into `pages.segment_no`)
- [x] 2.4 **F4 extraction with evidence**, versioned prompt `extract_referral/v1`, evidence checks (OCR grounding of every value, per-segment results in `extractions`)
- [x] 2.5 **F5 validators**: NPI check digit + NPPES lookup (cached, stub in CI), ICD-10-CM code set, dates and age, phone, ZIP and state, payer normalization, OCR agreement (validate stage stores checks per field; CMS FY2027 code set via `just icd10-download`)
- [x] 2.6 **F6 confidence and routing**, SLA timers, urgency flags (route stage persists priority, SLA and the decision; packets routed per segment)
- [x] 2.7 **F7 patient matching** (Jaro-Winkler and weighted features), threshold tuned on dev for precision (precision 1.0, recall 0.94 on 170 generated patients; Medplum client-credentials adapter, `match` stage per segment, `patient_matches` table, ADR 0010)
- [x] 2.8 **F11 eval runner**: metrics, per-tier breakdown, HTML report, smoke baseline, CI gate wired (ADR 0011; 40 documents recorded with `gpt-6-luna`, gate armed and shown to fail on a damaged recording, 2026-12-20)
- [x] 2.9 First held-out release run and report: [release-1](../evals/reports/release-1/README.md). Critical fields 92.0% and zero critical errors 76.4% are below target; classification, match precision and p95 time meet it.

Acceptance (targets from PRD section 7, measured on held-out):

- Critical fields >= 95% exact match after validation.
- Zero-critical-error documents >= 85%.
- Classification >= 97%.
- Patient-match precision >= 98%.
- p95 receipt to ready for review < 60 s for documents of 5 pages or fewer.
- The report is published even if numbers are below target.

## Phase 3: Human loop and write-back (PRD week 3, DEMO CUT)

Goal: fax in, review, approve, resources visible in Medplum; 50 crash tests with zero duplicates; demo URL live.

- [x] 3.1 **Auth and RBAC**: coordinator, supervisor, admin; short-lived tokens (ADR 0012, ADR 0013)
- [x] 3.2 **F8 review queue**: filters, SLA badges, keyboard shortcuts
- [x] 3.3 **F8 evidence viewer**: page images with bbox overlays (react-pdf dropped, see DECISIONS), click-to-evidence, inline edit, approve, reject with reason, reassign; WCAG 2.1 AA
- [x] 3.4 **F9 FHIR bundle builder**: mapping per DATA_MODEL.md, conditional creates on every entry, Medplum adapter
- [x] 3.5 **F9 outbox relay**: idempotency key per approval, retries with backoff, failure states
- [x] 3.6 **F10 Provenance, audit wiring and kill switch** (stops new writes within 1 s)
- [x] 3.7 **Crash tests**: 50 forced worker kills mid-write, zero duplicate resources (ADR 0015)
- [x] 3.8 **F12 tracing and cost**: OpenTelemetry with PHI masking, per-stage latency, cost per referral (ADR 0016)
- [~] 3.9 **Demo deploy**: one VM, TLS, synthetic data seeded (deploy kit done and rehearsed under `demo.localhost`, ADR 0017, [DEPLOY.md](DEPLOY.md); left: owner provisions the VM and DNS and runs `just demo-init`)

Acceptance:

- End-to-end demo path works on a degraded handwritten fax.
- 50/50 crash tests with zero duplicates.
- Approval to FHIR write p95 < 3 s.
- No PHI in any log or trace (canary test).

## Phase 4: Differentiators and packaging (PRD week 4)

- [x] 4.1 **F13 missing-information outreach** (CommunicationRequest, draft for staff to send) ([ADR 0018](adr/0018-missing-information-outreach.md))
- [x] 4.2 **F14 MCP server**: search_patient, list_review_queue, get_referral_draft, request_missing_info (approval token), OAuth scopes ([ADR 0019](adr/0019-mcp-server.md))
- [-] 4.3 **F15 eligibility check** (Stedi test mode, mocked 270/271): deferred 2026-12-12. PRD cuts F15 first; with mocked responses only it shows little. Design notes in DECISIONS.md.
- [x] 4.4 **F16 ops dashboard**: volume, median and p90 turnaround, auto-draft rate, edit rate, urgent backlog, cost
- [x] 4.5 README with results table by tier, [threat model](THREAT_MODEL.md) page, [runbook](RUNBOOK.md) (extraction rows wait for 2.9)
- [ ] 4.6 Demo script ([DEMO.md](DEMO.md)) and recording

Cut order if time runs short: F15, then F16, then F14.

## Phase 5: Extensions (P2, never blocks shipping)

- [x] 5.1 F17 HAPI FHIR as a second write target (adapter proof, [ADR 0020](adr/0020-hapi-fhir-second-write-target.md))
- [x] 5.2 F18 prior auth packet module ([ADR 0021](adr/0021-prior-auth-packet.md))
- [x] 5.3 F19 patient confirmation (SMS, test credentials; [ADR 0022](adr/0022-patient-confirmation-at-most-once.md))
- [x] 5.4 Terraform module for the demo deploy ([infra/terraform/demo-vm](../infra/terraform/demo-vm/README.md), validated, not applied)

## Phase 6: Prove it and finish it (review of 2026-12-13)

**Why this phase exists.** A review of the whole project on 2026-12-13 found that the engineering around the model (queue, audit, exactly-once writes, review app) is built and tested, but the core claim, "it reads messy faxes accurately", has never been measured, and nobody can see the product work. Every model stage has only run on recorded or fake answers. With no key and no recordings, a fresh clone accepts a fax and then stops: no draft, so an empty review app, an empty eval report and no demo. Phase 5 extensions were built before the core was measured. Phase 6 fixes the order: prove first, then show, then polish. **No new features** until 6.1 to 6.6 are done.

Unblocked work, in priority order:

- [x] 6.1 **First browser click-through** of every screen on the running stack (queue, review, prior auth, outreach, confirm, dashboard, operations). Log every defect. Until now no screen added after 3.3 has been opened in a browser. Done: every validated field showed a red 'Ok: ok' error badge (web expected 'pass', API sends 'ok'); evidence boxes covered the words; raw reason codes in the banner and queue; one chip per flagged field; truncated tile caption; unread values styled inconsistently; the baseline read garbled form headers as values; uploads failed on small disks (SeaweedFS volume size).
- [x] 6.2 **Deterministic baseline provider** (`FAXFHIR_LLM_PROVIDER=rules`): classifies pages and extracts fields from the OCR words with real evidence boxes, through the same `LLMProvider` interface. No key, no network. Purposes: the stack works end to end on a fresh clone, and the eval gets a number the model has to beat. Clearly labeled as a baseline wherever it shows.
- [x] 6.3 **First eval report** with the baseline on the dev and held-out splits, per tier, committed. Honest numbers, low ones included. The README results table stops saying "pending". Done: [`evals/reports/rules-v1`](../evals/reports/rules-v1/README.md), held-out critical fields 76.2%, zero critical errors 45.5%, silent critical errors 0.
- [x] 6.3a **Pin the Synthea build** the dataset is generated with (checksum in the generator, documented download). The unpinned jar gave different patients from the committed split file: 124 of 340 assignments differ. Cause found 2026-12-20: Synthea uses the current date unless told otherwise. Release, date and patient order are pinned and the dataset is rebuilt ([ADR 0025](adr/0025-dataset-rebuilt-with-pinned-synthea.md)).
- [x] 6.4 **UI fixes and enrichment** from the 6.1 findings (defects first, then the gaps that matter in a demo). Done for every 6.1 finding, each in its own commit.
- [x] 6.5 **Dead-letter replay** (threat model R4): a supervisor can requeue a dead-lettered document from the operations page; audited, idempotent, permission-checked.
- [x] 6.6 **Scripted demo**: a Playwright script drives the demo path (fax in, review with evidence, correct a field, approve, write tracked) and captures the README screenshots and a silent walkthrough video. DEMO.md becomes the final script.
- [x] 6.7 **README pass**: screenshots, the baseline results, a "try it without a key" quick start, and what is measured versus not yet measured.
- [x] 6.8 Terraform module for the demo VM (5.4): written and `terraform validate`d only; applying it is an owner task.

Blocked on the owner (in order of value):

1. Voice-over recording of the 3-minute demo (6.6 makes the silent version).
2. VM and DNS for the public demo (3.9).
3. Approval for the paid held-out run (7.11).
4. Confirm or reject the proposed PRD corrections C2 to C10 below.

Not planned: F15 eligibility stays deferred; no further Phase 5 extensions.

## Phase 7: Verification you can trust (direction set 2026-12-20)

**Why this phase.** The product promise is that a reviewer can trust what is not highlighted. The first model runs showed that promise was not tested: every unhighlighted error was an OCR mistake the model had copied, and the OCR agreement check then confirmed it ([ADR 0024](adr/0024-independent-second-read.md)). More features would not fix that. This phase makes the safety claim real and gives it a number.

- [x] 7.1 **Honest safety metric**: count every wrong critical field shown without a highlight, whatever queue the document is in. Identifiers must match the OCR exactly to count as confirmed.
- [x] 7.2 **Independent second read** of identifiers from the page image only, compared in code, off by default.
- [x] 7.3 **Bound the risk**: report the share of referrals with an unhighlighted error together with its 95 percent upper limit (exact binomial, one referral as the unit), so a small sample cannot look like proof.
- [x] 7.4 **Measure it** on development documents: errors caught, extra highlights, cost, latency. Result: disagreed with 4 of 4 wrong identifiers and 2 of 325 right ones, but every error was already highlighted, so it stays off.
- [x] 7.5 **Show both readings** in the review app when the readers disagree.

Next steps, most important first. The order follows one question: what could make a reviewer trust a wrong value? Every rule is chosen on development documents; the held-out set is only read by 7.11.

- [x] 7.6 **An OCR guess confirms nothing**: agreement on an identifier counts only if the OCR was sure of what it read ([ADR 0027](adr/0027-an-ocr-guess-confirms-nothing.md)). On development documents: 4 of 13 agreements below the limit were wrong, 0 of 276 above it.
- [x] 7.7 **Re-fax check for badly degraded pages**: a referral page is flagged when OCR is sure of less than half of its words (was 20 percent). On 202 development documents that flags the two pages that score 0.12 and 0.47, where the model got 6 of 11 critical fields wrong. Every other referral page scores 0.53 or more.
- [x] 7.8 **Look-alike characters in identifiers**: a payer's format repairs what it decides, and every repaired value is highlighted ([ADR 0028](adr/0028-repair-look-alike-characters-by-payer-format.md)). On development documents right member IDs rose from 39 to 44 of 52 and no right one was changed.
- [x] 7.9 **Lost accents and misread names**: comparing accents was dropped. The English OCR kept the accent in 0 of 4 accented names, so the rule could only have flagged names the model got right. Instead a patient name is highlighted when the OCR only guessed it ([ADR 0027](adr/0027-an-ocr-guess-confirms-nothing.md)). A lost accent stays a known limit.
- [x] 7.10 **Fewer needless duplicate warnings**: a member ID misread by one or two characters no longer hides a known patient ([ADR 0029](adr/0029-a-misread-member-id-is-not-another-person.md)). Match recall on real handwriting (development) rose from 59 to 88 percent with precision at 100 percent.
- [x] 7.11 **Second held-out run ([`release-2`](../evals/reports/release-2/README.md))** on all 138 held-out documents: critical fields 92.8%, zero critical errors 78.3% (both below target), 7 silent critical errors. New spending 0.03 USD.

Considered and not chosen: prior authorization APIs (a broad integration with nothing to measure against without a payer), a scale test (one clinic's volume is small), more document types (more surface with the same unproven safety claim).

---

## Phase 8: Keep every promise (audit of 2026-12-21)

**Why this phase.** The [audit](AUDIT.md) found protections that are documented but not built, and faxes that are refused although a person can read them. Every task closes one finding. The order is by harm: privacy first, then lost work, then proof.

- [x] 8.1 **Mask SSNs** (F1) in OCR text before it is stored or sent to a model, and black them out in the images a model gets. Tested end to end; none of the 35,938 words on the development pages changes.
- [x] 8.2 **Retention that deletes** (F2, [ADR 0031](adr/0031-retention-deletes-working-copies.md)): written and rejected faxes lose their page images, OCR text and values after a configurable number of days; the audit chain and FHIR ids stay. Tested against Postgres, including shared pages, a failed delete and a second run.
- [x] 8.3 **Heartbeat for long jobs** (F3): the worker renews its lease while a stage runs, for at most 30 minutes. Tested with a stage three leases long next to a second worker: it runs once.
- [x] 8.4 **Read what a person can read** (F4): underexposed photos are brightened, and one weak page is flagged without stopping the fax. The dark development photo went from "stopped" to every critical field right; the model input of the 9 other development photos did not change.
- [x] 8.5 **Correct the sentences** the code does not back (F9): which pages a model sees, and the accuracy we may quote.
- [x] 8.6 **Accessibility check** (F6): axe (WCAG 2.2 A and AA) on every screen, tab, dialog and menu, light and dark, now part of CI. Found and fixed: small grey text too faint on white, and open menus that hid the page from screen readers. A screen reader pass by a person is still open.
- [x] 8.7 **Supply chain** (F8): actions pinned by commit, CodeQL on Python, TypeScript and the workflows, and a floor of 95% test coverage for `packages/core` (98% now). Dependabot alerts still need the owner.
- [x] 8.8 **Rate limits** (F7): an address whose webhook calls keep being rejected gets 429 before its body is read; signed calls are never slowed down. Sign-in is limited by Medplum. Our own sign-in routes call it only with a sealed cookie.
- [x] 8.9 **Diagnosis codes** (F12): tried and dropped. Repairing the first letter from the ICD-10-CM set was never wrong on its 74,879 codes, but it also turned 5 of 30 common ICD-9 codes into a real and wrong diagnosis (`162.9` lung cancer into `I62.9` brain bleed). A misread code stays invalid and a person sees it.
- [x] 8.10 **Second held-out run** (7.11), after everything above that changes results.
- [x] 8.11 **Restore drill and a run with several workers** (F10): `just drill`. Backup, total loss, restore into new containers: every row and file identical, audit chain intact. Three workers did the same 12 faxes 1.9 times as fast as one, and no stage ran twice.
- [x] 8.12 **First release** (F11): [changelog](../CHANGELOG.md) and tag `v0.1.0`. Topics, Dependabot alerts and the public demo need the owner.
- [x] 8.13 **Test records that agree with the fax**: the test chart holds every phone and insurance of a patient, and the matcher compares all phones of a chart. Held-out answers rescored: match recall 50.9% to 84.5%, still no wrong match.

## Open questions and PRD corrections

Decided items are mirrored in [DECISIONS.md](DECISIONS.md). Status: **proposed** until the owner confirms.

| #   | Item                                                        | Proposal                                                                                                                                                                          | Status             |
| --- | ----------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------ |
| C1  | Timeline: 2 weeks vs PRD's ~100 h over 4 weeks              | Keep the PRD's 4-week shape, 2 weeks as stretch                                                                                                                                   | accepted (default) |
| C2  | Conditional create only on Patient and Practitioner         | Conditional create on every entry via business identifiers (DATA_MODEL.md)                                                                                                        | proposed           |
| C3  | Patient conditional create key                              | Minted `urn:faxfhir:patient` id stored with the approval; never name plus DOB                                                                                                     | proposed           |
| C4  | NPI "Luhn check"                                            | Luhn over `80840` + first 9 digits; synthetic NPIs + NPPES stub in evals and CI                                                                                                   | proposed           |
| C5  | Eval gate with live models on every PR                      | Replay mode on PRs; live runs on release                                                                                                                                          | proposed           |
| C6  | Agent runtime (OpenAI Agents SDK) vs model-agnostic goal    | No agent runtime: model calls stay tool-free behind the provider interface; agents use the MCP server with approval tokens ([ADR 0018](adr/0018-missing-information-outreach.md)) | accepted           |
| C7  | Kill switch "within one second"                             | Stops new writes within 1 s; in-flight requests complete idempotently                                                                                                             | proposed           |
| C8  | `DEAD_LETTER` missing from the state list                   | Added to the state machine                                                                                                                                                        | accepted           |
| C9  | MinIO (PRD) is unmaintained, image removed from Docker Hub  | SeaweedFS locally, S3 in AWS ([ADR 0008](adr/0008-seaweedfs-object-storage.md))                                                                                                   | accepted           |
| C10 | ICD-10-CM "against the CMS code set"                        | Code set is maintained by CDC/NCHS (distributed by CMS); use the current fiscal year files                                                                                        | proposed           |
| C11 | Handwritten and real-world tiers need physical work         | 1.12 (NIST ink), 1.11 (UVDoc)                                                                                                                                                     | accepted           |
| C12 | Local OCR fallback (docTR or PaddleOCR) is heavy (PyTorch)  | Pick in task 2.1 via ADR; Tesseract considered for size                                                                                                                           | open               |
| C13 | Langfuse self-hosting needs ClickHouse                      | Not bundled; OTLP export works with Langfuse, Jaeger is the opt-in profile ([ADR 0016](adr/0016-tracing-and-cost.md))                                                             | accepted           |
| C14 | PRD lists "DocumentReference + Binary" for the original fax | No Binary: DocumentReference links to the original in FaxToFHIR's store ([ADR 0015](adr/0015-exactly-once-write-original-in-own-store.md))                                        | accepted           |
