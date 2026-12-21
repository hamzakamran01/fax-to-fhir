# ADR 0027: An OCR guess confirms nothing

- Status: accepted
- Date: 2026-12-21
- Deciders: Hamza Kamran

## Context

An identifier is shown without a highlight when the model's value equals the OCR text at that place. The model sees the OCR text, so it can copy a mistake, and the check then finds that the OCR agrees with itself ([ADR 0024](0024-independent-second-read.md)). On typed faxes this is rare. The first model run on real handwriting ([ADR 0026](0026-real-handwriting-from-nist-sd19.md)) had it in 1 of 18 development documents and 3 silent critical errors in 12 held-out documents.

The OCR engine reports how sure it is of every word. That number was stored and not used.

## Decision

Agreement on an identifier, date or code counts only if the OCR was at least 50 percent sure of every word it used (`ocr_agreement.confirm_min_confidence`, thresholds version 4). Below that the field is treated like a disagreement: lower confidence, a highlight, and a stop for critical fields.

The limit comes from 289 agreeing values in 58 development documents:

| OCR confidence of the least sure word | Agreeing values | Wrong |
| ------------------------------------- | --------------- | ----- |
| Below 0.5                             | 13              | 4     |
| 0.5 or more                           | 276             | 0     |

The held-out documents were not looked at, only their summary numbers.

## Consequences

- On those 58 documents no unhighlighted value is wrong any more (891 shown), and 8 correct values more are highlighted. The limit was chosen on the same documents, so the next held-out run has to confirm it.
- With 0 wrong in 276, the true rate above the limit can still be up to 1.1 percent (95 percent confidence).
- It costs nothing: no model call, no new dependency.
- Patient names follow the same limit since thresholds version 5. On 80 development documents that highlights 5 more of 139 correct names and sends no document to a person that was not going there already. It has not caught an error there, because no wrong name was shown.
- Other text fields, such as the address, are not covered. They are compared by similarity.
- Confidence is defined by the OCR engine. Changing the engine means measuring the limit again.

## Alternatives considered

- **Turn on the second read** (ADR 0024): independent, but it costs a model call per referral and sends another request with page images.
- **Highlight every handwritten field**: safe, but a reviewer who sees everything highlighted stops looking at highlights.
