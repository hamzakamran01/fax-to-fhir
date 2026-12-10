# Eval report: rules-v2 on `held_out`

110 synthetic documents, mode `live`, git `3660dbf`, prompts `classify_page/v1`, `extract_referral/v1`.

## Headline

| Metric                                              | Value                                   | Target   | Status       |
| --------------------------------------------------- | --------------------------------------- | -------- | ------------ |
| Critical fields correct after validation            | 77.5%                                   | >= 95.0% | below target |
| All fields correct after validation                 | 76.7%                                   |          |              |
| Documents with zero critical errors                 | 45.5%                                   | >= 85.0% | below target |
| Page classification accuracy                        | 98.7%                                   | >= 97.0% | meets        |
| Packet split accuracy                               | 100.0%                                  |          |              |
| Patient match precision                             | 100.0%                                  | >= 98.0% | meets        |
| Patient match recall                                | 58.2%                                   |          |              |
| Silent critical errors (wrong and not highlighted)  | 0                                       |          |              |
| Documents the pipeline failed on                    | 0                                       |          |              |
| Documents needing zero edits                        | 25.4%                                   |          |              |
| Field errors highlighted for the reviewer           | 53.8%                                   |          |              |
| Documents showing a wrong value without a highlight | 0.0% (at most 2.7% with 95% confidence) |          |              |
| ICD-10 codes F1                                     | 72.1%                                   |          |              |
| FHIR R4 valid bundles                               | 100.0%                                  |          |              |
| Latency p50 / p95                                   | 3.85 s / 9.96 s                         |          |              |
| Cost per referral (USD)                             | 0.0                                     |          |              |

## By tier

| Group                | Documents | Critical fields | All fields | Zero critical errors |
| -------------------- | --------- | --------------- | ---------- | -------------------- |
| `clean`              | 33        | 95.5%           | 95.5%      | 75.8%                |
| `degraded`           | 49        | 76.5%           | 75.6%      | 36.7%                |
| `handwritten`        | 12        | 25.0%           | 27.7%      | 0.0%                 |
| `packets_edge_cases` | 16        | 83.3%           | 78.5%      | 43.8%                |

## By degradation

| Group          | Documents | Critical fields | All fields | Zero critical errors |
| -------------- | --------- | --------------- | ---------- | -------------------- |
| `fax_fine`     | 38        | 73.9%           | 72.9%      | 26.3%                |
| `fax_heavy`    | 10        | 31.7%           | 28.6%      | 10.0%                |
| `fax_standard` | 15        | 81.1%           | 78.2%      | 40.0%                |
| `none`         | 33        | 95.5%           | 95.5%      | 75.8%                |
| `scan`         | 14        | 73.8%           | 75.6%      | 57.1%                |

## By layout

| Group                    | Documents | Critical fields | All fields | Zero critical errors |
| ------------------------ | --------- | --------------- | ---------- | -------------------- |
| `boxed_form`             | 15        | 80.0%           | 75.4%      | 53.3%                |
| `checkbox_form`          | 22        | 61.4%           | 65.1%      | 27.3%                |
| `cover_form_notes`       | 16        | 82.3%           | 78.1%      | 62.5%                |
| `edge:missing_critical`  | 2         | 91.7%           | 86.4%      | 50.0%                |
| `edge:missing_insurance` | 2         | 66.7%           | 77.3%      | 0.0%                 |
| `edge:two_referrals`     | 3         | 83.3%           | 74.2%      | 0.0%                 |
| `edge:with_attachments`  | 5         | 86.7%           | 80.9%      | 40.0%                |
| `edge:wrong_type`        | 4         | n/a             | n/a        | 100.0%               |
| `ehr_printout`           | 16        | 79.2%           | 80.4%      | 43.8%                |
| `letter`                 | 12        | 88.9%           | 87.9%      | 75.0%                |
| `two_column`             | 13        | 76.9%           | 79.4%      | 23.1%                |

## Fields

| Field                         | Exact | Normalized | Fuzzy | Wrong | Missing | Hallucinated |
| ----------------------------- | ----- | ---------- | ----- | ----- | ------- | ------------ |
| `coverage.group_number`       | 80.7% | 80.7%      |       | 8     | 10      | 3            |
| `coverage.member_id`          | 58.7% | 61.5%      |       | 16    | 26      | 2            |
| `coverage.payer_name`         | 68.8% | 70.6%      | 75.2% | 24    | 7       | 2            |
| `patient.address.city`        | 78.0% | 78.9%      | 78.9% | 10    | 13      | 0            |
| `patient.address.line`        | 75.2% | 75.2%      | 79.8% | 18    | 9       | 0            |
| `patient.address.postal_code` | 71.6% | 71.6%      |       | 1     | 30      | 0            |
| `patient.address.state`       | 77.1% | 77.1%      |       | 9     | 16      | 0            |
| `patient.birth_date`          | 84.4% | 84.4%      |       | 3     | 14      | 0            |
| `patient.family_name`         | 87.2% | 87.2%      | 87.2% | 12    | 2       | 0            |
| `patient.given_name`          | 84.4% | 85.3%      | 86.2% | 14    | 2       | 0            |
| `patient.phone`               | 75.2% | 75.2%      |       | 4     | 23      | 0            |
| `patient.sex`                 | 72.5% | 72.5%      |       | 1     | 29      | 0            |
| `referral.priority`           | 75.2% | 75.2%      |       | 0     | 27      | 0            |
| `referral.reason_icd10`       | 58.7% | 58.7%      |       | 7     | 38      | 0            |
| `referral.reason_text`        | 69.7% | 69.7%      | 82.6% | 26    | 7       | 0            |
| `referral.service`            | 88.1% | 88.1%      | 89.0% | 7     | 6       | 0            |
| `referral.specialty`          | 74.3% | 74.3%      | 76.1% | 21    | 7       | 0            |
| `referrer.fax`                | 84.4% | 84.4%      |       | 1     | 16      | 0            |
| `referrer.name`               | 77.1% | 77.1%      | 79.8% | 20    | 5       | 0            |
| `referrer.npi`                | 77.1% | 77.1%      |       | 3     | 22      | 0            |
| `referrer.phone`              | 81.7% | 81.7%      |       | 4     | 16      | 0            |
| `referrer.practice`           | 81.7% | 81.7%      | 86.2% | 14    | 6       | 0            |

## Calibration

| Confidence  | Fields | Correct |
| ----------- | ------ | ------- |
| 0.0 to 0.5  | 487    | 12.5%   |
| 0.5 to 0.7  | 269    | 87.0%   |
| 0.7 to 0.8  | 416    | 92.3%   |
| 0.8 to 0.9  | 1130   | 98.0%   |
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
