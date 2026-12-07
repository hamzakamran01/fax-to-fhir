# ADR 0011: Eval runner with per-document recordings and a zero-tolerance replay gate

- Status: accepted
- Date: 2026-12-07
- Deciders: Hamza Kamran

## Context

PRD F11 needs a CI gate on every pull request without secrets, cost or network (EVALS.md, correction C5), and honest release numbers on the held-out split. The generated documents are not committed (they are reproducible from the seed but need Synthea, WeasyPrint and Augraphy to rebuild), and the platform replay keys model calls by page image hashes, which differ between rendering platforms and cannot be computed without the documents.

## Decision

- **Same code as production.** The worker's decision steps (`faxfhir_worker.steps`: classify, extract, match) plus the validators and the router run in process. The eval does not reimplement the pipeline.
- **One recording per document** (`evals/recordings/<split>/<document_id>.json`, committed): ground truth, per-page OCR and needs-refax flags, recorded prepare and OCR times, and every model answer. Model answers are keyed by document SHA-256, prompt id and version, schema fingerprint, page numbers and OCR text hash, not by image bytes.
- **Modes.** `replay` (CI) needs only recordings; `record` runs Tesseract and the live model from the document files and writes recordings; `live` is `record` without writing (held-out release). Recording runs in an eval image (`just eval-image`, Linux plus Tesseract), the same platform as CI.
- **Deterministic inputs.** Fixed validation date, no ICD-10-CM code set and no NPPES lookup in evals (CI has neither), fixed receipt time for SLA.
- **Synthetic EHR** for matching (`faxfhir_evals.ehr`): patients from the run's ground truth, 20% withheld by a stable hash so `new` is sometimes correct, plus two lookalikes per patient. Search semantics mirror Medplum (checked live).
- **Gate.** Headline metrics are compared with `evals/baselines/<split>.json` at zero tolerance by default: replay is deterministic, so any drop (or any rise in silent critical errors or failed documents) is a behavior change. Improvements pass; the baseline is refreshed deliberately with `--update-baseline` and the delta goes in DECISIONS.md. With no recordings or no baseline the job prints "gate not armed" and passes, so the state is visible rather than silently green.
- **New safety metric.** "Silent critical errors" counts wrong critical fields in documents sent to review without a highlight: the failure mode that would reach a reviewer unnoticed.

## Alternatives considered

- **Commit the smoke documents and replay by image hash**: 4.6 MB of binaries in a public repo, and pdfium rendering is not guaranteed byte-identical across platforms.
- **Run the eval through the database and job queue**: closer to deployment, but slower, needs Postgres in the gate, and adds nothing the stage integration tests do not already cover.
- **Tolerance-based gate (for example 1 point)**: needed for live runs, not for deterministic replay, where it would hide real regressions.

## Consequences

- A prompt or schema version bump makes every recording miss, so the gate fails until the split is re-recorded (`just eval-record`), which is the intended workflow: bump, re-record, record the delta.
- Recordings hold synthetic OCR text and model answers; they are reviewed like code and never hold real data.
- Latency in replay reuses recorded model and OCR times, so p95 in a replay report describes the recording run's providers.
