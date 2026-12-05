> **Public edition.** This is the public product and technical specification of FaxToFHIR. Market research, business strategy and personal planning sections of the original PRD are intentionally omitted. Section numbers are kept as in the original, so gaps (sections 2, 3, 14, 15) are expected.

**PRODUCT REQUIREMENTS DOCUMENT**

**FaxToFHIR**

AI Referral Intake Agent: faxed referrals to verified FHIR records, with a human approving every write

------------------------------------------------------------------------

**Owner:** Hamza Kamran

**Version:** 1.0, 5 December 2026

**Status:** Approved for build. Working name, rename freely.

# 1. The idea in one line

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<tbody>
<tr>
<td><p><strong>One line</strong></p>
<p>An AI intake agent that reads messy faxed referrals, extracts and verifies the patient, referrer, diagnosis and insurance details, finds duplicates, and drafts a complete FHIR referral in the EHR that a staff member approves with one click, backed by a full audit trail and published accuracy evals.</p></td>
</tr>
</tbody>
</table>

In plain terms: US clinics still receive most referrals as faxed PDFs. Front-desk staff re-type them into the EHR by hand. This project automates that work safely, the way a careful clinic would actually let software do it: the AI drafts, a person approves, nothing is written twice, and every number about accuracy is measured, not claimed.

# 4. Product overview

## 4.1 Problem statement

A specialty clinic receives hundreds of faxed referrals a month. Each one is a multi-page PDF, often a poor scan, sometimes handwritten, that mixes a referral form with clinical notes and an insurance card. A coordinator reads it, searches the EHR for the patient, creates or updates the patient, records the referring provider, the reason, the urgency and the insurance, attaches the document and starts scheduling. Each referral takes several minutes, errors cause denials and delays, urgent referrals can sit unread, and incomplete referrals bounce back and forth by fax.

## 4.2 Users

| **Persona** | **Needs** | **What they see** |
|----|----|----|
| Intake coordinator (primary user) | Clear queue, fast verification, never be blamed for an AI error | Review screen with the fax beside pre-filled fields, evidence highlights, one-click approve |
| Practice operations lead or COO | Faster turnaround, fewer lost referrals, proof it is safe | Ops dashboard: volume, turnaround, auto-draft rate, edit rate, urgent backlog |
| CTO or technical reviewer at the client | Sound architecture, security, no vendor lock-in, measurable quality | Architecture doc, eval report, audit trail, runbook, clean repo |

## 4.3 Goals

- Turn an inbound referral fax into an approved, complete FHIR referral in under 60 seconds of staff time for routine cases.

- Reach at least 95% exact-match accuracy on critical fields on a held-out, mixed-difficulty test set, measured and published.

- Guarantee no duplicate patients, referrals or documents under retries and crashes.

- Never write to the EHR without a named human approval, and record who approved what, when and from which evidence.

## 4.4 Non-goals

- Clinical decision-making, triage of medical urgency beyond flags the referrer wrote, or diagnosis.

- Real PHI. The project runs on synthetic data only.

- Replacing an EHR or building a scheduling system. It drafts into the EHR the clinic already has.

- Fully autonomous writes. Auto-approval is explicitly out of scope for v1.

# 5. End-to-end workflow

1.  **Receive.** A fax arrives through an eFax provider webhook, an email-to-PDF inbox, or a manual upload. The file is hashed (SHA-256) and stored encrypted. A duplicate hash is recognized and not processed twice.

2.  **Prepare.** Pages are split, rotated, deskewed and scored for image quality. Very poor pages are flagged early.

3.  **Classify and split.** Each page is classified (referral form, clinical notes, insurance card, lab result, prior auth decision, refill request, records request, cover sheet, junk). A packet containing several documents is split into its parts.

4.  **Extract.** OCR with layout and handwriting support produces text and coordinates. A vision LLM with a strict JSON schema extracts patient, referrer, reason, urgency, insurance and attachments, citing the page and region for every field.

