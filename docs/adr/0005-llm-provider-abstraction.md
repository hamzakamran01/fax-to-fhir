# ADR 0005: LLM provider abstraction

- Status: accepted
- Date: 2026-12-05
- Deciders: Hamza Kamran

## Context

The production story needs a BAA path: Claude on Amazon Bedrock (AWS BAA) or the OpenAI API (BAA with zero or modified retention). Clients will have a preference. Evals must compare providers on the same data.

## Decision

- `LLMProvider` Protocol in `packages/core/providers.py` with one operation: `extract(prompt_id, prompt_version, pages, ocr_text, output_schema) -> (model, usage)`.
- Adapters in Phase 2: OpenAI (Structured Outputs) and Bedrock (Claude, tool-free JSON output validated by Pydantic). Selected by `FAXFHIR_LLM_PROVIDER`.
- A **recording adapter** wraps any provider to save responses keyed by `(prompt_version, schema_version, page hashes)`, and a **replay adapter** serves them, so the CI eval gate runs with no network.
- No tool or function-calling surface in the interface.
- Every call returns `LLMUsage` (tokens, cost, latency) for cost per referral.

## Alternatives considered

- **Direct SDK calls in stages**: lock-in and no replay.
- **Generic LLM frameworks (LangChain and similar)**: large dependency surface for one operation; harder to audit.

## Consequences

- Switching provider is configuration. Provider comparisons are an eval run.
- Provider-specific features (prompt caching, batch APIs) are added inside adapters only.
- The agent runtime for P1 drafting (PRD suggests the OpenAI Agents SDK) is decided separately in Phase 4 (PLAN.md C6).
