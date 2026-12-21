# Report `release-2`: all 138 held-out documents

`gpt-6-luna` (no reasoning effort, high image detail) and the offline rules baseline on every held-out document, with the code of commit `d12f0b9`. New since [`release-1`](../release-1/README.md): 12 forms in real handwriting, 16 phone captures on real paper, and the rule changes of PLAN 7.6 to 7.10 and 8.1 to 8.4. The numbers are published as they came out.

| Measure                                      | Target | Rules baseline | `gpt-6-luna` |            |
| -------------------------------------------- | ------ | -------------- | ------------ | ---------- |
| Critical fields correct                      | >= 95% | 70.2%          | **92.8%**    | **missed** |
| Documents with zero critical errors          | >= 85% | 39.9%          | **78.3%**    | **missed** |
| Page classification                          | >= 97% | 98.9%          | 100%         | met        |
| Patient-match precision                      | >= 98% | 100%           | 100%         | met        |
| Processing time p95 (queue wait not counted) | < 60 s | 11.5 s         | 57.7 s       | met        |
| Patient-match recall                         |        | 50.9%          | 50.9%        |            |
| Silent critical errors                       |        | 0              | 7            |            |
| Valid FHIR R4 bundles                        |        | 103 of 103     | 131 of 131   |            |
| Model cost per referral                      |        | 0              | 0.002 USD    |            |

Full reports: [model](gpt-6-luna/report.md), [baseline](rules-baseline/report.md). Every extracted value is in `outcomes.jsonl.gz` in each folder.

## The same 110 documents, before and after

| Measure                      | `release-1` | `release-2` |
| ---------------------------- | ----------- | ----------- |
| Critical fields correct      | 92.0%       | 92.8%       |
| Zero critical errors         | 76.4%       | 80.0%       |
| Patient-match recall         | 59.3%       | 64.8%       |
| Silent critical errors       | 5           | 3           |
| Documents sent for attention | 64          | 67          |

The gain is small. Most model answers are the same as in `release-1` (see caveats), so this shows what the rules around the model changed.

## By kind of document

| Documents                          | Count | Critical fields correct | Zero critical errors | Silent critical errors |
| ---------------------------------- | ----- | ----------------------- | -------------------- | ---------------------- |
| Clean                              | 33    | 99.5%                   | 97.0%                | 0                      |
| Phone captures on real paper       | 16    | 97.9%                   | 87.5%                | 2                      |
| Real handwriting (NIST SD19)       | 12    | 86.1%                   | 50.0%                | 2                      |
| Handwriting drawn with fonts       | 12    | 72.2%                   | 16.7%                | 0                      |
| Heavily degraded fax (`fax_heavy`) | 10    | 65.0%                   | 30.0%                | 0                      |

The 34 handwritten and heavily degraded documents hold 51 of the 59 critical errors. The other 104 documents hold 8. Six of the 10 heavily degraded documents were flagged for a re-fax (1 in `release-1`).

## Silent critical errors

Seven wrong critical values were shown without a highlight: three lost accents ("Martin" for "Martín"), two misread handwritten names ("Nedta" for "Nedra", "Jonas" for "Jones") and two reasons for referral on phone captures (one lost its last words, one read "few" for "new"). Counting every field, 6.5% of the documents showed a wrong or missing value without a highlight, at most 11.1% with 95% confidence.

## Patient matching: half of this test contradicts itself

Recall of 50.9% is lower than the matcher deserves, and the fault is in the test. A synthetic patient can appear in several documents, and each document got its own phone number, insurer or member ID. The test EHR keeps only those of the first document. For 54 of the 116 referrals of known patients the EHR therefore disagrees with the correct reading of the fax.

| Test EHR and fax | Referrals | Matched | Asked a person | Treated as new |
| ---------------- | --------- | ------- | -------------- | -------------- |
| agree            | 62        | 59      | 0              | 3              |
| disagree         | 54        | 0       | 50             | 4              |

Asking a person is right when phone and insurance differ. The headline number stays as measured.

### Rescored with corrected test records

The test chart now holds every phone and insurance of a patient (PLAN 8.13), and the matcher compares all phones of a chart instead of the first. The stored model answers were scored again, with no new model call. Only matching changed:

| Measure                      | As measured | Rescored  |
| ---------------------------- | ----------- | --------- |
| Patient-match recall         | 50.9%       | **84.5%** |
| Wrong patient matched        | 0           | 0         |
| Known patients found         | 59 of 116   | 98 of 116 |
| Documents sent for attention | 94          | 81        |

[Rescored report](gpt-6-luna-rescored/report.md). 10 of the 18 patients not found are in handwriting drawn with fonts, which the model reads worst. A chart that is out of date still goes to a person, as the first table shows.

## Caveats

- **Not a fresh test for most documents.** The 110 documents of `release-1` and the 12 real-ink forms were run before. Nothing was tuned on them, and every rule was developed on development documents. But the error list of `release-1` told us where to look, for example at look-alike characters in member IDs. Only the 16 phone captures were completely unseen.
- Documents whose pages and prompts did not change used the stored answers of the earlier runs: 243 of 275 model calls. The new calls cost 0.03 USD. Their processing times are the ones recorded back then.
- p95 of 57.7 s is close to the limit. It includes uploading page images from a home connection, with four documents processed at a time.
- All documents are synthetic. The handwriting and the paper are real, the content is not.
- The second read ([ADR 0024](../../../docs/adr/0024-independent-second-read.md)) was off, which is the default.

## Reproduce

```bash
just data-gen && just data-build   # same documents: checksums are verified
just eval-full --max-cost 0.35     # needs OPENAI_API_KEY, about 0.30 USD
just eval-baseline held_out --release
```

Model answers can vary slightly between runs. The baseline does not vary.