5.  **Validate.** Deterministic checks run on every field: NPI check digit and NPPES lookup, ICD-10-CM code validity, date sanity, phone and ZIP formats, payer name normalization, and agreement between the OCR text and the LLM output.

6.  **Match.** The patient is searched in the EHR through FHIR. A scoring model proposes 'existing patient', 'possible duplicate, needs a human' or 'new patient', with the reasons shown.

7.  **Route.** The referral enters the review queue sorted by urgency and SLA. Urgent flags (for example 'STAT' or 'urgent' written by the referrer) jump the queue. Missing required information generates a draft request back to the referring office.

8.  **Review.** A coordinator sees the fax on the left and the drafted fields on the right. Low-confidence fields are highlighted, clicking a field jumps to its evidence on the page, and edits are captured.

9.  **Approve and write.** On approval, one FHIR transaction bundle writes Patient, Coverage, referrer, ServiceRequest, DocumentReference, Task and Provenance together, so it either fully succeeds or nothing is written. An idempotency key guarantees a retry never creates a second copy.

10. **Learn and report.** Reviewer edits flow into the eval dataset and the ops dashboard. Weekly metrics show accuracy, edit rate, turnaround and cost per referral.

# 6. Functional requirements

**Priority key:** P0 is required for the week-3 demo cut. P1 lands in week 4. P2 is a documented extension that never blocks shipping.

| **ID** | **Feature** | **Requirements** | **Priority** |
|----|----|----|----|
| F1 | Inbound channels | Webhook endpoint for an eFax provider (signature-verified), email-to-PDF ingest, drag-and-drop upload, and a simulator that 'faxes' sample files. Accepts PDF and TIFF up to 30 pages. SHA-256 dedupe. | P0 |
| F2 | Page preparation | Split, auto-rotate, deskew, image-quality score per page, thumbnail generation. Pages below the quality threshold are flagged 'needs re-fax'. | P0 |
| F3 | Classification and packet splitting | Page-level classifier for 9 document types plus 'other'. Groups pages into logical documents. Shows the type and confidence per page. | P0 |
| F4 | Field extraction with evidence | Strict schema (Appendix A). Every value carries page number, bounding box, raw text and confidence. Handwriting supported. Unknown is a valid answer; guessing is not. | P0 |
| F5 | Validation layer | NPI Luhn check plus NPPES Registry lookup (cached), ICD-10-CM validation against the CMS code set, date and age sanity, phone, ZIP and state checks, payer normalization, OCR-versus-LLM agreement check. | P0 |
| F6 | Confidence and routing | Field confidence combines model score, validator result and OCR agreement. Documents are routed to 'ready for review' or 'needs attention'. Urgent flags raise priority. SLA timers per document. | P0 |
| F7 | Patient matching | FHIR Patient search, weighted scoring on name (Jaro-Winkler), DOB, sex, phone, address and member ID. Three outcomes with reasons. The threshold is tuned on the eval set for precision first. | P0 |
| F8 | Review and approval queue | Queue with filters and SLA badges. Side-by-side viewer with evidence highlights, inline edit, approve, reject with reason, reassign. Keyboard shortcuts. Two roles: coordinator and supervisor. | P0 |
| F9 | FHIR write-back | Single transaction bundle, conditional create (If-None-Exist) on Patient and Practitioner, idempotency key per approval, retries with backoff, clear failure states. Adapter interface so a second FHIR server can be swapped in. | P0 |
| F10 | Audit trail and kill switch | Append-only audit log with a hash chain for tamper evidence. FHIR Provenance on every written resource naming the AI pipeline and the approving user. Global pause switch that stops all writes within one second. | P0 |
| F11 | Evals harness and report | Versioned dataset, per-field metrics, per-difficulty breakdown, regression gate in CI, HTML report published in the repo. | P0 |
| F12 | Observability and cost | Traces per document with PHI masked, latency per stage, token and OCR cost per referral, error rates. | P0 |
| F13 | Missing-information outreach | Detects missing required items (for example no insurance or no reason) and drafts a fax-back or letter to the referring office for staff to send. Recorded as a FHIR CommunicationRequest. | P1 |
| F14 | MCP tool server | MCP server exposing least-privilege tools: search_patient, list_review_queue, get_referral_draft, request_missing_info. Write tools require an approval token. OAuth-scoped. Staff can use it from Claude Desktop or any MCP client. | P1 |
| F15 | Eligibility check | Insurance eligibility via a clearinghouse test environment (Stedi test mode, 270/271 as JSON). Shows active coverage and plan before first visit. Mocked responses only. | P1 |
| F16 | Ops dashboard | Volume by day, median and p90 turnaround, auto-draft rate, field edit rate, urgent backlog, cost per referral. | P1 |
| F17 | Second EHR target | Run the same write path against HAPI FHIR to prove the adapter. Optional read-only check against a vendor sandbox after verifying access. | P2 |
| F18 | Prior auth packet module | Classify payer determination faxes, link them to the referral, and draft a prior auth checklist of missing documents. | P2 |
| F19 | Patient confirmation | SMS or voice confirmation for approved referrals (Twilio test credentials). | P2 |

