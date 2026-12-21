# Eval report: rules-v2 on `held_out`

138 synthetic documents, mode `live`, git `4af38ab`, prompts `classify_page/v1`, `extract_referral/v1`.

## Headline

| Metric                                              | Value                                   | Target   | Status       |
| --------------------------------------------------- | --------------------------------------- | -------- | ------------ |
| Critical fields correct after validation            | 70.2%                                   | >= 95.0% | below target |
| All fields correct after validation                 | 69.9%                                   |          |              |
| Documents with zero critical errors                 | 39.9%                                   | >= 85.0% | below target |
| Page classification accuracy                        | 98.9%                                   | >= 97.0% | meets        |
| Packet split accuracy                               | 100.0%                                  |          |              |
| Patient match precision                             | 100.0%                                  | >= 98.0% | meets        |
| Patient match recall                                | 50.9%                                   |          |              |
| Silent critical errors (wrong and not highlighted)  | 0                                       |          |              |
| Documents the pipeline failed on                    | 0                                       |          |              |
| Documents needing zero edits                        | 21.0%                                   |          |              |
| Field errors highlighted for the reviewer           | 54.1%                                   |          |              |
| Documents showing a wrong value without a highlight | 0.0% (at most 2.1% with 95% confidence) |          |              |
| ICD-10 codes F1                                     | 64.9%                                   |          |              |
| FHIR R4 valid bundles                               | 100.0%                                  |          |              |
| Latency p50 / p95                                   | 3.97 s / 11.52 s                        |          |              |
| Cost per referral (USD)                             | 0.0                                     |          |              |

## By tier

| Group                | Documents | Critical fields | All fields | Zero critical errors |
| -------------------- | --------- | --------------- | ---------- | -------------------- |
| `clean`              | 33        | 96.5%           | 95.7%      | 81.8%                |
| `degraded`           | 49        | 76.9%           | 75.7%      | 38.8%                |
| `handwritten`        | 24        | 19.4%           | 24.8%      | 0.0%                 |
| `packets_edge_cases` | 16        | 83.3%           | 78.5%      | 43.8%                |
| `real_world_capture` | 16        | 59.4%           | 58.2%      | 12.5%                |

## By degradation

| Group          | Documents | Critical fields | All fields | Zero critical errors |
| -------------- | --------- | --------------- | ---------- | -------------------- |
| `fax_fine`     | 44        | 66.3%           | 66.4%      | 25.0%                |
| `fax_heavy`    | 10        | 31.7%           | 28.6%      | 10.0%                |
| `fax_standard` | 15        | 81.1%           | 78.2%      | 40.0%                |
| `none`         | 33        | 96.5%           | 95.7%      | 81.8%                |
| `photo`        | 10        | 65.0%           | 59.6%      | 20.0%                |
| `photo_scan`   | 6         | 50.0%           | 56.1%      | 0.0%                 |
| `scan`         | 20        | 55.0%           | 58.4%      | 40.0%                |

## By layout

| Group                    | Documents | Critical fields | All fields | Zero critical errors |
| ------------------------ | --------- | --------------- | ---------- | -------------------- |
| `boxed_form`             | 17        | 79.4%           | 74.3%      | 58.8%                |
| `checkbox_form`          | 23        | 61.6%           | 65.8%      | 26.1%                |
| `cover_form_notes`       | 17        | 81.4%           | 77.5%      | 58.8%                |
| `edge:missing_critical`  | 2         | 91.7%           | 86.4%      | 50.0%                |
| `edge:missing_insurance` | 2         | 66.7%           | 77.3%      | 0.0%                 |
| `edge:two_referrals`     | 3         | 83.3%           | 74.2%      | 0.0%                 |
| `edge:with_attachments`  | 5         | 86.7%           | 80.9%      | 40.0%                |
| `edge:wrong_type`        | 4         | n/a             | n/a        | 100.0%               |
| `ehr_printout`           | 20        | 75.0%           | 74.8%      | 45.0%                |
| `handwritten:nist_ink`   | 12        | 13.9%           | 22.0%      | 0.0%                 |
| `letter`                 | 16        | 84.4%           | 81.2%      | 62.5%                |
| `two_column`             | 17        | 70.6%           | 73.0%      | 17.6%                |

