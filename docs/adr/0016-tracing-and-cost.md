# ADR 0016: Tracing masked at export, and cost per referral from a stage ledger

- Status: accepted
- Date: 2026-12-07
- Deciders: Hamza Kamran

## Context

PRD F12 asks for traces per document with PHI masked, latency per stage, model and OCR cost per referral, and error rates. Phase 3 acceptance adds "no PHI in any log or trace (canary test)" and "approval to FHIR write p95 < 3 s". Model usage was stored only for extraction; classification and OCR cost were not recorded anywhere. FastAPI 0.165 already emits OpenTelemetry server spans and, by default, OpenTelemetry logs that include exception messages and stack traces. Open question C13 asked whether Langfuse (which needs ClickHouse) should be part of the stack.

## Decision

- **OpenTelemetry SDK with OTLP over HTTP** (`opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http`, 1.45.3, matching the pinned API). Tracing is off until `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Any OTLP collector works: Jaeger (compose profile `observability`), Grafana Tempo or Langfuse's OTLP endpoint. Langfuse is not bundled (closes C13).
- **Masking at the only exit.** `MaskingSpanExporter` wraps the real exporter, so masking does not depend on the code that made a span. Attribute keys are allow-listed (ids, counts, durations, versions, status codes, money); span names must be ours or `METHOD /route/{template}` matching `http.route`; exception events keep only `exception.type`; status descriptions are dropped. The same rules as the log redactor: an allow-list, never a deny-list.
- **FastAPI telemetry**: tracing on, its metrics off, and its OpenTelemetry logs off (they carry exception text).
- **Spans**: `stage` per job attempt (document, job, stage, attempt, outcome, tokens, OCR pages, cost), `fhir.write` per relay attempt, `fhir.search` and `fhir.transaction` per FHIR call (resource type and status only, never search parameters), plus FastAPI's server spans.
- **Stage ledger** (`stage_runs`, migration 0011): one row per stage attempt, succeeded or not, written in the transaction that records the job's outcome: duration, model calls, tokens, model cost, OCR pages, OCR cost, error class. A failed attempt still cost money, so cost per referral includes it. Stages and the OCR cache report usage through a context-variable meter, so handler signatures did not change. OCR cost is counted only when the engine runs (cache hits are free), priced by `FAXFHIR_OCR_PRICE_PER_PAGE` (0 for Tesseract, the Textract list price by default for Textract).
- **Reporting**: `GET /v1/metrics/pipeline?days=N` (new permission `metrics:view`, supervisor and admin) returns per-stage p50 and p95 latency and failed runs, cost per document (mean, p50, p95, total, tokens, OCR pages) and approval-to-write p50 and p95. Write latency uses two database timestamps (`fhir_writes.created_at` to `written_at`), because the API host's clock can drift from the database's by seconds.

## Alternatives considered

- **Auto-instrumentation packages** (httpx, SQLAlchemy, psycopg): more spans for free, but they record URLs with search parameters and SQL text. Every new attribute would have to be found and masked; manual spans on the few paths that matter are easier to keep clean.
- **A masking SpanProcessor** instead of an exporter wrapper: processors see spans before they end and cannot replace them; a second processor with its own exporter would bypass the mask.
- **Langfuse self-hosted**: rich LLM views, but ClickHouse, Redis and S3 for a demo. OTLP keeps the choice open.
- **Cost from provider bills**: accurate in money, but not per document and not available offline in evals.

## Consequences

- No new service runs by default; tracing costs nothing until an endpoint is configured.
- A new span attribute stays invisible until it is added to `ALLOWED_ATTRIBUTES`, which is a deliberate review point.
- `stage_runs` grows with every attempt; retention follows the other operational tables.
- The F16 ops dashboard (PLAN.md 4.4) reads the same endpoint.
