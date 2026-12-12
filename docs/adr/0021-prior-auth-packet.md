# ADR 0021: Prior auth packets from a rule-based parser, linked by staff

- Status: accepted
- Date: 2026-12-12
- Deciders: Hamza Kamran

## Context

PRD F18 (P2): classify payer determination faxes, link them to the referral, and draft a prior auth checklist of missing documents. The classifier already labels `prior_auth_decision` pages and splits them into segments; until now such a fax went to NEEDS_ATTENTION as `no_referral` and nothing more.

Determination notices are short, labeled forms ("Member ID:", "Reference #:", "Decision: APPROVED"). A new model prompt would need its own recordings, evals and an API key to verify, and it would read text that a sender controls.

## Decision

- **Parser, not a prompt.** `faxfhir_core.prior_auth.parse_determination` groups OCR words into lines and reads labeled values with fixed patterns: outcome (denial patterns first, so "not authorized" is never an approval), reference number, member name and id, requesting NPI (check digit lowers confidence when wrong), service and notice date. Every value carries evidence (page, box, raw text), confidence is pattern certainty times OCR confidence, and anything unread stays empty. `PARSER_VERSION` is stored with every result.
- **Parsed in the classify stage** from the OCR already in hand: no extra model call, no new stage. A fax of determinations only is flagged `prior_auth_decision`.
- **Staff link, the system suggests.** Suggestions score member id (0.6), name in either order with Jaro-Winkler at 0.9 or more (0.3) and the requesting NPI (0.1); member id plus one more signal is a strong match. Recent referrals (90 days) are always listed after the suggestions, because a degraded fax may leave the member id unread. Linking and unlinking are audited (ids and the outcome code only).
- **Checklist rules** (`RULES_VERSION` 1): payer and member id, coded diagnosis, requested service, valid ordering NPI and clinical notes are required; supporting results and an insurance card copy are recommended. A linked approval requires its reference number on file; a denial or pend asks for additional clinical information; a denial offers peer-to-peer review.
- **No FHIR write.** A link is an app-side note. Writing a ClaimResponse or updating the referral Task is left for when a target EHR needs it, and would go through the approval outbox like every other write.

## Alternatives considered

- **A determination extraction prompt**: better on degraded handwriting, but unverifiable here without live model runs and new eval labels; the parser keeps the module testable and free.
- **Automatic linking above a threshold**: saves a click, but a wrong link would attach another patient's denial to a referral. Linking stays a human decision.
- **Payer-specific requirement tables**: real payers publish them per service; inventing them would mislead. The checklist states general requirements and says so.

## Consequences

- Verified on the synthetic generator's determination template and through the API. On the two heavily degraded determination faxes in the edge-case tier, local Tesseract recovered only the outcome; the other fields stayed empty, which is the intended failure mode (nothing guessed). Textract on the production path should read more.
- Eval labels for determinations (auth number, outcome) are a follow-up, so the parser's accuracy can be measured per tier like the referral extraction.
