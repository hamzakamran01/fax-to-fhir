# Report `rules-v1`: the offline rules baseline

The first measured run of the full pipeline. The model is replaced by the deterministic rules
baseline (`FAXFHIR_LLM_PROVIDER=rules`, [ADR 0023](../../../docs/adr/0023-rules-baseline.md)), OCR
is Tesseract 5.3.4 with one OpenMP thread per page. No API key, no network, cost 0.

This is the floor the model has to beat, not the product's accuracy. The model release report
(PLAN 2.9) goes next to it under its own version.

| Split      | Documents | Critical fields exact | Zero critical errors | Classification | Split | Silent critical errors |
| ---------- | --------- | --------------------- | -------------------- | -------------- | ----- | ---------------------- |
| `dev`      | 160       | 78.3%                 | 47.5%                | 100%           | 98.8% | 0                      |
| `held_out` | 110       | 76.2%                 | 45.5%                | 98.1%          | 97.3% | 0                      |

The baseline was tuned on `dev` only. `held_out` was run once, with `--release`.

## Commands

```bash
faxfhir-eval run --split dev --mode live --env-file rules.env --out evals/reports/rules-v1/dev
faxfhir-eval run --split held_out --mode live --release --env-file rules.env --out evals/reports/rules-v1/held_out
```

`rules.env` holds `FAXFHIR_LLM_PROVIDER=rules` and `FAXFHIR_OCR_PROVIDER=local` (Tesseract).

## Caveats

- **Dataset drift.** The dataset was rendered with Synthea build `0857400` (2026-11-25). The
  generator does not pin a Synthea version, and this build gives different patients from the one
  that produced `evals/splits/seed-42.json`: 124 of 340 split assignments differ, and `held_out`
  has 12 handwritten documents instead of 24. Tier counts here are therefore not the README's
  planned counts. Pinning the jar is PLAN 6.3a.
- **70 documents pending.** The `real_world_capture` tier (PLAN 1.11, owner captures) and the
  documents that depend on it are not rendered, so `held_out` has 110 of 140 documents.
- **Handwriting.** Tesseract does not read handwriting; the baseline scores 0% zero-critical-error
  on that tier. This is the gap the vision model exists to close.
- **Routing.** The baseline reports confidence 0.70 to 0.85, below the routing thresholds, so
  98% of documents go to `NEEDS_ATTENTION`. That is the intended safe behaviour for a weak
  extractor: no wrong value was ever accepted silently.
