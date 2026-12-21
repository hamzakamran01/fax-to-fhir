# Progress log

One entry per working session, newest first. What changed, what was verified, what is next. The plan and its checkboxes live in [PLAN.md](PLAN.md).

Template:

```
## YYYY-MM-DD: <short title> (Phase N, tasks x.y)
Done:
Verified:
Not done / blocked:
Next:
```

---

## 2026-12-21: Phase 8 finished (tasks 8.6, 8.8, 8.11, 8.12, 8.13)

Done:

- The matcher compares every phone of a chart, and the test charts no longer contradict the faxes (8.13).
- An address whose webhook calls keep being rejected gets 429 before its body is read (8.8).
- `just a11y`: axe on every screen, tab, dialog and menu, light and dark, also in CI. Two kinds of problems found and fixed (8.6).
- `just drill`: several workers, backup, total loss, restore, comparison (8.11).
- Changelog for `v0.1.0` (8.12).

Verified:

- Held-out answers scored again without a model call: match recall 50.9% to 84.5%, no wrong match. The first number stays published.
- Drill with 12 clean faxes (14 pages, rules, no model): one worker 129 s, three workers 69 s after start-up, on a busy 8-core laptop. No stage failed or ran twice. After the restore 15 tables and 55 files were identical, 60 audit events verified, audit rows still locked, a repeated fax was recognized and a new one processed.

Not done / blocked:

- Accuracy is still below target: 92.8% of critical fields, 78.3% of documents without a critical error.
- axe finds only part of all accessibility problems. Nobody has used the app with a screen reader yet.
- The drill does not cover the Medplum database.
- For the owner: Dependabot alerts, retention days, topics, public demo.

Next:

- Accuracy on handwriting and heavily degraded faxes, tuned on development documents only.

## 2026-12-21: Second held-out run (Phase 7.11 and 8.10)

Done:

- `release-2` on all 138 held-out documents, model and rules baseline, published as it came out. README numbers updated.

Verified:

- Critical fields 92.8%, zero critical errors 78.3%, both below target. Page classification and match precision 100%. 7 silent critical errors, p95 57.7 s.
- On the 110 documents of `release-1`: critical fields 92.0% to 92.8%, zero critical errors 76.4% to 80.0%, silent critical errors 5 to 3.
- `match-eval` rerun: precision 99.3%, recall 81.7%. The README still had the numbers from before twins and misread IDs were part of it.

Not done / blocked:

- Match recall of 50.9% is measured against test records that contradict 54 of 116 known patients (8.13).

Next:

- 8.13, then 8.7, 8.8, 8.6, 8.11, 8.12.

## 2026-12-21: Phone captures, an audit, and the promises it found broken (Phase 7 and 8)

Done:

- All 340 documents exist: 40 phone captures on photographed real paper (1.11, ADR 0030).
- Fewer silent errors: an unsure OCR word confirms nothing (7.6), look-alike characters in member IDs are repaired by payer format (7.8), a misread member ID no longer hides a known patient (7.10), pages the OCR mostly guesses are flagged (7.7), unsure patient names are highlighted (7.9).
- [AUDIT.md](AUDIT.md): 13 findings. Phase 8 fixes them in order.
- SSNs are masked before storage and in model images (8.1). Retention deletes finished faxes when it is switched on (8.2, ADR 0031, migration 0016). Slow stages keep their lease (8.3). Dark photos are read and one weak page no longer stops a fax (8.4). Documents say only what the code does (8.5).
- Repairing misread diagnosis codes was tried and dropped, because it could invent a real but wrong diagnosis (8.9).

Verified:

- Model on development documents: phone captures 95.8% of critical fields (24) before the dark photo was fixed, and the 10 plain photos 100% after it, real ink 87.0% (18), heavy faxes 90.0% (10). No silent critical error in any of them. These rules were tuned on development documents, so these are not held-out results.
- Smoke gate: critical fields 98.3% to 99.1%.
- SSN masking changed none of 35,938 words on development pages. Retention, lease and shared-page tests ran against Postgres.

Not done / blocked:

- Real ink stays well below the 95% target.
- 8.6 to 8.8, 8.11 and 8.12 are open.

Next:

- Publish the second held-out run (8.10), then supply chain (8.7), rate limits (8.8) and the accessibility check (8.6).

## 2026-12-21: Real handwriting without a person to write it (Phase 1, task 1.12)

Done:

- The 30 forms reserved for filling in by hand are now written with real ink from NIST SD19, one of 48 pinned writers per document (ADR 0026). No NIST image is in the repository.
- `faxfhir-eval run --source` picks documents by how they were made, so `release-1` can be repeated on its own 110 documents.
- The owner kit only holds pages to photograph.

Verified:

- Full rebuild from scratch: the 270 earlier documents are byte-identical, the splits are unchanged, and two separate renders of the 30 new documents match.
- 136 odd-looking characters out of 15,230 checked by eye; one wrong label removed.
- Rules baseline on development handwriting: critical fields 34.3% with fonts, 24.1% with real ink, no silent critical errors. No paid calls.

Not done / blocked:

- The vision model has not been run on the new documents. That costs money and waits for the owner.
- 40 phone captures (1.11) wait for the owner.

Next:

- 7.6 re-fax check, 7.7 look-alike characters, 7.8 duplicate warnings. Tune on development documents only.

## 2026-12-21: First held-out model run (Phase 2 complete, Phase 7.4 and 7.5)

Done:

