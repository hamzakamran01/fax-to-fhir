# ADR 0023: A rule-based baseline behind the model interface

- Status: accepted
- Date: 2026-12-13
- Deciders: Hamza Kamran

## Context

Classification (F3) and extraction (F4) are model calls. Without a model key or recorded answers, a fresh clone accepts a fax and then stops: nothing is drafted, the review app is empty, the eval has nothing to score and there is no demo. The project's main claim, that the pipeline reads messy faxes well, had no number at all, and a model's number means little without something to compare it with. ADR 0004 keeps every model step bounded and schema-checked; nothing there needs the answer to come from a model.

## Decision

`FAXFHIR_LLM_PROVIDER=rules` selects a deterministic baseline that answers the same two prompts with the same schemas (`PacketClassification`, `ReferralDraft`):

- **Classification**: weighted key phrases per document type per page. A referral page with its own form labels starts a new document, so `split_packet` splits packets as before.
- **Extraction**: label-anchored geometry over OCR words. A value is read to the right of its label, or below it inside the label's column (boxed forms). Labels printed in both sections (name, phone, fax) go to the nearer section anchor (date of birth or NPI). Referral letters use sentence patterns; checkbox lists use the option after a check mark.
- It lives in `faxfhir_core.baseline` (pure, strictly typed) and `faxfhir_platform.llm.RulesProvider`. The provider reads the page images through the pipeline's cached OCR, so its words are the ones already stored, and every quoted value passes the same evidence grounding as a model's.
- It is recorded as model `rules-v<n>` (`BASELINE_VERSION`, bumped whenever its output changes) at zero cost, so reports, traces and the dashboard show which answers came from rules.
- It is the compose default when `FAXFHIR_LLM_PROVIDER` is unset. Before, a fresh clone defaulted to `replay` with no recordings, so every fax failed its classify stage and was dead-lettered.

It is a baseline, not the product path. The model remains the intended provider, and the baseline is the number the model has to beat.

## Alternatives considered

- **Fake recordings for the demo**: hand-written model answers replayed. Shows the UI, measures nothing, and recordings would have to be made per document.
- **Teach the baseline the generator's templates exactly**: higher scores on this dataset, useless on any other form. The rules use generic label vocabulary and geometry; layout-specific sentence patterns are limited to the referral letter.
- **A small open-source layout model** (LayoutLM style): a real alternative to a hosted model, but heavy (PyTorch) and needs training data with boxes. Possible later, measured against this baseline.

## Consequences

- `just up` with `FAXFHIR_LLM_PROVIDER=rules` gives working drafts with evidence, offline.
- The eval reports a baseline per tier. The rules were developed against the dev split only; the held-out numbers are reported as is.
- Known limits, visible in the per-tier numbers: Tesseract cannot read handwriting, and anything OCR drops (single letters in boxes, the rightmost column of a degraded form) is missing. Wrong values are routed to review: zero silent critical errors on dev.
- Any rule change bumps `BASELINE_VERSION` and is measured on dev before held-out.
