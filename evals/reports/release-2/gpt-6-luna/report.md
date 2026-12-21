# Eval report: gpt-6-luna_effort-none_detail-high on `held_out`

138 synthetic documents, mode `live`, git `d12f0b9`, prompts `classify_page/v1`, `extract_referral/v1`.

## Headline

| Metric                                              | Value                                    | Target   | Status       |
| --------------------------------------------------- | ---------------------------------------- | -------- | ------------ |
| Critical fields correct after validation            | 92.8%                                    | >= 95.0% | below target |
| All fields correct after validation                 | 95.7%                                    |          |              |
| Documents with zero critical errors                 | 78.3%                                    | >= 85.0% | below target |
| Page classification accuracy                        | 100.0%                                   | >= 97.0% | meets        |
| Packet split accuracy                               | 100.0%                                   |          |              |
| Patient match precision                             | 100.0%                                   | >= 98.0% | meets        |
| Patient match recall                                | 50.9%                                    |          |              |
| Silent critical errors (wrong and not highlighted)  | 7                                        |          |              |
| Documents the pipeline failed on                    | 0                                        |          |              |
| Documents needing zero edits                        | 71.7%                                    |          |              |
| Field errors highlighted for the reviewer           | 84.0%                                    |          |              |
| Documents showing a wrong value without a highlight | 6.5% (at most 11.1% with 95% confidence) |          |              |
| ICD-10 codes F1                                     | 95.8%                                    |          |              |
| FHIR R4 valid bundles                               | 100.0%                                   |          |              |
| Latency p50 / p95                                   | 19.84 s / 57.69 s                        |          |              |
| Cost per referral (USD)                             | 0.001982                                 |          |              |

## By tier

| Group                | Documents | Critical fields | All fields | Zero critical errors |
| -------------------- | --------- | --------------- | ---------- | -------------------- |
| `clean`              | 33        | 99.5%           | 99.9%      | 97.0%                |
| `degraded`           | 49        | 91.2%           | 94.4%      | 77.5%                |
| `handwritten`        | 24        | 79.2%           | 88.1%      | 33.3%                |
| `packets_edge_cases` | 16        | 100.0%          | 98.8%      | 100.0%               |
| `real_world_capture` | 16        | 97.9%           | 99.2%      | 87.5%                |

## By degradation

| Group          | Documents | Critical fields | All fields | Zero critical errors |
| -------------- | --------- | --------------- | ---------- | -------------------- |
| `fax_fine`     | 44        | 89.1%           | 94.2%      | 68.2%                |
| `fax_heavy`    | 10        | 65.0%           | 75.4%      | 30.0%                |
| `fax_standard` | 15        | 96.7%           | 98.5%      | 86.7%                |
| `none`         | 33        | 99.5%           | 99.9%      | 97.0%                |
| `photo`        | 10        | 98.3%           | 99.6%      | 90.0%                |
| `photo_scan`   | 6         | 97.2%           | 98.5%      | 83.3%                |
| `scan`         | 20        | 96.7%           | 97.0%      | 80.0%                |

## By layout

| Group                    | Documents | Critical fields | All fields | Zero critical errors |
| ------------------------ | --------- | --------------- | ---------- | -------------------- |
| `boxed_form`             | 17        | 90.2%           | 95.7%      | 82.3%                |
| `checkbox_form`          | 23        | 89.9%           | 94.5%      | 69.6%                |
| `cover_form_notes`       | 17        | 95.1%           | 96.5%      | 82.3%                |
| `edge:missing_critical`  | 2         | 100.0%          | 95.5%      | 100.0%               |
| `edge:missing_insurance` | 2         | 100.0%          | 100.0%     | 100.0%               |
| `edge:two_referrals`     | 3         | 100.0%          | 99.2%      | 100.0%               |
| `edge:with_attachments`  | 5         | 100.0%          | 99.1%      | 100.0%               |
| `edge:wrong_type`        | 4         | n/a             | n/a        | 100.0%               |
| `ehr_printout`           | 20        | 90.8%           | 93.6%      | 75.0%                |
| `handwritten:nist_ink`   | 12        | 86.1%           | 92.0%      | 50.0%                |
| `letter`                 | 16        | 94.8%           | 96.0%      | 87.5%                |
| `two_column`             | 17        | 96.1%           | 98.1%      | 76.5%                |

## Fields