# 7. Non-functional requirements

| **Area** | **Requirement and target** |
|----|----|
| Accuracy | Critical fields (patient name, DOB, member ID, referring NPI, reason for referral) at least 95% exact match after validation on the held-out set. Document-level 'zero critical errors' at least 85%. Classification at least 97%. Patient-match precision at least 98% at the chosen threshold. These are targets you set and then measure; the README reports the real numbers, even if lower. |
| Reliability | No duplicate FHIR resources across 50 forced crash-and-retry tests (worker killed mid-write). Every external call idempotent or guarded. Poison documents go to a dead-letter state, not an infinite loop. |
| Latency | p95 under 60 seconds from receipt to 'ready for review' for documents of 5 pages or fewer. Approval to FHIR write under 3 seconds p95. |
| Security | Encryption in transit (TLS) and at rest (KMS-backed storage). Role-based access. Short-lived tokens. Secrets in a secrets manager, never in the repo. |
| Privacy | No PHI in application logs or traces, enforced by an automated test that injects canary values and scans all logs. Minimum necessary data sent to models. Retention policy configurable. |
| Cost | Measure and report cost per referral for OCR and model calls. Design goal: low enough per referral that the business case is obvious against several minutes of staff time. |
| Maintainability | Prompts, schemas and thresholds are versioned config. Staff-facing policy text is editable without a developer. Every pipeline stage has unit tests. |
| Accessibility | Review UI keyboard-operable, WCAG 2.1 AA contrast, screen-reader labels on all controls. |

# 8. Architecture and technology

## 8.1 Design principles

- **Deterministic pipeline, bounded AI.** Each stage has one job, typed inputs and outputs, and its own tests. LLMs extract and explain; code validates and decides.

- **Humans own every write.** The system drafts; a named person approves. Approval is the only path to the EHR.

- **Exactly-once effects.** Idempotency keys, conditional creates, transactional outbox and FHIR transaction bundles.

- **Standards first.** FHIR R4 resources and US identifier systems, so any FHIR EHR is a target.

- **Model-agnostic.** A thin provider interface; switching between OpenAI and Claude on Bedrock is configuration.

## 8.2 Components

