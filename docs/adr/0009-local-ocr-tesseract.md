# ADR 0009: Tesseract 5 as the local OCR engine

- Status: accepted
- Date: 2026-12-06
- Deciders: Hamza Kamran

## Context

ADR 0006 made Textract the main OCR path and left the local development engine open (candidates: Tesseract, docTR, PaddleOCR). The local engine runs in the worker image, in CI-adjacent checks and in every eval run that should cost nothing. It must give words with confidence and boxes, run on CPU, and keep the worker image small.

## Decision

- Tesseract 5 from Debian (`tesseract-ocr`, `tesseract-ocr-eng`), installed in the worker image through the `SYSTEM_PACKAGES` build argument.
- The adapter calls the binary directly (`tesseract stdin stdout --psm 3 tsv`) and parses the TSV. No Python wrapper dependency; the image goes in on stdin and nothing is written to disk.
- Confidence is Tesseract's word confidence divided by 100; boxes are normalized by the page size from the level-1 row.
- Results are cached in object storage by page SHA-256, engine and engine version (`ocr/<engine>/<version>/...`), for Tesseract and Textract alike.
- Textract uses `DetectDocumentText` per page for now (words only). `AnalyzeDocument` forms and tables can replace it without touching callers.

## Alternatives considered

- **docTR or PaddleOCR**: better on degraded and handwritten text, but they add PyTorch or Paddle (hundreds of MB) to the worker and need model downloads. Revisit if the eval shows Tesseract is the bottleneck on the degraded tier.
- **pytesseract**: a thin wrapper around the same subprocess call; not worth a dependency.

## Consequences

- Handwriting quality locally is weak; evals report results per OCR engine and the README names the engine behind published numbers.
- The real-binary test runs where the binary exists (worker image); CI covers parsing, caching and Textract mapping with recorded responses.
- A Tesseract upgrade changes the version token and so invalidates its cache automatically.
