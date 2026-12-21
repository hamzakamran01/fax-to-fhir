# ADR 0028: Repair look-alike characters by payer format

- Status: accepted
- Date: 2026-12-21
- Deciders: Hamza Kamran

## Context

The member ID is the field the model gets wrong most often. In 58 development documents 13 of 52 were wrong, and many differ from the truth in one look-alike character: a handwritten `1` read as a slash, an `O` for a `0`, a `5` for an `S`. A wrong member ID also hides the patient from the match search.

A payer's format says which positions hold a letter and which a digit. An `O` in a digit position can only have been a `0`.

## Decision

- After extraction, code replaces a look-alike character in a member ID when the format of the recognised payer decides it. Digit positions: `O` to `0`, `I`, `L`, `/` and `|` to `1`, `S` to `5`, `B` to `8`, `Z` to `2`. Letter positions: `0` to `O`, `5` to `S`, `8` to `B`, `2` to `Z`.
- The repair is kept only if the whole ID then fits the format. A `1` in a letter position stays, because it may be an `I` or an `L`.
- The evidence quote keeps the text as it was read. A value that is not in its own quote gets the validator warning `repaired_characters`, so the reviewer always sees a repaired ID highlighted, whatever the OCR says.

## Consequences

Measured on development documents by replaying recorded answers, so without any model call:

| Measure                                | Before | After |
| -------------------------------------- | ------ | ----- |
| Right member IDs (52)                  | 39     | 44    |
| Right IDs made wrong                   |        | 0     |
| Real handwriting, critical fields (18) | 84.3%  | 87.0% |
| Real handwriting, match recall         | 41.2%  | 58.8% |
| Smoke set, critical fields (40)        | 98.3%  | 99.1% |

- The before column of the real handwriting rows is the first model run; thresholds version 4 ([ADR 0027](0027-an-ocr-guess-confirms-nothing.md)) changes highlights only, not values.
- One of six repairs gave an ID that was still wrong, because another character was misread too. That is why a repair never counts as confirmed.
- The formats in this project are simplified and the test data is generated from the same formats, so the gain is an upper estimate. A real deployment has to load its own payer formats.
- The replaced pairs were chosen on the same documents. The next held-out run has to confirm them.

## Alternatives considered

- **Repair NPIs with the check digit**: no gain. All 6 wrong NPIs had one digit read as another digit or a digit missing, and the check digit already stops them.
- **Suggest the repair and keep the wrong value**: needs a new field in the schema and the review app, and the patient search would still use the wrong ID.
- **Tell the model the formats in the prompt**: invites it to invent characters that fit.
