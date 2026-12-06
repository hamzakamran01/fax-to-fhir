# ADR 0004: Deterministic pipeline with bounded LLM steps

- Status: accepted
- Date: 2026-12-05
- Deciders: Hamza Kamran

## Context

Healthcare buyers distrust free-running agents for writes. Inputs (faxes) are untrusted. Accuracy must be measurable per stage.

## Decision

- The pipeline is a fixed sequence of stages (prepare, classify, OCR, extract, validate, match, route), each with typed input and output, its own version and its own tests.
- LLMs are used only in classification and extraction (and later in drafting outreach). Those calls have **no tools** and must return schema-valid JSON with evidence.
- Validation, confidence, matching, routing and writing are **pure code**.
- **No model output can trigger a write.** Only a human approval moves a document to `APPROVED`, and only `APPROVED` reaches `WRITING` (enforced by the state machine and a test).
- Agents are allowed only for exceptions and staff tools (P1), with read-only tools and draft outputs.

## Alternatives considered

- **Single agent loop with tools** (read fax, search EHR, write): impressive demo, impossible to evaluate per stage, and a prompt injection in a fax could reach a write tool.
- **No LLM (templates only)**: fails on unknown layouts and handwriting.

## Consequences

- Each stage can be evaluated, cached and replayed independently.
- Prompt injection inside a fax has nothing to act on.
- More code than a single agent, but every piece is small and testable.