## Fields

| Field                         | Exact | Normalized | Fuzzy | Wrong | Missing | Hallucinated |
| ----------------------------- | ----- | ---------- | ----- | ----- | ------- | ------------ |
| `coverage.group_number`       | 73.0% | 73.0%      |       | 16    | 17      | 4            |
| `coverage.member_id`          | 54.7% | 56.9%      |       | 20    | 39      | 2            |
| `coverage.payer_name`         | 60.6% | 63.5%      | 67.9% | 36    | 13      | 2            |
| `patient.address.city`        | 69.3% | 70.8%      | 70.8% | 16    | 24      | 0            |
| `patient.address.line`        | 62.8% | 62.8%      | 70.1% | 35    | 16      | 0            |
| `patient.address.postal_code` | 61.3% | 61.3%      |       | 1     | 52      | 0            |
| `patient.address.state`       | 67.2% | 70.8%      |       | 10    | 30      | 0            |
| `patient.birth_date`          | 76.6% | 76.6%      |       | 4     | 28      | 0            |
| `patient.family_name`         | 77.4% | 78.8%      | 78.8% | 20    | 9       | 0            |
| `patient.given_name`          | 73.0% | 74.5%      | 75.2% | 25    | 10      | 0            |
| `patient.phone`               | 66.4% | 66.4%      |       | 4     | 42      | 0            |
| `patient.sex`                 | 67.2% | 67.2%      |       | 1     | 44      | 0            |
| `referral.priority`           | 74.5% | 74.5%      |       | 0     | 35      | 0            |
| `referral.reason_icd10`       | 52.5% | 52.5%      |       | 12    | 53      | 0            |
| `referral.reason_text`        | 62.8% | 62.8%      | 74.5% | 40    | 11      | 0            |
| `referral.service`            | 81.8% | 82.5%      | 83.2% | 14    | 10      | 0            |
| `referral.specialty`          | 70.8% | 71.5%      | 73.7% | 30    | 9       | 0            |
| `referrer.fax`                | 77.4% | 77.4%      |       | 4     | 27      | 0            |
| `referrer.name`               | 70.8% | 71.5%      | 75.9% | 34    | 5       | 0            |
| `referrer.npi`                | 71.5% | 71.5%      |       | 4     | 35      | 0            |
| `referrer.phone`              | 75.2% | 75.2%      |       | 4     | 30      | 0            |
| `referrer.practice`           | 74.5% | 75.2%      | 81.0% | 24    | 10      | 0            |

## Calibration

| Confidence  | Fields | Correct |
| ----------- | ------ | ------- |
| 0.0 to 0.5  | 806    | 11.7%   |
| 0.5 to 0.7  | 341    | 85.0%   |
| 0.7 to 0.8  | 464    | 90.5%   |
| 0.8 to 0.9  | 1286   | 96.7%   |
| 0.9 to 0.95 | 0      | n/a     |
| 0.95 to 1.0 | 0      | n/a     |

## Worst failures (unflagged first, then critical)

| Document          | Field                         | Outcome | Expected | Got | Flagged |
| ----------------- | ----------------------------- | ------- | -------- | --- | ------- |
| doc-42-clean-0004 | `referral.reason_icd10`       | missing | I48.91   |     | no      |
| doc-42-clean-0007 | `referral.priority`           | missing | routine  |     | no      |
| doc-42-clean-0007 | `referral.reason_icd10`       | missing | I10      |     | no      |
| doc-42-clean-0011 | `referral.priority`           | missing | urgent   |     | no      |
| doc-42-clean-0011 | `referral.reason_icd10`       | missing | I48.91   |     | no      |
| doc-42-clean-0018 | `patient.address.postal_code` | missing | 02028    |     | no      |
| doc-42-clean-0018 | `patient.sex`                 | missing | female   |     | no      |
| doc-42-clean-0020 | `patient.address.postal_code` | missing | 01757    |     | no      |
| doc-42-clean-0020 | `patient.sex`                 | missing | female   |     | no      |
| doc-42-clean-0022 | `patient.address.postal_code` | missing | 02148    |     | no      |
