# ADR 0025: The eval dataset is rebuilt with a pinned Synthea release

- Status: accepted
- Date: 2026-12-20
- Deciders: Hamza Kamran

## Context

The committed split file could not be reproduced. Synthea came from a rolling "latest" build that can no longer be downloaded, it used the current date unless told otherwise, and its output order changed between runs. 124 of 340 split assignments differed on a rebuild. A published score on a dataset nobody can rebuild is a claim, not evidence.

## Decision

Rebuild the dataset once, before any model result is published, and pin everything it depends on:

- Synthea release v4.0.0, checked by sha256 before it runs; fixed run and reference date; patients sorted by id.
- New split assignment `evals/splits/seed-42.json`, made by the same code and the same seed.
- `evals/splits/seed-42.sha256.json` holds the checksum of every document. A run on different documents or splits is refused unless `--allow-drift` is given, and the report says whether the dataset was verified.

Two independent generator runs gave byte-identical cases.

## Consequences

- The held-out documents are new, and no prompt, threshold or rule was ever tuned on them. The old held-out set had been seen by the rules baseline only.
- Rules baseline numbers from `rules-v1` and `rules-v2` are on the old documents and cannot be compared with later reports. The baseline is measured again on the new set next to the model.
- The first model experiments of 2026-12-20 (model choice, the finding behind ADR 0024) were made on the old development documents.
- Changing the generator or a layout changes the checksums, so it needs a new ADR and new baselines.
