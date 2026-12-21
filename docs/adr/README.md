# Architecture Decision Records

Short records of significant decisions. Create one with the template [0000-template.md](0000-template.md); number sequentially; never edit an accepted ADR's decision, supersede it with a new one. Every ADR is also listed in [../DECISIONS.md](../DECISIONS.md).

| ADR                                                          | Title                                                             | Status   |
| ------------------------------------------------------------ | ----------------------------------------------------------------- | -------- |
| [0001](0001-monorepo-layout.md)                              | Monorepo layout with uv and pnpm workspaces                       | accepted |
| [0002](0002-postgres-queue-and-transactional-outbox.md)      | Postgres-backed job queue and transactional outbox                | accepted |
| [0003](0003-medplum-ehr-target-hapi-second-adapter.md)       | Medplum as EHR target, HAPI FHIR as second adapter                | accepted |
| [0004](0004-deterministic-pipeline-bounded-llm.md)           | Deterministic pipeline with bounded LLM steps                     | accepted |
| [0005](0005-llm-provider-abstraction.md)                     | LLM provider abstraction                                          | accepted |
| [0006](0006-ocr-textract-with-local-fallback.md)             | OCR: Textract main path, local fallback                           | accepted |
| [0007](0007-idempotency.md)                                  | Idempotency strategy                                              | accepted |
| [0008](0008-seaweedfs-object-storage.md)                     | SeaweedFS for local object storage                                | accepted |
| [0009](0009-local-ocr-tesseract.md)                          | Tesseract 5 as the local OCR engine                               | accepted |
| [0010](0010-patient-matching-stage.md)                       | Patient matching as a read-only stage                             | accepted |
| [0011](0011-eval-recordings-and-gate.md)                     | Eval recordings and a zero-tolerance replay gate                  | accepted |
| [0012](0012-staff-auth-medplum-identity.md)                  | Staff identity from Medplum, roles in the app database            | accepted |
| [0013](0013-web-sign-in-bff.md)                              | Web sign-in as a backend for frontend                             | accepted |
| [0014](0014-write-back-outbox-relay.md)                      | Approval write-back through an outbox relay                       | accepted |
| [0015](0015-exactly-once-write-original-in-own-store.md)     | Exactly-once write: original fax in our own store                 | accepted |
| [0016](0016-tracing-and-cost.md)                             | Tracing masked at export, cost from a stage ledger                | accepted |
| [0017](0017-public-demo-deploy.md)                           | Public demo on one VM behind Caddy                                | accepted |
| [0018](0018-missing-information-outreach.md)                 | Missing-information outreach from rules and a template            | accepted |
| [0019](0019-mcp-server.md)                                   | MCP server as a credential-less proxy                             | accepted |
| [0020](0020-hapi-fhir-second-write-target.md)                | HAPI FHIR as a second write target                                | accepted |
| [0021](0021-prior-auth-packet.md)                            | Prior auth packets from a rule-based parser, linked by staff      | accepted |
| [0022](0022-patient-confirmation-at-most-once.md)            | Patient confirmation by SMS, staff-approved and sent at most once | accepted |
| [0023](0023-rules-baseline.md)                               | A rule-based baseline behind the model interface                  | accepted |
| [0024](0024-independent-second-read.md)                      | An independent second read of identifiers                         | accepted |
| [0025](0025-dataset-rebuilt-with-pinned-synthea.md)          | The eval dataset is rebuilt with a pinned Synthea release         | accepted |
| [0026](0026-real-handwriting-from-nist-sd19.md)              | Real handwriting comes from NIST Special Database 19              | accepted |
| [0027](0027-an-ocr-guess-confirms-nothing.md)                | An OCR guess confirms nothing                                     | accepted |
| [0028](0028-repair-look-alike-characters-by-payer-format.md) | Repair look-alike characters by payer format                      | accepted |
| [0029](0029-a-misread-member-id-is-not-another-person.md)    | A misread member ID is not another person                         | accepted |
| [0030](0030-phone-captures-on-photographed-paper.md)         | Phone captures on photographed paper                              | accepted |
| [0031](0031-retention-deletes-working-copies.md)             | Retention deletes working copies and keeps the proof              | accepted |