| **Component** | **Responsibility** |
|----|----|
| Ingest API (FastAPI) | Webhooks, uploads, email ingest, hashing, storage, creates the document record and enqueues work |
| Pipeline workers (Python) | Prepare, classify, OCR, extract, validate, match, route. Each stage is an idempotent job keyed by document and stage version |
| Job queue and outbox (PostgreSQL) | Durable jobs with SKIP LOCKED, retries with backoff, dead-letter state, transactional outbox for FHIR writes |
| Object storage (S3 or MinIO) | Original files, page images, OCR output, encrypted at rest |
| App database (PostgreSQL) | Documents, extractions, review tasks, edits, audit log, eval results |
| FHIR server (Medplum, self-hosted) | Acts as the clinic EHR: Patient, Coverage, Practitioner, ServiceRequest, DocumentReference, Task, Provenance; OAuth and access policies |
| Review app (Next.js) | Queue, document viewer with evidence overlays, approval flow, ops dashboard, admin settings |
| MCP server (Python MCP SDK) | Least-privilege tools for staff and agents over OAuth |
| Eval runner | Runs the pipeline on the dataset, computes metrics, writes the HTML report, gates CI |
| Observability | OpenTelemetry traces with PHI masking, Langfuse (self-hosted) for model calls, cost tracking |

## 8.3 Technology stack

| **Layer** | **Choice** | **Why this choice** |
|----|----|----|
| Frontend | Next.js (App Router), TypeScript, Tailwind, shadcn/ui, react-pdf (pdf.js) with highlight overlays | Mature, typed UI stack; overlays make evidence visible, which is the demo's wow moment |
| Backend | Python 3.12, FastAPI, Pydantic v2 | Best ecosystem for document processing; Pydantic models double as extraction schemas |
| Queue | PostgreSQL-backed jobs (Procrastinate or a hand-rolled SKIP LOCKED queue) plus transactional outbox | One fewer system than Redis or Celery, and job state commits in the same transaction as data |
| Data | PostgreSQL 16, S3-compatible storage (MinIO locally) | Simple, standard, auditable |
| EHR target | Medplum (open source, FHIR R4, OAuth, SMART on FHIR, access policies); HAPI FHIR as second target | A realistic EHR you can run locally and show; proves FHIR write-back end to end |
| OCR and layout | AWS Textract (forms, tables, handwriting) in the main path; docTR or PaddleOCR as a local fallback for development | Textract is HIPAA-eligible under the AWS BAA and handles handwriting; the fallback keeps development cheap |
| LLM | Vision-capable model via OpenAI (Structured Outputs) or Claude on Amazon Bedrock, behind one interface | Both have documented BAA paths, so the production story is credible |
| Agents | OpenAI Agents SDK for the bounded exception agent (missing-info drafting, ambiguous matches) | Well-documented bounded agent runtime (provider choice revisited in Phase 4, see PLAN.md) |
| Reference data | NPPES NPI Registry API, CMS ICD-10-CM code files, payer alias table | Free, official, deterministic validation |
| Eligibility (P1) | Stedi healthcare APIs in test mode | JSON in front of X12 270/271, fast to integrate, mock data available |
| Synthetic data | Synthea patients, Jinja2 + WeasyPrint referral templates, Augraphy degradation, handwriting fonts, phone photos of printed pages | Realistic, legally clean test data with known ground truth |
| Quality | pytest, Playwright for UI, eval regression gate in GitHub Actions | Every claim is backed by a test |
| Deploy | Docker Compose for the full stack; one small AWS instance for the public demo; Terraform module as P2 | A clickable demo for clients without production-scale cost |

# 9. Data model

## 9.1 Application tables (PostgreSQL)

| **Table** | **Key fields** |
|----|----|
| inbound_documents | id, source, received_at, sha256 (unique), storage_key, page_count, state, priority, sla_due_at |
| pages | document_id, page_no, quality_score, doc_type, doc_type_confidence, ocr_key |
| extraction_runs | id, document_id, model, prompt_version, schema_version, ocr_engine, cost_usd, latency_ms |
| extracted_fields | run_id, field_path, value, confidence, page_no, bbox, validator_status, validator_detail |
| patient_matches | document_id, candidate_fhir_id, score, features_json, decision |
| review_tasks | document_id, state, assignee, approved_by, approved_at, reject_reason |
| reviewer_edits | task_id, field_path, before, after, editor, edited_at (feeds the eval set) |
| fhir_writes | idempotency_key (unique), bundle_hash, state, attempts, response_ids, last_error |
| outbox | id, kind, payload, attempts, next_attempt_at, done_at |
| audit_events | id, actor, action, object_ref, payload_hash, prev_hash, created_at (append-only, hash-chained) |
| eval_runs / eval_results | dataset_version, git_sha, metrics_json; per-document and per-field outcomes |

