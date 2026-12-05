# Evals

Source: [PRD section 11](PRD.md). Code: `evals/`. The point of this project is that every accuracy number is measured, not claimed.

## 1. Dataset tiers (all synthetic)

| Tier                 | How it is made                                                                                                  | Target count |
| -------------------- | --------------------------------------------------------------------------------------------------------------- | ------------ |
| `clean`              | Synthea patients rendered into 6 referral layouts (Jinja2 + WeasyPrint)                                         | 80           |
| `degraded`           | Same documents through Augraphy: fax noise, skew, blur, compression, ink bleed                                  | 120          |
| `handwritten`        | Handwriting fonts for filled fields, plus about 30 forms filled by hand and scanned (manual task for the owner) | 60           |
| `real_world_capture` | Printed then photographed or re-scanned on a phone (manual task for the owner)                                  | 40           |
| `packets_edge_cases` | Multi-document packets, missing insurance, two patients in one fax, wrong referral type, junk                   | 40           |

Total 340. Ground truth JSON is produced from the same source data that rendered each document, so labels are exact.

Synthetic identities: Synthea patients; referring providers use **synthetic NPIs with valid check digits** and a recorded NPPES stub. Real providers' NPIs are never attached to fake referrals.

## 2. Splits

| Split      | Size                                   | Use                                              |
| ---------- | -------------------------------------- | ------------------------------------------------ |
| `dev`      | 200                                    | Prompt, threshold and weight tuning.             |
| `smoke`    | 40 (subset of dev, stratified by tier) | CI gate on every PR.                             |
| `held_out` | 140                                    | Release reports only. **Never used for tuning.** |

Enforcement:

- `evals/src/faxfhir_evals/splits.py::assert_split_allowed` refuses `held_out` unless `--release` is passed. Tested.
- The split assignment is a committed manifest (document id to split) generated once with a fixed seed. Changing it needs an ADR.
- Generated documents are not committed (`evals/datasets/` is gitignored); the generator, seed and manifest are, so the dataset is reproducible.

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

- `just eval-smoke` runs on every PR in **replay mode**: OCR and model responses are recorded fixtures, so the gate needs no secrets, costs nothing and works for pull requests from forks.
- The gate fails on a regression beyond tolerance against the last accepted baseline (`evals/baselines/smoke.json`, Phase 2).
- `just eval-full` runs live providers on `held_out` for a release, writes `evals/reports/<version>/index.html`, and the README links it.
- Reviewer edits from the demo are exported as new labeled dev cases (learning loop without retraining).

PRD correction (see PLAN.md): the PRD implies live model calls on every PR. Replay mode is used instead for cost, secrets and fork safety.
