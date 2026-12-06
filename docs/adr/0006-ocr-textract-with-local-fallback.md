# ADR 0006: OCR with AWS Textract as main path, local fallback for development

- Status: accepted
- Date: 2026-12-05
- Deciders: Hamza Kamran

## Context

Extraction needs text with coordinates (for evidence and agreement checks), forms, tables and handwriting. Development and CI must not depend on paid cloud calls.

## Decision

- `OCRProvider` Protocol returns words with confidence and normalized bounding boxes per page.
- **Main path: AWS Textract** (AnalyzeDocument with forms and tables; handwriting supported; HIPAA-eligible under the AWS BAA).
- **Development fallback: a local engine**, chosen in Phase 2 task 2.1 by a follow-up ADR. Candidates: Tesseract (small, weak on handwriting), docTR or PaddleOCR (better quality, PyTorch or Paddle weight).
- OCR output is cached by page SHA-256 in object storage, so repeated eval runs cost nothing.
- Selected by `FAXFHIR_OCR_PROVIDER`.

## Alternatives considered

- **Vision LLM only (no OCR)**: no reliable coordinates for evidence and no independent agreement signal.
- **Azure Document Intelligence or Google Document AI**: comparable; AWS aligns with Bedrock for a single BAA.

## Consequences

- Evals report results per OCR engine; the README states which engine produced the published numbers.
- AWS credentials are required only for release eval runs and the demo, never for CI.