## 9.2 Document state machine

RECEIVED, PREPARED, CLASSIFIED, EXTRACTED, VALIDATED, then READY_FOR_REVIEW or NEEDS_ATTENTION, then APPROVED or REJECTED, then WRITING, then WRITTEN or WRITE_FAILED. Every transition is an audit event. Only APPROVED can move to WRITING.

## 9.3 FHIR R4 resource mapping

| **FHIR resource** | **What it holds** | **Notes** |
|----|----|----|
| Patient | Name, DOB, sex, phone, address, identifiers | Conditional create; matched first to avoid duplicates |
| Coverage + Organization (payer) | Payer, member ID, group number, subscriber | Payer name normalized to a known organization |
| Practitioner / PractitionerRole + Organization | Referring provider and practice | Identifier system http://hl7.org/fhir/sid/us-npi; conditional create on NPI |
| ServiceRequest | The referral: requested specialty or service, reason (ICD-10-CM), priority, requester | The core clinical object of the referral |
| DocumentReference + Binary | The original fax and its page range | Linked from the ServiceRequest as supporting information |
| Task | Workflow status of the referral at the clinic | Focus is the ServiceRequest; owner is the intake team |
| Provenance | Who and what produced the data | Agents: the AI pipeline (as a Device, with version) and the approving Practitioner; entity: the source DocumentReference |
| CommunicationRequest (P1) | Request for missing information to the referrer | Created when outreach is approved |

# 10. AI design

## 10.1 Where AI is used, and where it is not

| **Stage** | **Method** | **Why** |
|----|----|----|
| Page classification | Small vision model call per page with a fixed label set; rules for obvious cover sheets | Cheap and accurate; rules remove easy cases |
| Field extraction | Vision LLM with strict JSON schema and required evidence per field | Handles layouts no template covers |
| Validation | Pure code | Must be deterministic and testable |
| Patient matching | Pure code with tuned weights | Explainable; safety-critical |
| Missing-info drafting | Bounded agent with read-only tools | Language generation is where LLMs help most |
| Write to EHR | Pure code after human approval | No model ever triggers a write |

## 10.2 Guardrails

- **Fax content is untrusted input.** Text inside a fax can never trigger a tool call. Extraction runs with no tools attached, so prompt injection inside a document has nothing to act on.

- **Evidence or nothing.** A value without a page citation is discarded. 'Not found' is preferred to a guess, and the schema allows it.

- **Minimum necessary.** Only the pages needed for a field are sent to the model. Fields not needed for intake, such as SSNs, are never extracted and are masked in stored OCR text.

- **Versioned prompts and schemas.** Every extraction records its prompt and schema version so results are reproducible.

- **Fallbacks.** If the model times out or returns invalid JSON twice, the document goes to manual review with OCR text pre-filled, never to a silent failure.

# 11. Evaluation plan

This section is what separates the project from demos. Clients ask 'how do you know it works?' and this answers with numbers.

## 11.1 Dataset (all synthetic)

| **Tier** | **How it is made** | **Count (target)** |
|----|----|----|
| Clean | Synthea patients rendered into 6 referral form layouts from different 'practices' | 80 |
| Degraded | Same documents passed through Augraphy (fax noise, skew, blur, compression, ink bleed) | 120 |
| Handwritten | Handwriting fonts for filled fields, plus about 30 forms filled by hand and scanned | 60 |
| Real-world capture | Printed and photographed or re-scanned on a phone | 40 |
| Packets and edge cases | Multi-document packets, missing insurance, two patients in one fax, wrong referral type, junk | 40 |

