# ADR 0018: Missing-information outreach from rules and a template, written through its own outbox

- Status: accepted
- Date: 2026-12-11
- Deciders: Hamza Kamran

## Context

PRD F13 asks the system to notice that a referral lacks something the clinic needs (insurance, a reason, clinical notes) and to draft a fax-back to the referring office for staff to send, recorded in the EHR as a CommunicationRequest. Intake teams today write these letters by hand; the PRD lists "missing info chased by phone" as one of the main delays.

Three questions had to be settled:

1. Who decides what is missing, and who writes the letter: rules, the extraction model, or an agent?
2. How the request reaches FHIR without breaking the rule that only human approval writes.
3. Whether outreach changes the referral's review state.

PLAN conflict C6 (agent runtime versus the model-agnostic goal) was left open for Phase 4 and depends on question 1.

## Decision

- **Rules decide what is missing.** `faxfhir_core.outreach` holds versioned rules (`RULES_VERSION`): patient identity, insurance, reason, requested service, referrer NPI, and clinical notes (no attachment classified as clinical notes). A value the validators marked invalid counts as missing unless a reviewer edited it. The rules read the reviewed values, so a fix in the review screen removes the item.
- **A template writes the letter, not a model.** `draft_letter` fills a fixed template with the patient's name and date of birth, the date the fax arrived, the numbered items and the clinic's return fax and phone (`FAXFHIR_CLINIC_*`). It cannot invent a requirement or a patient detail, it costs nothing, and the same items always give the same letter. Staff can edit it; the edit is what is recorded and printed.
- **Staff approve every request.** `POST /v1/documents/{id}/outreach` (permission `outreach:request`, coordinators and supervisors) needs an `Idempotency-Key`; a replay with the same key returns the first result, and reusing a key for another document is refused. Approval inserts an `outreach_requests` row in the same transaction as the `outreach.requested` audit event.
- **Its own outbox and relay.** `OutreachRelay` drains `outreach_requests` with the approval relay's protocol: SKIP LOCKED claim, lease takeover, the `writes_paused` kill switch before claim and before send, the shared retry policy, and a conditional create on every entry. The bundle holds the DocumentReference (same identity as the referral bundle, so the later referral write reuses it), the referrer Practitioner when the NPI is valid, the CommunicationRequest (`status=active`, `medium=FAXWRIT`, `about` the fax, `recipient` the referrer, `reasonCode` per item in `urn:faxfhir:missing-item`, the letter as payload, identifier `urn:faxfhir:outreach|<request id>`) and a Provenance conditional on the request tag.
- **Outreach never moves the referral.** The document stays in review; a referral can have several requests. "Mark as faxed" records who sent the letter and when (`outreach.sent`), because sending is a staff action outside the system until a fax provider is added.
- **C6 is closed: no agent runtime.** Nothing in the pipeline needs an agent loop. Model calls stay behind the provider interface (ADR 0005) with no tools; agents reach FaxToFHIR only through the MCP server (PLAN 4.2), where a write needs a staff approval token. No OpenAI Agents SDK dependency.

## Alternatives considered

- **LLM-drafted letters**: friendlier prose, but they can state a requirement the rules did not find or misspell a patient name on an outbound fax, add cost and latency, and need an eval set of their own. A template is enough for a list of items. A model could polish wording later, behind the same approval.
- **Adding the CommunicationRequest to the referral's approval bundle**: outreach usually happens before a referral can be approved, which is the point of asking.
- **Reusing `fhir_writes`**: it is keyed one row per document and its relay moves the document to WRITTEN; widening it would weaken both invariants.
- **Sending the fax automatically**: needs a fax provider account (a paid API) and an outbound-fax threat model; the request records the intent, and a sender can drain written requests later.

## Consequences

- Positive: missing items are found the same way every time and explained by rule; letters cannot hallucinate; every request is approved, audited, idempotent and visible in the EHR.
- Positive: the referral and the outreach share one DocumentReference, so the EHR shows both against the same fax.
- Negative: template letters read plainly, and a new missing-item kind needs a code change and a rules version bump.
- Negative: until a fax sender exists, staff print and fax the letter themselves and must remember to mark it as faxed.
