# Eval plan

How the extraction accuracy numbers are produced, so anyone can check them. [EVALS.md](EVALS.md) describes the dataset and the CI gate; this page fixes the output contract, the comparison rules, the spending rules and the protocol for the first model release run.

## 1. Output contract

The model fills one draft per referral. Deterministic code turns it into the stored result, and an approval turns that into a FHIR R4 bundle. These are the 22 scored fields.

| Field                         | Type         | FHIR path                                      | Critical | Needed to approve   |
| ----------------------------- | ------------ | ---------------------------------------------- | -------- | ------------------- |
| `patient.given_name`          | text         | `Patient.name.given`                           | yes      | new patient         |
| `patient.family_name`         | text         | `Patient.name.family`                          | yes      | new patient         |
| `patient.birth_date`          | date         | `Patient.birthDate`                            | yes      | new patient         |
| `patient.sex`                 | code         | `Patient.gender`                               |          |                     |
| `patient.phone`               | phone        | `Patient.telecom`                              |          |                     |
| `patient.address.line`        | text         | `Patient.address.line`                         |          |                     |
| `patient.address.city`        | text         | `Patient.address.city`                         |          |                     |
| `patient.address.state`       | code         | `Patient.address.state`                        |          |                     |
| `patient.address.postal_code` | code         | `Patient.address.postalCode`                   |          |                     |
| `coverage.payer_name`         | text         | `Organization.name` (payer), `Coverage.payor`  |          |                     |
| `coverage.member_id`          | identifier   | `Coverage.identifier`, `Coverage.subscriberId` | yes      |                     |
| `coverage.group_number`       | identifier   | `Coverage.class` (group)                       |          |                     |
| `referrer.name`               | text         | `Practitioner.name.text`                       |          |                     |
| `referrer.npi`                | identifier   | `Practitioner.identifier` (us-npi)             | yes      |                     |
| `referrer.practice`           | text         | `Organization.name` (provider)                 |          |                     |
| `referrer.phone`              | phone        | `PractitionerRole.telecom` (phone)             |          |                     |
| `referrer.fax`                | phone        | `PractitionerRole.telecom` (fax)               |          |                     |
| `referral.specialty`          | text         | `ServiceRequest.code.text`                     |          | one of the three    |
| `referral.service`            | text         | `ServiceRequest.code.text`                     |          | one of the three    |
| `referral.reason_text`        | free text    | `ServiceRequest.reasonCode.text`               | yes      | one of the three    |
| `referral.reason_icd10`       | set of codes | `ServiceRequest.reasonCode.coding`             |          |                     |
| `referral.priority`           | code         | `ServiceRequest.priority`, `Task.priority`     |          | defaults to routine |

A field that is not on the fax has the correct answer "empty". Ground truth is the record each document was rendered from, so labels cannot be wrong.

## 2. Comparison rules

Both sides pass the same normalizer, then must be equal.

| Kind                                                    | Normalization                                        | Why                                                    |
| ------------------------------------------------------- | ---------------------------------------------------- | ------------------------------------------------------ |
| dates                                                   | ISO 8601                                             | the stored form                                        |
| phone, fax                                              | last 10 digits                                       | `+1` and punctuation carry no information              |
| identifiers (member, group, NPI)                        | letters and digits only, uppercase                   | spaces and dashes are printing                         |
| ICD-10 codes                                            | uppercase, no dot, compared as a set                 | order on the page does not matter                      |
| payer                                                   | canonical payer id through the alias table           | "BCBS" and "Blue Cross Blue Shield" are the same payer |
| names, address, specialty, service, reason for referral | case, accents, punctuation and whitespace normalized | wording must still match                               |

Every field gets exactly one outcome: **correct**, **wrong**, **missing** (expected, empty) or **hallucinated** (nothing on the fax, something extracted).

Names, addresses and free text also get a **fuzzy** rate: token-sorted similarity of at least 0.9. It is printed beside the strict rate and never used in a headline number.

**No LLM judge.** The reason for referral in this dataset is one printed phrase, so the strict comparison is both harder and free. A judge becomes necessary when the dataset has long clinical narratives to summarize.

## 3. Protocol

1. All choices (model, reasoning effort, image detail, prompt wording) are made on `dev`, starting with a small stratified sample.
2. The chosen setup runs once on `held_out` with `--release`. That number is published whatever it is.
3. Nothing is changed in response to held-out results. A later version gets its own report next to the old one.
4. The rules baseline ([ADR 0023](adr/0023-rules-baseline.md)) is run on exactly the same documents, so the comparison is fair.

## 4. Spending and key rules

- The key lives in an untracked `.env`. It reaches the eval container as an environment variable by name, never on a command line, and is never logged. gitleaks runs before every commit and in CI, and GitHub push protection is on.
- CI never has a key. The gate replays committed recordings.
- Every live run has a hard limit (`--max-cost`, 1 USD unless raised). A model with no known price is refused, because cost 0 would defeat the limit.
- Paid answers are cached by prompt, schema, page image and OCR text, per model and settings. Re-scoring is free and an interrupted run resumes where it stopped.

## 5. Reported numbers

Per field, tier, degradation profile and layout: accuracy, wrong, missing, hallucinated. Per document: zero critical errors, zero edits needed. Safety: silent critical errors (wrong, not highlighted, sent to review) and the share of all field errors the reviewer is pointed at. Calibration by confidence band. FHIR: each bundle an unedited approval would write is parsed with the R4B resource models. Operations: latency p50 and p95, tokens, cost per referral, failures.

## 6. Known limits

- Synthetic faxes from six layouts. Real referral faxes vary more, so treat every number as an upper bound for the real world.
- Half of the handwritten tier uses fonts, which are more regular than people. The other half is real ink from NIST SD19, but hand-printed characters set into words, not cursive and not forms people filled in ([ADR 0026](adr/0026-real-handwriting-from-nist-sd19.md)).
- Referral reasons come from a fixed catalog of short phrases.
- Cost ignores cached-input discounts, so it is an upper bound.