Split: 200 for development, 140 held out and never used while tuning. Ground truth JSON is generated from the same source data that rendered each document, so labels are exact.

## 11.2 Metrics

- Per-field exact match and normalized match, split by tier.

- Document-level zero-critical-error rate.

- Classification accuracy and packet-split accuracy.

- Patient-match precision and recall at the chosen threshold.

- Calibration: when the system says 'high confidence', how often is it right? This decides which fields reviewers can skim.

- Latency, cost per referral, and expected reviewer edits per document.

## 11.3 Process

- The eval runner executes on every pull request against a 40-document smoke subset and blocks merging on regression.

- A full run on the held-out set is recorded for each release and published as an HTML report linked from the README.

- Reviewer edits in the demo are exported as new labeled cases, showing a learning loop without retraining any model.

# 12. Security, privacy and compliance posture

## 12.1 Controls built into the project

- Role-based access (coordinator, supervisor, admin), OAuth with short-lived tokens, and FHIR access policies in Medplum.

- Encryption in transit and at rest; signed webhooks; secrets in a secrets manager.

- Append-only, hash-chained audit log plus FHIR Provenance on every write.

- PHI-free logs, enforced by a canary test in CI.

- Documented production path: AWS BAA covering Bedrock, Textract, S3, RDS and ECS; or OpenAI API under a BAA with Modified Retention or Zero Data Retention.

- Threat model one-pager: prompt injection via fax, misrouted fax, duplicate writes, insider misuse, model outage.

## 12.2 What to say, and never say, to clients

| **Say** | **Never say** |
|----|----|
| "HIPAA-aware architecture, built and tested on synthetic data" | "HIPAA compliant" or "HIPAA certified" (there is no such certification) |
| "Designed to run on BAA-eligible services such as Bedrock and Textract" | "Used by clinics" or "processed real referrals" |
| "95%+ on our held-out synthetic set; here is the report; we would measure on your de-identified samples first" | "95% accurate" without the dataset and conditions |
| "Every write needs human approval and is audited" | "Fully automated" or "no human needed" |

# 13. Build plan and milestones

Assumes about 25 focused hours a week. Architecture decisions are recorded as ADRs in docs/adr.

| **Week** | **Deliverables** | **Done when** |
|----|----|----|
| 1: Foundations and data | Repo, Docker Compose (Postgres, MinIO, Medplum, API, worker, web). Ingest and dedupe (F1). Page prep (F2). Synthetic data generator with all five tiers and ground truth. Audit log skeleton. | A fax dropped into the simulator appears as a document with page thumbnails; 340 labeled synthetic documents exist |
| 2: Extraction brain | OCR integration, classification and splitting (F3), schema extraction with evidence (F4), validators (F5), confidence and routing (F6), patient matching (F7), eval runner and first report (F11). | First honest eval report on the held-out set, with per-tier numbers |
| 3: Human loop and write-back (DEMO CUT) | Review queue and evidence viewer (F8). FHIR transaction write with idempotency and outbox (F9). Provenance, hash-chained audit, kill switch (F10). Tracing and cost (F12). Crash tests. Public demo deploy. | End-to-end: fax in, review, approve, resources visible in Medplum; 50 crash tests with zero duplicates; demo URL live |
| 4: Differentiators and packaging | Missing-info outreach (F13), MCP server (F14), eligibility check (F15), ops dashboard (F16). README, architecture doc, threat model, runbook. 3-minute Loom. Case study. | Loom recorded; README, case study and eval report published |

**If time runs short:** cut F15, then F16, then F14, in that order. Never cut evals, idempotency or the audit trail; they are the point.

# 16. Risks and mitigations

