# ADR 0026: Real handwriting comes from NIST Special Database 19

- Status: accepted
- Date: 2026-12-21
- Deciders: Hamza Kamran

## Context

Half of the handwritten tier (30 of 60 documents) was reserved for forms filled in by hand. Nobody is available to do that, so the documents stayed empty and every handwriting result came from fonts. A font repeats the same shape for every letter, which people do not.

The replacement must be real ink, must be able to write our synthetic values with exact labels, and must have a licence that fits a public Apache-2.0 repository.

## Decision

Write the values with characters from [NIST Special Database 19](https://doi.org/10.18434/T4H01C): scans of hand-printed forms by about 3,600 people, with checked labels.

- 48 writers with enough samples of every digit are pinned in `nist_ink_index.json` (byte range, sha256, labels). Each document is filled in by one writer, and no writer fills in two.
- The characters keep the size relations and pen width of their writer. Several samples of a character are used in turn, so repeated letters differ.
- No NIST image is committed. `faxfhir-eval dataset` downloads the pinned ranges (8 MB of a 568 MB archive) and refuses any that do not match.
- All 15,230 sampled characters were compared with those of other writers. 136 looked odd and were checked by eye: one label was wrong and is left out.
- The case, form and split of every document are the ones planned before. Only the way the values are written is new. Their manifest `source` is `nist_ink` and their layout is `handwritten:nist_ink`, so reports show them apart from the font documents.

**Licence.** NIST's [data licence](https://www.nist.gov/open/license) allows copying, changing and redistributing with credit and a note of changes. The page of this database does not link a licence itself; its data.gov catalogue entry links to that one. The credit and the change note are in the index file and in [EVALS.md](../EVALS.md).

## Alternatives considered

- **IAM, CVL**: real words and cursive, but for non-commercial use only.
- **GNHK**: CC BY 4.0, but whole words from photos. It cannot write our names, dates and identifiers.
- **Handwriting synthesis models**: any text in any style, but a model can write a wrong character, and then the label is wrong too.
- **More fonts**: free and simple, but the same weakness as before.

## First result

Rules baseline with Tesseract on the development documents only, 18 of each kind:

| Handwriting | Critical fields correct | All fields correct | Silent critical errors |
| ----------- | ----------------------- | ------------------ | ---------------------- |
| Fonts       | 34.3% (37 of 108)       | 29.8%              | 0                      |
| Real ink    | 24.1% (26 of 108)       | 23.5%              | 0                      |

Fonts were the easier test for this baseline. The samples are small and use different patients and forms, so the size of the gap is uncertain. The vision model has not been run on these documents yet.

## Consequences

- This is real ink in assembled words, not forms that people filled in. Joined (cursive) writing is not covered. Spacing, punctuation, accents and missing dots on `i` and `j` are drawn by our code. People also cross things out and squeeze words in; these documents do not.
- The writers are Americans of the early 1990s who were asked to print neatly.
- The dataset has 300 finished documents instead of 270. The 270 keep their checksums, so `release-1` can still be repeated on its own documents. Its 110 held-out documents do not include the 12 new ones.
- The 40 `real_world_capture` documents still need a printer and a phone (PLAN 1.11).
