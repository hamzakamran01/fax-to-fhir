# Eval report: gpt-6-luna_effort-none_detail-high on `held_out`

110 synthetic documents, mode `live`, git `031add6`, prompts `classify_page/v1`, `extract_referral/v1`.

## Headline

| Metric                                              | Value                                    | Target   | Status       |
| --------------------------------------------------- | ---------------------------------------- | -------- | ------------ |
| Critical fields correct after validation            | 92.0%                                    | >= 95.0% | below target |
| All fields correct after validation                 | 95.3%                                    |          |              |
| Documents with zero critical errors                 | 76.4%                                    | >= 85.0% | below target |
| Page classification accuracy                        | 100.0%                                   | >= 97.0% | meets        |
| Packet split accuracy                               | 100.0%                                   |          |              |
| Patient match precision                             | 100.0%                                   | >= 98.0% | meets        |
| Patient match recall                                | 59.3%                                    |          |              |
| Silent critical errors (wrong and not highlighted)  | 5                                        |          |              |
| Documents the pipeline failed on                    | 0                                        |          |              |
| Documents needing zero edits                        | 71.8%                                    |          |              |
| Field errors highlighted for the reviewer           | 82.1%                                    |          |              |
| Documents showing a wrong value without a highlight | 7.3% (at most 12.7% with 95% confidence) |          |              |
| ICD-10 codes F1                                     | 95.5%                                    |          |              |
| FHIR R4 valid bundles                               | 100.0%                                   |          |              |
| Latency p50 / p95                                   | 19.50 s / 41.32 s                        |          |              |
| Cost per referral (USD)                             | 0.00202                                  |          |              |

## By tier

| Group                | Documents | Critical fields | All fields | Zero critical errors |
| -------------------- | --------- | --------------- | ---------- | -------------------- |
| `clean`              | 33        | 99.0%           | 99.7%      | 93.9%                |
| `degraded`           | 49        | 90.1%           | 94.2%      | 73.5%                |
| `handwritten`        | 12        | 72.2%           | 84.1%      | 16.7%                |
| `packets_edge_cases` | 16        | 98.9%           | 98.5%      | 93.8%                |

## By degradation

| Group          | Documents | Critical fields | All fields | Zero critical errors |
| -------------- | --------- | --------------- | ---------- | -------------------- |
| `fax_fine`     | 38        | 90.5%           | 94.8%      | 71.0%                |
| `fax_heavy`    | 10        | 63.3%           | 75.0%      | 30.0%                |
| `fax_standard` | 15        | 95.6%           | 98.2%      | 80.0%                |
| `none`         | 33        | 99.0%           | 99.7%      | 93.9%                |
| `scan`         | 14        | 96.4%           | 97.7%      | 78.6%                |

## By layout

| Group                    | Documents | Critical fields | All fields | Zero critical errors |
| ------------------------ | --------- | --------------- | ---------- | -------------------- |
| `boxed_form`             | 15        | 88.9%           | 95.2%      | 80.0%                |
| `checkbox_form`          | 22        | 88.6%           | 94.0%      | 68.2%                |
| `cover_form_notes`       | 16        | 94.8%           | 96.3%      | 81.2%                |
| `edge:missing_critical`  | 2         | 100.0%          | 95.5%      | 100.0%               |
| `edge:missing_insurance` | 2         | 100.0%          | 100.0%     | 100.0%               |
| `edge:two_referrals`     | 3         | 97.2%           | 98.5%      | 66.7%                |
| `edge:with_attachments`  | 5         | 100.0%          | 99.1%      | 100.0%               |
| `edge:wrong_type`        | 4         | n/a             | n/a        | 100.0%               |
| `ehr_printout`           | 16        | 87.5%           | 91.8%      | 62.5%                |
| `letter`                 | 12        | 91.7%           | 94.7%      | 75.0%                |
| `two_column`             | 13        | 96.2%           | 97.9%      | 76.9%                |

## Fields