| **Risk** | **Likelihood** | **Mitigation** |
|----|----|----|
| Handwriting accuracy is below target | Medium | Publish per-tier results honestly; route low-confidence handwritten fields to review; show calibration |
| Medplum self-hosting takes longer than planned | Medium | Start with Medplum's hosted developer project for week 1; switch to self-hosted in week 3; HAPI FHIR as backup |
| OCR or model cost spikes during evals | Low | Cache OCR per page hash; run the full set only per release; use the local OCR fallback during development |
| Scope creep pushes the demo past week 3 | High | Hard P0 cut; P1 and P2 never block the demo |
| Overclaiming compliance in public materials | Medium | Use the say / never say table in all public materials |

# 17. Out of scope for this project

- Real PHI, real clinics, and any production deployment under a BAA.

- Auto-approval without a human, clinical triage, or diagnosis.

- Native integrations with proprietary EHR APIs that need vendor contracts. The FHIR adapter is the integration story.

- Billing, claims submission, and a full prior authorization submission flow.

# Appendix A. Extraction schema (abridged)

Every leaf field is an object with value, confidence, page and bbox. Shown here as field paths for readability.

| **Field path** | **Type and rule** | **Critical** |
|----|----|----|
| patient.name.given / family | String; as written; no inference | Yes |
| patient.birthDate | ISO date; must be in the past and imply age 0 to 120 | Yes |
| patient.sex | Enum: male, female, other, unknown | No |
| patient.phone / address | Normalized E.164 phone; US address with state and ZIP checks | No |
| coverage.payerName / memberId / groupNumber | Payer normalized to the alias table; member ID as written | Member ID: yes |
| referrer.name / npi / practice / phone / fax | NPI 10 digits, valid check digit and found in NPPES | NPI: yes |
| referral.specialty / service | Mapped to the clinic's service list | No |
| referral.reasonText / reasonIcd10\[\] | Free text plus ICD-10-CM codes validated against the code set | Reason: yes |
| referral.priority | Enum: routine, urgent, stat; only from explicit text | No |
| attachments\[\] | Types present in the packet, with page ranges | No |
| missing\[\] | Required items not found, with the rule that requires them | No |

# Appendix B. Sources

- MGMA and Insight Health, 'Agentic Impact for Intake and Beyond', Spring 2026 (MGMA 2026 Phone and Fax Solutions Survey, n=302): mgma.com

- Medical Economics, 'Prior authorizations remain manual at most health systems despite widespread AI use', 27 November 2026 (Innovaccer and CHIME report): medicaleconomics.com

- TechCrunch, 'How healthcare AI is transforming fax and document workflows' (2025 CAQH Index figures): techcrunch.com

- TechCrunch, 'The fax machine is the bottleneck in US healthcare, and VCs are starting to notice', 7 May 2026: techcrunch.com

- MobiHealthNews and Healthcare IT Today on Hello Patient's acquisition of Converse Health, September 2026

- Citybiz, Medsender and AdvancedMD referral intake integration, 18 November 2026

- HealthLeaders, 'Where AI Adoption Is Growing for Health Systems', 31 March 2026

- CMS, Interoperability and Prior Authorization Final Rule (CMS-0057-F) overview: cms.gov

- Holland and Knight, Alston and Bird, and Fierce Healthcare on the HIPAA Security Rule final action moving to July 2027 (July 2026)

- AWS HIPAA Eligible Services Reference (Amazon Bedrock, Bedrock AgentCore): aws.amazon.com/compliance/services-in-scope/HIPAA_BAA

- OpenAI Help Center, 'HIPAA eligible products and functionality': help.openai.com

- Medplum documentation (FHIR server, Bots, Subscriptions, OAuth and SMART on FHIR): medplum.com/docs

- Stedi healthcare clearinghouse documentation (eligibility checks, 270/271 JSON, test mode): stedi.com/docs

- CMS NPPES NPI Registry API: npiregistry.cms.hhs.gov/api-page

- AWS for Industries, 'Building healthcare AI agents with open-source AWS HealthLake MCP server'