| Field                         | Exact | Normalized | Fuzzy  | Wrong | Missing | Hallucinated |
| ----------------------------- | ----- | ---------- | ------ | ----- | ------- | ------------ |
| `coverage.group_number`       | 92.7% | 94.9%      |        | 6     | 1       | 0            |
| `coverage.member_id`          | 84.7% | 84.7%      |        | 21    | 0       | 0            |
| `coverage.payer_name`         | 93.4% | 97.1%      | 97.8%  | 3     | 1       | 0            |
| `patient.address.city`        | 95.6% | 96.4%      | 97.1%  | 3     | 2       | 0            |
| `patient.address.line`        | 83.9% | 86.1%      | 94.2%  | 19    | 0       | 0            |
| `patient.address.postal_code` | 97.1% | 97.1%      |        | 2     | 2       | 0            |
| `patient.address.state`       | 97.8% | 98.5%      |        | 0     | 2       | 0            |
| `patient.birth_date`          | 94.2% | 94.2%      |        | 5     | 3       | 0            |
| `patient.family_name`         | 94.2% | 95.6%      | 95.6%  | 6     | 0       | 0            |
| `patient.given_name`          | 94.2% | 94.2%      | 94.2%  | 8     | 0       | 0            |
| `patient.phone`               | 95.6% | 96.4%      |        | 5     | 0       | 0            |
| `patient.sex`                 | 99.3% | 99.3%      |        | 0     | 1       | 0            |
| `referral.priority`           | 99.3% | 99.3%      |        | 0     | 1       | 0            |
| `referral.reason_icd10`       | 94.2% | 94.9%      |        | 7     | 0       | 0            |
| `referral.reason_text`        | 94.9% | 97.1%      | 97.1%  | 4     | 0       | 0            |
| `referral.service`            | 84.7% | 99.3%      | 99.3%  | 1     | 0       | 0            |
| `referral.specialty`          | 99.3% | 99.3%      | 99.3%  | 1     | 0       | 0            |
| `referrer.fax`                | 97.1% | 97.8%      |        | 3     | 0       | 0            |
| `referrer.name`               | 93.4% | 95.6%      | 97.1%  | 5     | 1       | 0            |
| `referrer.npi`                | 90.5% | 91.2%      |        | 10    | 2       | 0            |
| `referrer.phone`              | 96.4% | 97.1%      |        | 4     | 0       | 0            |
| `referrer.practice`           | 94.9% | 98.5%      | 100.0% | 2     | 0       | 0            |

## Calibration

| Confidence  | Fields | Correct |
| ----------- | ------ | ------- |
| 0.0 to 0.5  | 424    | 76.9%   |
| 0.5 to 0.7  | 65     | 83.1%   |
| 0.7 to 0.8  | 78     | 91.0%   |
| 0.8 to 0.9  | 98     | 94.9%   |
| 0.9 to 0.95 | 87     | 97.7%   |
| 0.95 to 1.0 | 2198   | 99.6%   |

## Worst failures (unflagged first, then critical)

| Document                       | Field                   | Outcome | Expected                            | Got                                 | Flagged |
| ------------------------------ | ----------------------- | ------- | ----------------------------------- | ----------------------------------- | ------- |
| doc-42-degraded-0041           | `patient.given_name`    | wrong   | María Cristina                      | Maria Cristina                      | no      |
| doc-42-degraded-0104           | `patient.family_name`   | wrong   | Cervántez                           | Cervantez                           | no      |
| doc-42-degraded-0104           | `patient.given_name`    | wrong   | Martín                              | Martin                              | no      |
| doc-42-handwritten-0040        | `patient.given_name`    | wrong   | Nedra                               | Nedta                               | no      |
| doc-42-handwritten-0045        | `patient.family_name`   | wrong   | Jones                               | Jonas                               | no      |
| doc-42-real_world_capture-0021 | `referral.reason_text`  | wrong   | New daily headache, please evaluate | New daily headache                  | no      |
| doc-42-real_world_capture-0037 | `referral.reason_text`  | wrong   | New daily headache, please evaluate | few daily headache, please evaluate | no      |
| doc-42-degraded-0029           | `referral.priority`     | missing | routine                             |                                     | no      |
| doc-42-degraded-0036           | `coverage.group_number` | wrong   | 38153-310                           | 38153                               | no      |
| doc-42-degraded-0036           | `coverage.payer_name`   | missing | Medicare                            |                                     | no      |