| Field                         | Exact | Normalized | Fuzzy  | Wrong | Missing | Hallucinated |
| ----------------------------- | ----- | ---------- | ------ | ----- | ------- | ------------ |
| `coverage.group_number`       | 93.6% | 93.6%      |        | 6     | 1       | 0            |
| `coverage.member_id`          | 79.8% | 79.8%      |        | 22    | 0       | 0            |
| `coverage.payer_name`         | 93.6% | 96.3%      | 97.2%  | 3     | 1       | 0            |
| `patient.address.city`        | 95.4% | 95.4%      | 96.3%  | 3     | 2       | 0            |
| `patient.address.line`        | 86.2% | 87.2%      | 93.6%  | 14    | 0       | 0            |
| `patient.address.postal_code` | 98.2% | 98.2%      |        | 0     | 2       | 0            |
| `patient.address.state`       | 98.2% | 98.2%      |        | 0     | 2       | 0            |
| `patient.birth_date`          | 92.7% | 92.7%      |        | 5     | 3       | 0            |
| `patient.family_name`         | 95.4% | 95.4%      | 95.4%  | 5     | 0       | 0            |
| `patient.given_name`          | 94.5% | 94.5%      | 94.5%  | 6     | 0       | 0            |
| `patient.phone`               | 96.3% | 97.2%      |        | 3     | 0       | 0            |
| `patient.sex`                 | 99.1% | 99.1%      |        | 0     | 1       | 0            |
| `referral.priority`           | 99.1% | 99.1%      |        | 0     | 1       | 0            |
| `referral.reason_icd10`       | 93.6% | 94.5%      |        | 6     | 0       | 0            |
| `referral.reason_text`        | 97.2% | 98.2%      | 98.2%  | 2     | 0       | 0            |
| `referral.service`            | 87.2% | 99.1%      | 99.1%  | 1     | 0       | 0            |
| `referral.specialty`          | 99.1% | 99.1%      | 99.1%  | 1     | 0       | 0            |
| `referrer.fax`                | 96.3% | 97.2%      |        | 3     | 0       | 0            |
| `referrer.name`               | 94.5% | 94.5%      | 96.3%  | 5     | 1       | 0            |
| `referrer.npi`                | 91.7% | 91.7%      |        | 7     | 2       | 0            |
| `referrer.phone`              | 96.3% | 97.2%      |        | 3     | 0       | 0            |
| `referrer.practice`           | 99.1% | 99.1%      | 100.0% | 1     | 0       | 0            |

## Calibration

| Confidence  | Fields | Correct |
| ----------- | ------ | ------- |
| 0.0 to 0.5  | 262    | 67.9%   |
| 0.5 to 0.7  | 37     | 67.6%   |
| 0.7 to 0.8  | 47     | 91.5%   |
| 0.8 to 0.9  | 79     | 96.2%   |
| 0.9 to 0.95 | 45     | 97.8%   |
| 0.95 to 1.0 | 1870   | 99.6%   |

## Worst failures (unflagged first, then critical)

| Document             | Field                         | Outcome | Expected       | Got            | Flagged |
| -------------------- | ----------------------------- | ------- | -------------- | -------------- | ------- |
| doc-42-degraded-0041 | `patient.given_name`          | wrong   | María Cristina | Maria Cristina | no      |
| doc-42-degraded-0099 | `patient.given_name`          | wrong   | Rubie          | Rubig          | no      |
| doc-42-degraded-0103 | `coverage.member_id`          | wrong   | H25753260      | H25753269      | no      |
| doc-42-degraded-0104 | `patient.family_name`         | wrong   | Cervántez      | Cervantez      | no      |
| doc-42-degraded-0104 | `patient.given_name`          | wrong   | Martín         | Martin         | no      |
| doc-42-degraded-0029 | `referral.priority`           | missing | routine        |                | no      |
| doc-42-degraded-0036 | `coverage.group_number`       | wrong   | 38153-310      | 38153          | no      |
| doc-42-degraded-0036 | `coverage.payer_name`         | missing | Medicare       |                | no      |
| doc-42-degraded-0036 | `patient.address.city`        | missing | Andover        |                | no      |
| doc-42-degraded-0036 | `patient.address.postal_code` | missing | 01810          |                | no      |
