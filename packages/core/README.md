# faxfhir-core

Shared, framework-free domain code used by the API, the workers, the MCP server and the eval runner.

| Module                            | Purpose                                                              |
| --------------------------------- | -------------------------------------------------------------------- |
| `faxfhir_core.state`              | `DocumentState` enum and the allowed transition table (PRD 9.2)      |
| `faxfhir_core.schemas.extraction` | Extraction schema with per-field evidence (PRD Appendix A)           |
| `faxfhir_core.providers`          | Interfaces (Protocols) for LLM, OCR, FHIR adapter and object storage |

Rules:

- No I/O, no framework imports, no network. Pure types and pure functions only.
- Type checked with `mypy --strict`.
- Every schema change bumps `SCHEMA_VERSION` and is recorded in `docs/AI_DESIGN.md`.
