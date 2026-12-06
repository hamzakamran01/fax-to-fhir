"""FaxToFHIR pipeline workers.

Planned layout (one module per stage, each an idempotent job keyed by
document id and stage version; see docs/ARCHITECTURE.md):

    stages/prepare.py   F2  split, rotate, deskew, quality score, thumbnails
    stages/classify.py  F3  page classification and packet splitting
    stages/ocr.py           OCR via OCRProvider, cached by page hash
    stages/extract.py   F4  schema extraction with evidence via LLMProvider
    stages/validate.py  F5  deterministic validators
    stages/match.py     F7  patient matching
    stages/route.py     F6  confidence, routing, SLA
    outbox.py           F9  FHIR write relay (only for APPROVED documents)

Phase 0 ships only the process shell and a health endpoint.
"""