- Dataset rebuilt with pinned Synthea v4.0.0 and committed checksums (ADR 0025).
- Smoke split recorded, baseline committed, CI gate armed. A damaged recording makes it fail.
- Second read measured on 40 development documents: disagreed with 4 of 4 wrong identifiers and 2 of 325 right ones, but all errors were already highlighted. It stays off.
- The review app shows both readings when they differ; a test proves the second one never reaches the FHIR bundle.
- Evidence matching skips windows that cannot win: the replay gate went from over a minute to about 4 seconds with identical results.
- Held-out run `release-1`: critical fields 92.0%, zero critical errors 76.4% (both below target), classification 100%, match precision 100%, p95 41.3 s, 5 silent critical errors.

Spending: 337 model calls, 0.31 USD at list prices for the three runs of this entry.

Not done / blocked:

- The 70 hand-filled and phone-captured documents (1.11) wait for the owner.

Next:

- 7.6 re-fax check, 7.7 look-alike characters, 7.8 duplicate warnings. Tune on development documents only.

## 2026-12-20: Live eval harness, safety fixes and the second read (Phase 2 task 2.8, Phase 7)

Done:

- Harness: answer cache, hard spending limit, parallel runs, four outcomes per field, breakdowns by degradation and layout, FHIR validity of every bundle, `compare`, `report.md`, upper limits for small samples ([EVAL_PLAN.md](EVAL_PLAN.md)).
- Dataset: live runs refuse documents that differ from the committed checksums; the Synthea release, its run date and the patient order are pinned.
- Safety: identifiers must equal the OCR text to count as confirmed; referral pages OCR can hardly read are flagged for a re-fax; silent critical errors are counted in every document.
- Phase 7 started: independent second read of identifiers (ADR 0024, migration 0015, `FAXFHIR_SECOND_READ`), off by default.

Verified:

- ruff, mypy (164 files), 742 unit tests, 129 integration tests on Postgres, web lint, types, tests and production build.
- 40 development documents: `gpt-6-luna` 96.6% of critical fields against 84.6% for the rules baseline. Tuning data, not a release number.
- All 5 unhighlighted errors in that run were OCR mistakes the model had copied.

Not done / blocked:

- The smoke recordings, the armed CI gate (2.8) and the held-out run (2.9) wait for the dataset rebuilt with the pinned Synthea release.
- The second read has not been measured on real model answers yet (7.4).
- Mistakes worth remembering: the first paid runs used stale, partly unreadable renders (about 0.15 USD), and live latency was counted twice until it was checked.

Next:

- Rebuild the dataset, record the smoke split, measure the second read on it, then one held-out release run.

## 2026-12-10: Patient confirmation by SMS (Phase 5, task 5.3)

Done:

- Core: message template v1 (clinic and callback only), number normalization, reply classes, send outcomes, `SMSProvider` protocol (PR #64).
- Platform: migration 0014 `patient_confirmations`; simulated and Twilio providers; service for eligibility (approved referral, valid number, no opt-out, none active), unknown-send resolution and replies. Worker relay that sends at most once. API routes and the signed Twilio reply webhook. Permission `patient:confirm`.
- Review app: a Confirm tab on approved referrals (masked number, exact message, approve, history with reply badges, resolve unknown sends).
- Compose defaults to the simulated provider; `.env.example`, runbook, threat model, security notes, ADR 0022.

Verified:

- 19 core tests, 17 provider tests (Twilio outcome mapping on recorded responses, webhook signatures, factory), 6 flow tests against Postgres (send and replies, opt-out blocks later referrals, eligibility, no resend on timeout, rejection or provider bug, crash mid-send parks unknown, kill switch, roles), web helper tests.

Not done / blocked:

- No live Twilio call (no account here). Voice calls and delivery status callbacks are out of scope (ADR 0022).
- The Confirm tab was not clicked through in a browser this session.

Next:

- 5.4 Terraform module for the demo VM.

---

## 2026-12-12: Prior auth packet module (Phase 5, task 5.2)

Done:

- `faxfhir_core.prior_auth`: determination parser with evidence (outcome, reference number, member, requesting NPI, service, notice date), link suggestions (member id, name in either order, requesting provider), checklist rules v1 (PR #61).
- Migration 0013 `prior_auth_determinations`; the classify stage parses `prior_auth_decision` segments and flags determination-only faxes `prior_auth_decision`; service and API for the checklist, the determination view and staff links with audit events (PR #62).
- Review app: a Prior auth tab per referral (readiness, required and recommended items, linked payer decisions) and a determination panel on faxes without a referral (fields with confidence and page jump, suggestions, recent referrals, link and unlink). ADR 0021.

Verified:

- 31 core unit tests; classify integration tests; API flow tests (suggestion, link, relink no-op, checklist after a denial, unlink, audit chain without PHI, error codes); web helper tests, typecheck and lint.
- Real OCR check: the two degraded determination faxes of the edge-case tier through the worker's Tesseract gave the outcome only; small print was unreadable, and the parser left those fields empty rather than guessing.

Not done / blocked:

- The panels were not clicked through in a browser (no staff sign-in on hand this session).
- Determination fields have no eval labels yet, so parser accuracy per tier is not measured.

Next:

- 5.3 patient confirmation.

---

## 2026-12-12: HAPI FHIR as a second write target (Phase 5, task 5.1)

Done:

- `faxfhir_platform.fhir.http.FHIRHttpClient`: one REST client for search, transactions, error classes, logs and spans. `MedplumClient` adds client-credentials tokens, `HapiClient` an optional gateway bearer token.
- `FAXFHIR_FHIR_TARGET` (`medplum` or `hapi`) picks the server for patient search and writes; an unknown value fails at startup.
- Bundles reference the approving staff member by identifier (`urn:faxfhir:staff-practitioner`) when the target does not host staff; Medplum bundles are unchanged.
- 409 Conflict is now retryable: HAPI answers it to the loser of two overlapping conditional creates.
- Compose `hapi` profile, `just hapi-up`, `hapi-down`, `test-hapi`, `infra/scripts/wait_for.py`; ADR 0020; runbook section on switching the target.

Verified:

- Unit tests for both adapters and target selection (including 409, bearer token, no PHI in logs); relay integration test for the logical approver reference; full outreach and review write flows against Postgres.
- Live HAPI 8.6.0: replay creates nothing, six racing replays create nothing, four overlapping first writes leave exactly one copy (losers get 409 and their retry replays), the matcher finds a written patient, outreach replay; stable over 5 runs.
- Live Medplum contract tests still green after the refactor; the rebuilt worker container boots with `FAXFHIR_FHIR_TARGET=hapi` and searches HAPI over the compose network.

Not done / blocked:

- The 50-kill crash harness is Medplum-shaped (it pauses on the token request); HAPI's overlap behavior is covered by the live contract tests instead.

Next:

- 5.2 prior auth packet module.

---

## 2026-12-12: README, threat model and runbook (Phase 4, task 4.5)

Done:

- `docs/THREAT_MODEL.md`: assets, data flow with five trust boundaries, STRIDE per boundary with the control and the test behind each threat, four abuse cases, residual risks R1 to R6 (PR #57).
- `docs/RUNBOOK.md`: daily checks, kill switch, failed write triage by error class, dead letters, audit verification, backup and restore order, staff access, incident procedures (PR #58).
- README: current status, feature table, documentation map, and a results section with the measured system guarantees (0 duplicates over 200 forced kills, match precision 100% on dev, canary tests) and the per-tier extraction table left as pending.

Verified:

- Every runbook command and error class checked against the code (`faxfhir-db`, `faxfhir-staff`, `FHIRUnavailableError`, `FHIRAuthError`, `FHIRError`, `PUT /v1/writes/paused`); held-out tier counts computed from `evals/splits/seed-42.json`.
- Docs-only change; CI green on each PR.

Not done / blocked:

- Extraction accuracy by tier needs the live release run (2.8, 2.9), which needs `OPENAI_API_KEY`.
- Found while writing the runbook: a dead-lettered document cannot be replayed and a re-send is deduplicated (threat model R4).

Next:

- 4.6 demo script.

---

## 2026-12-12: Ops dashboard (Phase 4, task 4.4), F15 deferred

Done:

- 4.3 F15 eligibility deferred by the owner (PRD cuts it first; mocked responses prove little). The design for picking it up is a DECISIONS row.
- `faxfhir_platform.ops_metrics`: volume by day, received-to-decision and received-to-written turnaround (p50, p90), auto-draft rate, field edit rate, urgent backlog.
- `GET /v1/metrics/operations` (`metrics:view`) and the `/dashboard` page: KPI tiles, referrals per day chart with a table view, pipeline stage table, 7/30/90 day window, sidebar link.
- Shipped as PRs #45 (metrics), #46 (endpoint), #47 (page) and this docs PR.

Verified:

- Integration tests over seeded documents (empty window, decision-day volume, percentiles, rates, backlog) and for the endpoint (401, 403, 422, body without field values); web helper tests; production build.
- Not done: a browser click-through (needs a staff sign-in).

Next:

- 4.5 README results table, threat model page, runbook.

---

## 2026-12-11: MCP server (Phase 4, task 4.2)

Done:

- `apps/mcp`: `list_review_queue`, `get_referral_draft`, `search_patient`, `request_missing_info`, served over streamable HTTP as an OAuth protected resource (Medplum as authorization server) or over stdio for local use.
- No credentials in the MCP server: every call forwards the caller's token to the API or to Medplum FHIR search. Tokens are verified through `GET /v1/me` (30-second cache); RBAC permissions act as scopes.
- Write tool in two calls: a content-bound HMAC approval token (user, document, items, letter hash, request id, 10-minute expiry), the person's confirmation on both protocol generations, and the bound request id as the idempotency key.
- Bootstrap registers the `faxfhir-mcp` PKCE client and writes the approval key to `infra/.env.mcp`; compose runs the `mcp` service on 127.0.0.1:8010 with a health check. ADR 0019.

Verified:

- 30 MCP unit tests (tools, annotations, output shaping, permissions, approval binding, expiry, forgery, draft change, confirmation over both protocols, token cache, API outage, PHI log canary) and 2 integration tests through the real API, Postgres, the outreach relay and the audit chain.
- Live stack: `just health` green with the new service; the protected resource metadata names Medplum's issuer exactly; an unknown token is refused with 401 after the API says no.
- Found and fixed while testing: `httpx` logged patient search URLs at INFO, and stdio mode would have written logs into the protocol stream.
- Not done: a full OAuth sign-in from a real MCP client (needs an interactive staff sign-in).

Next:

- 4.3 eligibility check (F15).

---

## 2026-12-11: Missing-information outreach (Phase 4, task 4.1)

Done:

- `faxfhir_core.outreach`: versioned missing-item rules (patient identity, insurance, reason, requested service, referrer NPI, clinical notes), a template letter with a request reference, and the outreach bundle (DocumentReference shared with the referral bundle, referrer Practitioner, CommunicationRequest, Provenance), conditional create on every entry.
- `outreach_requests` outbox (migration 0012), `OutreachRelay` in the worker beside the approval relay, permission `outreach:request` for coordinators and supervisors.
- API: `GET /v1/documents/{id}/outreach`, `GET .../outreach/letter`, `POST .../outreach` (Idempotency-Key), `POST /v1/outreach/{id}/sent`.
- Web: a Missing info tab to choose items, edit the letter, approve, print and mark as faxed.
- ADR 0018, which also closes C6 (no agent runtime).

Verified:

- 27 core unit tests; 7 integration tests through API, outbox, relay and the conditional FHIR fake (replay, shared DocumentReference, invalid NPI, permissions, kill switch, lost response, permanent failure, lease takeover, audit chain).
- Live Medplum contract: an outreach bundle sent twice creates nothing the second time and the CommunicationRequest is searchable by its identifier.
- The web panel is covered by typecheck, lint and helper tests only; it was not clicked through in a browser this session (no local staff sign-in on hand).

Next:

- 4.2 MCP server.

---

## 2026-12-11: Demo deploy kit (Phase 3, task 3.9)

Done:

- Merged PR #40 (3.7 crash tests and 3.8 tracing). A later local branch `test/crash-tests` re-implemented 3.7 with the orphan Binary window counted rather than removed; it stays local and unmerged.
- `faxfhir-medplum-bootstrap --web-base-url` (or `FAXFHIR_WEB_BASE_URL`) sets the staff sign-in callback; a rerun moves an existing client.
- `faxfhir-demo staff` (demo coordinator and supervisor, invited once, roles audited) and `faxfhir-demo secure-admin` (idempotent replacement of Medplum's default super admin password).
- Setup clients retry Medplum 429s after the advertised wait.
- `infra/docker-compose.demo.yml` with Caddy (automatic TLS, three hostnames, security headers, query strings out of access logs), a `demo-admin` tools container, `just demo-init`, `demo-seed`, `demo-ps`, `demo-down`; `infra/scripts/demo_env.py` writes the VM's env with fresh secrets. ADR 0017, [DEPLOY.md](DEPLOY.md).

Verified:

- Unit tests for the bootstrap redirect, demo staff, admin password, 429 retry and env script; integration test for demo role grants.
- Full rehearsal on fresh volumes with `DEMO_DOMAIN=demo.localhost` (Caddy's internal CA): every `demo-init` step, PKCE sign-in through Caddy to `/v1/me` as the demo coordinator, Secure httpOnly cookies, cross-origin POST 403, HTTP to HTTPS 308, HSTS, no `Server` header, default admin password refused, self sign-up refused ("Registration is disabled"), two synthetic faxes seeded (202). The rehearsal found and fixed three problems: Medplum refuses project creation with registration off, its auth rate limit trips during setup, and OAuth codes reached Caddy's access log.

Not done / blocked:

- The live URL needs the owner: a VM, a domain with three DNS records, and `OPENAI_API_KEY` for live extraction (DEPLOY.md lists the steps).
- 2.8 smoke recording and 2.9 held-out run still wait for `OPENAI_API_KEY`.

Next:

- Phase 4: 4.1 missing-information outreach.

---

## 2026-12-07: Tracing and cost per referral (Phase 3, task 3.8)

Done:

- `faxfhir_platform.telemetry`: OpenTelemetry SDK with an OTLP/HTTP exporter (new dependencies `opentelemetry-sdk` and `opentelemetry-exporter-otlp-proto-http` 1.45.3, standing approval). Off until `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Every span passes `MaskingSpanExporter`: allow-listed attribute keys, known span names only, exception events reduced to the type, status descriptions dropped. FastAPI's own server spans go through the same mask; its OpenTelemetry logs (exception text) are off.
- Spans: `stage` per job attempt, `fhir.write` per relay attempt, `fhir.search` and `fhir.transaction` per Medplum call (resource type and status, never parameters).
- `stage_runs` (migration 0011): one row per stage attempt, failed ones included, with duration, tokens, model cost, OCR pages and OCR cost, written in the job outcome's transaction. Classification cost is now recorded (it was not before); OCR is priced per engine run, cache hits free.
- `GET /v1/metrics/pipeline?days=N` (new permission `metrics:view`, supervisor and admin): per-stage p50 and p95, failed runs, cost per document (mean, p50, p95, total), approval-to-write p50 and p95.
- Opt-in Jaeger 2.13.0 (`observability` compose profile); Langfuse not bundled (C13 closed). ADR 0016.

Verified:

- Trace canary test: synthetic values in API paths, query strings and bodies, a stage exception message, FHIR search parameters and a full approval write; present in raw spans, absent from every exported span.
- Metrics test: exact cost per document (two OCR pages, two model calls), latency percentiles, permission checks (coordinator 403, signed out 401).
- The metrics test caught a clock bug: approval-to-write came out at -3.4 s because `approved_at` is the API host's clock. It now uses two database timestamps.
- Live OTLP export into a throwaway Jaeger 2.13.0: one trace with `stage` and `fhir.search`, only allow-listed tags, no canary.
- `just check` equivalent green (491 unit tests, mypy 125 files, ESLint, Prettier, tsc, 37 Vitest tests). Full integration suite 95 passed with live Medplum, both crash targets included. One earlier full run had a single failure in `test_validate_integration`; it passed alone three times and in the full rerun (the Docker VM clock-step flake noted on 2026-12-06).

Not done / blocked:

- Not yet seen on the running compose stack (it stays on the old images until both open branches merge; see the 3.7 entry).
- The F16 dashboard (4.4) will read `/v1/metrics/pipeline`; there is no web view yet, to stay clear of the UI redesign in progress.

Next:

- 3.9 demo deploy (one VM, TLS, synthetic data). Needs the owner: VM provider, domain and DNS.

## 2026-12-07: Crash tests and exactly-once write (Phase 3, task 3.7)

Done:

- Crash tests (`apps/worker/tests/test_crash_writes.py`, `just crash-test`, `just crash-test-live`): 50 hard kills (TerminateProcess or SIGKILL) of real worker processes over 46 approvals. Deterministic points through a chaos FHIR endpoint and a row lock: after the claim, transaction in flight, committed with the response lost, and response received before success is recorded (10 each). Then 10 random moments and 4 double crashes. A surviving relay takes over when the lease expires; no clock is faked.
- Found and closed a duplicate path: the original fax was a FHIR Binary uploaded before the bundle, and Medplum cannot make that exactly-once. It has no Binary search (so no conditional create), no update-as-create, no Binary history, and a body limit near 1 MB, all probed live. Owner chose to keep the original in our own store: DocumentReference now links to `/api/v1/documents/{id}/original` (new API route) with size and SHA-1. Bundle version 2, migration 0010 drops `binary_reference`, `upload_binary` removed. ADR 0015.
- Found and fixed with the live run: Medplum's rate limiter answers HTTP 200 with every entry 429, which the relay treated as a permanent `ValueError` (WRITE_FAILED). Failed entries are now classified like HTTP statuses (429 and 5xx retry).
- Relay lease is now a setting (must exceed the FHIR request timeout); the worker reads `FAXFHIR_WEB_BASE_URL` for the link.

Verified:

- Fake target: 50 kills, zero duplicates, zero non-conditional writes, 46 of 46 documents WRITTEN, one `fhir.written` each, audit chain intact (about 60 s).
- Live Medplum 5.2.18, three runs: 50 kills each, every approval's Patient, Coverage, DocumentReference, ServiceRequest, Task and Provenance found exactly once by approval tag. One run was throttled (4 transactions answered 429 per entry), retried, still zero duplicates.
- Mutation check: making one bundle entry unconditional fails the crash test (76 violations flagged).
- `just check` equivalent green (ruff, format, mypy 121 files, 485 unit tests, ESLint, Prettier, tsc, 37 Vitest tests); full integration suite 93 passed, including both crash targets and the live contract tests.

Not done / blocked:

- The compose stack was not rebuilt: its API would apply migration 0010 while the in-progress UI redesign branch still maps `binary_reference`. Rebuild (`just up`) after both branches are merged.
- Integration tests ran on a throwaway Postgres 16.16 container (port 5440), because the compose database password sits in `infra/.env`.

Next:

- 3.8 tracing and cost (OpenTelemetry with PHI masking), then 3.9 demo deploy.

## 2026-12-07: Review UI redesign (Phase 3, owner request before 3.7)

Done:

- Design system: semantic oklch tokens for light, dark and system themes (`light-dark()`, theme cookie), Geist type, Radix-based primitives (button, badge, card, dialog, dropdown menu, tabs, radio cards, tooltip, kbd, meter, skeleton, toasts).
- App shell: navigation rail with live queue and failed-write counts, EHR write switch status, account menu with theme choice and sign-out, skip link, permanent synthetic-data strip.
- Sign-in: split layout explaining the product's safety model.
- Review queue: workload tiles (overdue, due within 1 h, needs attention, ready, assigned to you) that act as filters, status tabs with counts, filter chips, dense table with priority accents, claim and review actions, toasts, shortcuts dialog. API adds a whole-queue `summary`.
- Review workspace: document viewer with thumbnails, page navigation, zoom, evidence toggle, legend and a floating label on the selected box; field panel by section with confidence meters, flags, edit history and inline edit; patient match panel with radio cards; document tab; approve confirmation that lists what will be written; reject with coded reasons; reassign; live write tracker (approved, sending, written or failed with retry); keyboard shortcuts for the whole flow.
- Write operations page: kill switch with confirmation, outbox counts, failed writes with retry.

Verified:

- Web tests 49 passing (format, filters, approval summary, workspace helpers); queue API integration tests updated.
- In the browser against the live stack, dark and light themes: sign-in, queue, review (j selects the flagged field and its evidence), approve confirmation, write tracker reached "Written to EHR" in under 3 s, operations page. Fixed a table column shift found there (pseudo-element on a table row).

Not done / blocked:

- No automated axe audit or screen reader pass yet; contrast was chosen per token pair, not measured by a tool.

Next:

- 3.7 crash tests.

## 2026-12-07: Evidence viewer and FHIR write-back (Phase 3, tasks 3.3 to 3.6)

Done:

- 3.3 evidence viewer at `/documents/{id}`: page images with SVG evidence boxes, click a field to jump to its evidence (and a box to its field), j and k walk the fields with flagged ones first, inline edit validated per field kind, patient choice (required for a possible duplicate), approve, reject with a coded reason, supervisor reassign and write retry, live write status. API: document detail, page image, field edit, approve (Idempotency-Key), reject, retry-write, staff list. Migration 0009 (review columns, `reviewer_edits`, `fhir_writes`).
- 3.4 bundle builder (`faxfhir_core.fhir_bundle`): one deterministic transaction bundle per approval, conditional create on every entry, Provenance conditional on an approval tag; Medplum adapter `transact` and `upload_binary`.
- 3.5 outbox relay (`faxfhir_worker.relay`): claim with SKIP LOCKED and a lease, Binary uploaded once, jitter backoff on 429, 5xx and network errors, immediate failure on other 4xx, WRITE_FAILED after the last attempt, supervisor retry.
- 3.6 Provenance on every write, audit events for edit, approve, write, failure and retry, kill switch API and queue page control (checked before claim and right before send).
- ADR 0014; DATA_MODEL, SECURITY and ARCHITECTURE updated.

Verified:

- Core tests for edit parsing, approval rules and bundle mapping; adapter tests for transact and Binary; 10 integration tests for the whole flow with a conditional-create fake (lost response replay, kill switch before and during an attempt, permanent failure and retry, exhaustion, lease takeover, duplicate patient choice, stale and ownership guards).
- Live contract test against Medplum: the same bundle sent twice creates nothing the second time and keeps one Provenance.
- Live end to end on the stack: PKCE sign-in, viewer page, page image, edit, edit refused without Origin, approve, worker wrote to Medplum within a second (one ServiceRequest, one Provenance with Device and Practitioner agents). Kill switch held a second approval with no attempt used; after resume it was written in 1.1 s. No synthetic values found in api, worker or web logs.
- `just check` green; full integration suite 91 passed (two timing flakes on one run, a Medplum search and a classify test, passed on rerun and alone).

Not done / blocked:

- The viewer was exercised through HTTP, not visually in a browser; an accessibility pass with a screen reader is still worth doing.
- Model stages still wait for `OPENAI_API_KEY`, so real uploads stop before extraction; the live run used a seeded synthetic document.

Next:

- Phase 3 remainder per PLAN.md.

## 2026-12-07: Web sign-in and review queue (Phase 3, tasks 3.1 and 3.2)

Done:

- Web sign-in (ADR 0013): PKCE through Medplum in Next.js route handlers, tokens sealed in an httpOnly cookie, `/api/v1` proxy with an Origin check, server-side refresh, sign-out. `just medplum-bootstrap` now also creates the session key in `infra/.env.web`. 3.1 complete.
- Review queue: migration 0008 (assignment and a partial queue index), `faxfhir_platform.review_queue`, `GET /v1/queue` with filters and paging, claim and supervisor reassign or release (audited), SLA badges (`faxfhir_core.routing.sla_status`), `/queue` page with filters, pagination and keyboard shortcuts. 3.2 complete.
- Owner asked for fewer, larger commits and PRs; this PR bundles both tasks.

Verified:

- Unit tests for cookie sealing (tamper, wrong key, wrong purpose), PKCE (RFC 7636 vector), open-redirect guard, token exchange and refresh; integration tests for queue order, every filter, badges, claim exclusivity, reassignment rules and audit chain.
- Live with the stack: PKCE sign-in, forged `state` refused, httpOnly cookie without token text, "No role assigned" until a grant, proxy upload refused without a same-origin Origin, path traversal 400, sign-out ends the session, supervisor lands on `/queue` and sees the real queue, no tokens in web or API logs.

Not done / blocked:

- Evidence viewer, approve and reject are 3.3; `/documents/{id}` is a placeholder.
- Model stages still wait for `OPENAI_API_KEY`, so new uploads stop before extraction.

Next:

- 3.3 evidence viewer, then 3.4 to 3.6 write-back, bundled.

## 2026-12-07: Staff auth and RBAC, API side (Phase 3, task 3.1)

Done:

- Owner chose Medplum as the staff identity provider. `faxfhir_core.rbac` (roles, permissions, separation of duties), `staff_roles` table (migration 0007) with audited grant and revoke, `faxfhir-staff` CLI and `just staff`.
- `faxfhir_api.auth`: ES384 verification against Medplum's JWKS, issuer, expiry, client allow-list, Practitioner profile; `require(permission)` dependency; `GET /v1/me`. Upload now needs `document:upload` and is attributed to the Practitioner; the unauthenticated upload switch is gone.
- `just medplum-bootstrap` also creates `faxfhir-web` (public, PKCE, 15-minute tokens) and writes its id to `infra/.env.auth`, which only the API loads. ADR 0012.

Verified:

- Unit and integration tests for tokens (expired, wrong issuer, unknown key, foreign signature, `alg: none`, worker token, wrong client), roles, revocation, attribution, CLI.
- Live: a synthetic practitioner signed in to Medplum with PKCE through `faxfhir-web`; `/v1/me` gave 403 `no_role`, then 200 after `just staff grant`; upload 202 audited as the Practitioner; a tampered token 401; no token text in API logs.
- The container build caught `pyjwt` being only a transitive dependency; now declared.

Not done / blocked:

- Web sign-in (Next.js PKCE flow, session, refresh) is the remaining part of 3.1.
- Local `infra/.env` has no `FAXFHIR_WEBHOOK_SECRETS` (compose warns); the webhook fails closed until it is set. `FAXFHIR_ALLOW_UNAUTHENTICATED_UPLOAD` can be removed from it.

Next:

- 3.1 web sign-in, then 3.2 review queue.

## 2026-12-07: Eval runner, metrics, report and replay gate (Phase 2, task 2.8)

Done:

- Worker decision steps shared with the evals (`faxfhir_worker.steps`), so the eval runs production code (PR #33).
- Outcome model and metrics: exact and normalized field accuracy, critical-field accuracy, zero-critical-error rate, classification, packet split, end-to-end match precision and recall, silent critical errors, calibration, latency per stage, cost per referral; overall and per tier (PR #34).
- Runner with replay, record and live modes; per-document recordings; synthetic EHR with withheld patients and lookalikes; HTML, JSON and JSONL report; zero-tolerance baseline gate; `just eval-image`, `eval-record`, `eval-full`; ADR 0011.

Verified:

- Record then replay of a synthetic document gives an identical outcome; an oracle model scores 100% critical fields, proving the harness ceiling; prompt changes miss; the CLI gate passes on an unchanged baseline and fails on a regression.
- Eval image on real smoke documents: prepare and Tesseract OCR run, the model step stops with `ReplayMissError` (no key yet).

Not done / blocked:

- Smoke recordings and `evals/baselines/smoke.json` need `OPENAI_API_KEY` and `FAXFHIR_OPENAI_MODEL` in `infra/.env`, then `just eval-record smoke` and `uv run faxfhir-eval run --split smoke --replay --update-baseline`. Until then CI prints "gate not armed".
- On this Windows host the Docker VM clock can step back by seconds (measured 4.1 s twice in a minute), which can make a local integration test see a just-queued job as not yet due. CI on Linux is unaffected.

Next:

- Record the smoke split and arm the gate (owner key), then 2.9 held-out release run.
- Meanwhile: Phase 3 (3.1 auth and RBAC).

## 2026-12-07: Patient matching stage and Medplum adapter (Phase 2, task 2.7)

Done:

- Candidate search in core (`patient_search`): facts from the extraction, four blocking queries (birth date, swapped day and month, name prefix, swapped names) with coverages included, FHIR Patient and Coverage to candidates.
- Medplum adapter (`faxfhir_platform.fhir`): client credentials with token cache and refresh on 401, timeouts, 429 and 5xx as retryable errors, logs without search values. `just medplum-bootstrap` creates a dedicated project and worker client and writes `infra/.env.medplum`.
- Match stage between validate and route, per segment, idempotent, audited; `patient_matches` table (migration 0006); new `insufficient_data` decision. Route now reads the match row and refuses a segment without one.
- ADR 0010; ARCHITECTURE and DATA_MODEL updated.

Verified:

- `just check` green: 388 Python tests, 3 web tests, ruff, mypy (99 files).
- 60 integration tests green on the compose Postgres, including the migration drift check and a live contract test against Medplum 5.2.18 (synthetic patient found by the blocking queries, decided `existing`).
- `just up`: migration 0006 applied, worker healthy with the match stage enabled.

Not done / blocked:

- Model stages still need `OPENAI_API_KEY` and `FAXFHIR_OPENAI_MODEL` in `infra/.env`.
- Matcher thresholds are code defaults; moving them into the versioned thresholds file comes with tuning in 2.8.
- Local integration runs use a `faxfhir_test` superuser role on the compose Postgres, `FAXFHIR_TEST_DATABASE_URL=postgresql://faxfhir_test:faxfhir_test@127.0.0.1:5433/postgres` (use 127.0.0.1: `localhost` tries IPv6 first on Windows and stalls).

Next:

- 2.8 eval runner: metrics, per-tier breakdown, HTML report, smoke baseline, CI gate.

## 2026-12-06: OCR, LLM providers, classify, extract, validate (Phase 2, tasks 2.1 to 2.5)

Done:

- 2.1 OCR: Tesseract 5 adapter (subprocess, TSV) in the worker image, Textract adapter, page-hash OCR cache (ADR 0009).
- 2.2 LLM: OpenAI Structured Outputs and Bedrock Converse adapters, record and replay, versioned prompt registry.
- 2.3 Classify stage: one model call per document (`classify_page/v1`), deterministic packet split into `pages.segment_no`.
- 2.4 Extract stage: strict `ReferralDraft` (`extract_referral/v1`), OCR-grounded evidence checks, results in `extractions`.
- 2.5 Validate stage: F5 validators and OCR agreement per field, CMS FY2027 ICD-10-CM code set (`just icd10-download`).

Verified:

- `just check` green (350 passed); worker integration tests run prepare through validate on local Postgres 16.
- Real Tesseract 5.5.0 in the worker image; both pipeline schemas accepted by OpenAI strict mode.

Not done / blocked:

- Model stages untested against a live model: needs `OPENAI_API_KEY` and `FAXFHIR_OPENAI_MODEL` in `infra/.env`.

Next:

- 2.6 route stage, 2.7 match stage, 2.8 eval runner.

## 2026-12-06: Generator part 3 and CI repair (tasks 1.9, 1.10)

Done:

- 1.9 generator part 2 merged: six referral layouts rendered with Jinja2 and WeasyPrint in the generator image.
- 1.10 generator part 3: Augraphy degradation profiles (scan, fax fine, standard, heavy) with explicit skew, handwriting fonts, packets and edge-case documents (cover sheets, lab results, insurance cards, refill and records requests, prior auth decisions, junk ads), owner print kits, manifest and patient-grouped splits; `just data-build` and `just data-attach`.
- Split manifest committed as `evals/splits/seed-42.json` (document id to split only, no case data).
- CI repair: `render/degrade.py` had reached main before `render/specs.py` and augraphy, breaking mypy; removed in PR #18 and restored here with its dependencies.

Verified:

- `just check` green: 297 tests passed, 6 skipped (WeasyPrint needs Pango outside the generator image).
- `just data-build` (seed 42): 270 generated documents, 70 owner documents planned with truth and print kits.

Not done / blocked:

- 1.11 is an owner task: print, hand-fill and phone-capture the 70 owner documents.
- Dependabot PRs #4 (node 26 image), #10 (valkey 9) and #11 (@types/node 26) wait for a local `just up` check.

Next:

- 2.1 OCR providers.

## 2026-12-05: Page prep, generator, validators, matching, routing (tasks 1.7, 1.8, 2.5 to 2.7)

Done:

- 1.7 page preparation: pdfium/Pillow loading with page and pixel limits, orientation, projection-profile deskew, quality score, thumbnails; idempotent prepare stage that routes to PREPARED or NEEDS_ATTENTION and enqueues classify.
- 1.8 generator part 1: Synthea runner and CSV loader, synthetic providers with valid NPIs, fictional 555-01xx phones, payer alias table, ICD-10-CM reason catalog, exact ground-truth model; `faxfhir-eval generate`.
- 2.5 validators: birth date, NANP phone to E.164, ZIP and state, ICD-10-CM shape and code-set lookup, NPI, member id shape, OCR agreement; NPPES stub and cached https client.
- 2.7 patient matching: Jaro-Winkler, swapped-name and DOB-transposition aware, precision-first decisions; `faxfhir-eval match-eval` harness.
- 2.6 routing: versioned `thresholds.json`, field confidence = model x validator x agreement, reason codes, priority from explicit text only, SLA due times and queue order.

Verified:

- 220 unit tests green; worker and api integration tests green against local PostgreSQL 16.
- Real Synthea run (seed 42): 340 cases from 170 patients, all NPIs valid, every payer represented, 18 uninsured.
- Matching on those patients: precision 1.0, recall 0.94, review rate 0.20 at the default threshold.

Not done / blocked:

- Docker engine still returns HTTP 500 (Docker Desktop needs a restart, see top of this file's previous entry). Blocks 1.9 (WeasyPrint rendering runs in Docker), live S3 and Medplum checks.
- Stage wiring for 2.5 to 2.7 waits for OCR and LLM providers (2.1, 2.2: provider choice and keys need the owner).

Next:

- Owner: restart Docker Desktop; decide OCR engine (C12) and LLM provider keys for 2.1 and 2.2.
- Then 1.9 rendering, 2.1 and 2.2 adapters, classify and extract stages.

## 2026-12-05: Persistence, queue, audit, storage, logging, ingest (Phase 1, tasks 1.1 to 1.6)

Done:

- `packages/platform` (new): SQLAlchemy 2 models, hand-written Alembic migration 0001, `faxfhir-db` CLI (upgrade, current, verify-audit).
- Audit log: hash-chained, insert-only (triggers block UPDATE, DELETE, TRUNCATE), advisory-lock serialized appends, payload hashed not stored, allow-listed `detail`.
- Job queue: `SKIP LOCKED` claim with lease, fencing on `(locked_by, attempts)`, backoff with jitter, dead letter, reaper for crash loops. Worker runner commits stage output and job completion in one transaction.
- Document transitions with optimistic locking and audit; kill-switch flag (fails closed).
- S3 object store adapter (SeaweedFS or AWS) plus in-memory store; content-addressed keys in core.
- Redacting JSON logging: allow-listed extras, no format args, exception class and frames only, third-party text muted; canary test.
- Ingest: signed fax and email webhooks (HMAC, 5 min replay window, secret rotation), upload route (off by default), SHA-256 dedupe including concurrent uploads, `faxfhir-fax-sim` CLI.
- CI: new integration job runs against a Postgres 16 service container.

Verified:

- `just check` green: 91 unit tests (Python), 3 Vitest tests, ruff, mypy (40 files), ESLint, tsc.
- 43 integration tests green against a real PostgreSQL 16.11 (portable binaries on this machine, port 5433), including concurrent claims, lease expiry, fencing, trigger blocks, tamper detection and 8-way concurrent duplicate uploads.

Not done / blocked:

- Docker still not used. SeaweedFS adapter tested with botocore stubs only; a live S3 round trip waits for `just up`.
- Local `infra/.env` needs two new keys (see `infra/.env.example`, ingest section): `FAXFHIR_WEBHOOK_SECRETS` and `FAXFHIR_ALLOW_UNAUTHENTICATED_UPLOAD`.

Next:

- 1.7 page preparation (needs image and PDF libraries: owner approval), 1.8 generator part 1.

## 2026-12-05: Project foundation (Phase 0, tasks 0.1 to 0.9)

Done:

- Public PRD edition, architecture, data model, AI design, evals, security, plan, decisions, ADRs 0001 to 0008.
- uv workspace (`packages/core`, `apps/api`, `apps/worker`, `apps/mcp`, `evals`) and pnpm workspace (`apps/web`).
- Core stubs: extraction schema (Appendix A), `DocumentState` with transition table, provider Protocols.
- Docker Compose stack with healthchecks; justfile; pre-commit with gitleaks and repo guard; CI workflow; issue and PR templates; Dependabot.

Verified:

- `just check` green locally: ruff, mypy (16 files), ESLint, Prettier, tsc, 20 pytest tests, 3 Vitest tests.
- All pre-commit hooks pass on every file (gitleaks, repo guard, commit-msg guard).
- Pushed tree scanned: no private files, business content or personal email.

Not done / blocked:

- `just up` not verified: the Docker Desktop Linux engine returned HTTP 500 and then hung on this machine. Compose file, Dockerfiles and healthchecks are written but have not run yet. Fix: restart Docker Desktop (or `wsl --shutdown`, then start Docker Desktop), then `just up` and `just health`.
- Medplum admin UI reachability (http://localhost:3000) not yet confirmed, same cause.

Next:

- Phase 1, task 1.1 (database layer and migrations).
