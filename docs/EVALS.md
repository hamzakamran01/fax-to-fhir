# Evals

Source: [PRD section 11](PRD.md). Code: `evals/`. The point of this project is that every accuracy number is measured, not claimed.

## 1. Dataset tiers (all synthetic)

| Tier                 | How it is made                                                                                    | Target count |
| -------------------- | ------------------------------------------------------------------------------------------------- | ------------ |
| `clean`              | Synthea patients rendered into 6 referral layouts (Jinja2 + WeasyPrint)                           | 80           |
| `degraded`           | Same documents through Augraphy: fax noise, skew, blur, compression, ink bleed                    | 120          |
| `handwritten`        | 30 forms filled in with handwriting fonts, 30 with real handwriting from NIST Special Database 19 | 60           |
| `real_world_capture` | Printed onto photographs of real folded and crumpled paper (UVDoc)                                | 40           |
| `packets_edge_cases` | Multi-document packets, missing insurance, two patients in one fax, wrong referral type, junk     | 40           |

Total 340. Ground truth JSON is produced from the same source data that rendered each document, so labels are exact.

How the generated tiers are made (`faxfhir-eval dataset`, run with `just data-build`):

- **Layouts**: boxed form, narrative letter, EHR printout, checkbox form, two-column form, and a 3-page fax (cover sheet, form, progress note). Date format, name order and sex notation vary per document from a seed; printed text is always derived from the case.
- **Degradation profiles** (Augraphy plus a controlled skew): `scan` (grayscale image PDF), `fax_fine` (G4 TIFF, 204 x 196 dpi), `fax_standard` (G4 TIFF, 204 x 98 dpi, half vertical resolution), `fax_heavy` (streaks, toner loss, up to 2.5 degrees of skew). The degraded tier uses 50 fine, 30 standard, 20 heavy and 20 scan.
- **Handwritten**: the fill-in fields of 30 forms use OFL handwriting fonts. Another 30 are written with real ink from [NIST Special Database 19](https://doi.org/10.18434/T4H01C), one person per document ([ADR 0026](adr/0026-real-handwriting-from-nist-sd19.md)). It is hand-printed, not cursive; spacing, punctuation and accents are drawn by our code. Reports list them as layout `handwritten:nist_ink`. Credit: National Institute of Standards and Technology. Changes made: writers sampled, characters cleaned, scaled and set into words.
- **Packets and edge cases** (40): two patients' referrals in one fax (8), referral with insurance card and lab pages (6), insurance section blank (6), one critical field blank (8: DOB, referrer NPI or reason), non-referral documents (8: records request, refill request, prior auth decision, lab result) and fax adverts (4). Deliberately blank critical fields are listed in `expected_missing`.
- **Phone captures** (40): our pages printed onto photographs of real folded, curled and crumpled sheets from the [UVDoc dataset](https://github.com/tanguymagne/UVDoc-Dataset), one sheet per page ([ADR 0030](adr/0030-phone-captures-on-photographed-paper.md)). Half are plain photos (`photo`), half look like a scanning app made them (`photo_scan`). Paper, folds and light are real; print, blur and noise are ours. Credit: UVDoc, MIT licence, Copyright (c) 2023 Tanguy Magne; changed by us.

Each case is used by at most one document. Case generation produces 360 cases; the plan uses 348.

Synthetic identities: Synthea patients; referring providers use **synthetic NPIs with valid check digits** and a recorded NPPES stub. Real providers' NPIs are never attached to fake referrals.

## 2. Splits

| Split      | Size                                   | Use                                              |
| ---------- | -------------------------------------- | ------------------------------------------------ |
| `dev`      | 200                                    | Prompt, threshold and weight tuning.             |
| `smoke`    | 40 (subset of dev, stratified by tier) | CI gate on every PR.                             |
| `held_out` | 140                                    | Release reports only. **Never used for tuning.** |

Enforcement:

- `evals/src/faxfhir_evals/splits.py::assert_split_allowed` refuses `held_out` unless `--release` is passed. Tested.
- The split assignment is a committed manifest (document id to split) generated once with a fixed seed: `evals/splits/seed-42.json` (ids, tiers and splits only). `dataset.check_splits` refuses a dataset that disagrees with it. Changing it needs an ADR (last change: [ADR 0025](adr/0025-dataset-rebuilt-with-pinned-synthea.md)). `seed-42.sha256.json` next to it holds the checksum of every document; runs on different documents are refused.
- Splits are grouped by patient: every document of one Synthea patient lands in the same split, so a patient seen while tuning never appears in the held-out set. The held-out share is met per tier. Smoke documents are generated and have no real handwriting, so the recorded gate is unchanged.
- Generated documents are not committed (`evals/datasets/` is gitignored); the generator, seed and manifest are, so the dataset is reproducible. The one exception is three older `dev` documents in [`samples/faxes/`](../samples/faxes/README.md), for trying the stack without building the dataset.

## 3. Metrics

- Per-field exact match and normalized match, by tier.
- Document-level zero-critical-error rate.
- Classification accuracy and packet-split accuracy.
- Patient-match precision and recall at the chosen threshold.
- Calibration (reliability of "high confidence").
- Latency (p50, p95 per stage), cost per referral, expected reviewer edits per document.

## 4. Acceptance targets (PRD section 7)

| Metric                                                          | Target |
| --------------------------------------------------------------- | ------ |
| Critical-field exact match after validation (held-out)          | >= 95% |
| Document-level zero critical errors                             | >= 85% |
| Classification accuracy                                         | >= 97% |
| Patient-match precision at threshold                            | >= 98% |
| Receipt to READY_FOR_REVIEW, p95, documents of 5 pages or fewer | < 60 s |
| Approval to FHIR write, p95                                     | < 3 s  |
| Duplicates across 50 forced crash-and-retry tests               | 0      |

These are targets. The README reports the real numbers, by tier, even when lower.

## 5. CI gate

- `just eval-smoke` runs on every PR in **replay mode**: per-document recordings in `evals/recordings/smoke/` (ground truth, OCR, model answers) are replayed through the worker's own steps, so the gate needs no documents, no secrets, costs nothing and works for pull requests from forks ([ADR 0011](adr/0011-eval-recordings-and-gate.md)).
- The gate compares the headline metrics with `evals/baselines/smoke.json` at zero tolerance (replay is deterministic). Improvements pass; refresh the baseline with `--update-baseline` and record the delta in DECISIONS.md. Until recordings and a baseline are committed it prints "gate not armed".
- `just eval-record` re-records a split with live OCR and model in the eval image (needed after any prompt or schema version bump). `just eval-full` runs live providers on `held_out` for a release and writes a report; published reports go in `evals/reports/<version>/` and the README links them.
- Every run writes `index.html`, `metrics.json` and `outcomes.jsonl`. Headline metrics: critical-field and all-field accuracy (normalized, after validation), zero-critical-error rate, page classification, packet split, patient-match precision and recall against a synthetic EHR (20% of patients withheld, two lookalikes each), **silent critical errors** (a wrong critical field shown without a highlight, in any document) and failed documents; per tier, per field, calibration, latency per stage and cost per referral.
- Reviewer edits from the demo are exported as new labeled dev cases (learning loop without retraining).

PRD correction (see PLAN.md): the PRD implies live model calls on every PR. Replay mode is used instead for cost, secrets and fork safety.
