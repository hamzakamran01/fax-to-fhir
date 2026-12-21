# Report `release-1`: first vision model run on the held-out split

`gpt-6-luna` (no reasoning effort, high image detail) and the offline rules baseline on the same 110 synthetic held-out documents. The model was run on this split once. The numbers are published as they came out.

| Measure                                      | Target | Rules baseline | `gpt-6-luna` |            |
| -------------------------------------------- | ------ | -------------- | ------------ | ---------- |
| Critical fields correct                      | >= 95% | 77.5%          | **92.0%**    | **missed** |
| Documents with zero critical errors          | >= 85% | 45.5%          | **76.4%**    | **missed** |
| Page classification                          | >= 97% | 98.7%          | 100%         | met        |
| Patient-match precision                      | >= 98% | 100%           | 100%         | met        |
| Processing time p95 (queue wait not counted) | < 60 s | 10.0 s         | 41.3 s       | met        |
| Patient-match recall                         |        | 58.2%          | 59.3%        |            |
| Silent critical errors                       |        | 0              | 5            |            |
| Documents sent for attention                 |        | 98.2%          | 58.2%        |            |
| Valid FHIR R4 bundles                        |        | 93 of 93       | 103 of 103   |            |
| Model cost per referral                      |        | 0              | 0.002 USD    |            |

Full reports: [model](gpt-6-luna/report.md), [baseline](rules-baseline/report.md). Every extracted value is in `outcomes.jsonl.gz` in each folder.

## Where the errors are

| Documents                      | Count | Critical fields correct | Zero critical errors |
| ------------------------------ | ----- | ----------------------- | -------------------- |
| Heavily degraded (`fax_heavy`) | 10    | 63.3%                   | 30.0%                |
| Handwritten                    | 12    | 72.2%                   | 16.7%                |
| Everything else                | 88    | 98.1%                   | 89.8%                |

1. **Very poor pages and handwriting** hold 42 of the 52 critical errors in 22 of the 110 documents. Only 1 of the 10 heavily degraded documents was flagged for a re-fax, so the legibility check is too lenient for them.
2. **Member IDs** are 22 of the 52 critical errors. Fifteen are in the 22 documents above. In the other 88 documents, 7 of the 10 critical errors are member IDs, 6 of them look-alike characters (`0` and `O`, `1` and `I`, `6` and `G`); the other 3 errors are lost accents. Member IDs have no check digit to catch this.
3. **Patient matching is too cautious.** 37 documents were flagged as a possible duplicate, and for 12 of them that was the only reason. Of the 64 documents sent for attention, 39 had no critical error.

## Silent critical errors

Five wrong critical values in 4 documents were shown without a highlight: three lost accents ("Martin" for "Martín"), one misread given name ("Rubig" for "Rubie") and one member ID with a wrong last digit. Counting every field, 8 of 110 documents (7.3%) showed a wrong or missing value without a highlight, at most 12.7% with 95% confidence.

## Caveats

- The same model scored 98.3% on 40 development documents. That sample was small, with only 4 handwritten and 3 heavily degraded documents; this held-out result is the one to quote.
- All documents are synthetic. Handwriting is drawn with fonts. The 70 documents that must be filled in by hand or photographed (PLAN 1.11) are not made yet, so `held_out` has 110 of its 140 documents.
- Time includes uploading page images from a home connection with a slow uplink, with two documents processed at a time.
- The second read ([ADR 0024](../../../docs/adr/0024-independent-second-read.md)) was off, which is the default.
- These documents have now been seen once. Nothing may be tuned on them.

## Reproduce

```bash
just data-gen && just data-build   # same documents: checksums are verified
just eval-full --source generated --max-cost 0.35     # needs OPENAI_API_KEY, about 0.22 USD
just eval-baseline held_out --release --source generated
```

`--source generated` leaves out the 12 documents in real handwriting that were added after this run ([ADR 0026](../../../docs/adr/0026-real-handwriting-from-nist-sd19.md)).

Model answers can vary slightly between runs. The baseline does not vary.
