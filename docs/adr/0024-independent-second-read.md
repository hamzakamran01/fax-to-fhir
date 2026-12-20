# ADR 0024: An independent second read of identifiers

- Status: accepted (measured, stays off by default, see "Measurement")
- Date: 2026-12-20
- Deciders: Hamza Kamran

## Context

The reviewer's time goes to highlighted fields, so the dangerous error is a wrong value that is **not** highlighted. The main defence was OCR agreement: the model's value is compared with the OCR words under the cited box.

The first model runs on development documents (40 documents, `gpt-6-luna`) showed that this defence is circular. The prompt contains the OCR text, so the model can copy an OCR mistake, and the copy then "agrees with the OCR". All 5 unhighlighted field errors were of this kind: the wrong value was, character for character, what the OCR had misread. Two of them were member IDs. Requiring an exact match instead of 85 percent similarity is right in itself (one wrong digit in twelve is 92 percent similar) but caught none of the five.

The metric hid it too: "silent critical errors" only counted documents in the ready queue, and both referrals were flagged for an unrelated reason.

## Decision

Read the fields again with a reader that cannot copy: a second, small model call that gets the **page image only**, never the OCR text or the first answer. Deterministic code compares the two answers.

- Fields: the ones where a single character matters (names, birth date, member ID, group number, NPI, phone and fax numbers).
- Different answers highlight the field with the reason `readers_disagree`. The second value is never written and never replaces the first: a person decides.
- The second reader leaving a field empty is not a disagreement; it is recorded as "not confirmed".
- The prompt and schema are versioned (`verify_identifiers/v1`) like every other prompt.

## Alternatives considered

- **Remove the OCR text from the main prompt.** Simplest, and it would make the existing check independent. It also removes help the model uses on faded text, and changes every extraction number at once. Worth measuring later as a prompt version.
- **Ask the same question several times and vote.** The repeats share the OCR text, so they repeat the copied mistake.
- **A second OCR engine.** Independent, but another heavy dependency, and weak on handwriting, where the problem is worst.
- **Check digits.** NPIs have one and it already catches errors. Member IDs do not.

## Consequences

- One extra model call per referral. The cost and the latency are reported, not assumed.
- Both readers are the same model, so they can still misread the same blurred digit the same way. The check lowers the risk; it does not remove it, and the report keeps counting unhighlighted errors.
- More highlights means more reviewer work. The check is only worth having if it catches errors at a small increase in highlighted fields; both numbers are published.

## Measurement

40 development documents, `gpt-6-luna`, 39 referrals, 2026-12-20:

| Measure                                              | Result                       |
| ---------------------------------------------------- | ---------------------------- |
| Wrong identifiers where the second reader disagreed  | 4 of 4 (all member IDs)      |
| Correct identifiers where it disagreed (false alarm) | 2 of 325                     |
| Unhighlighted errors it added a highlight to         | 0 (there were none to catch) |
| Second value was the right one                       | 2 of the 4                   |
| Extra cost per referral                              | 0.0005 USD (about 24%)       |
| Extra time per referral (median)                     | 2.8 s                        |

It is a sharp signal, but the stricter checks of thresholds v3 had already highlighted all four errors, so this sample shows no extra safety. It stays off. The held-out set is not used to decide this. What would change the answer: a development sample that contains unhighlighted errors.

## Rollout

`FAXFHIR_SECOND_READ=on` enables it.

One more condition before it is on by default with several workers: the extract stage then makes two model calls inside one five-minute job lease, so a very slow provider could let a second worker reclaim the job and pay twice (no duplicate rows or writes). The stage needs a heartbeat between the calls.
