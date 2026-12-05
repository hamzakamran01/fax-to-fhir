# ADR 0001: Monorepo layout with uv and pnpm workspaces

- Status: accepted
- Date: 2026-12-05
- Deciders: Hamza Kamran

## Context

The system has a Python backend (API, workers, MCP server, evals) sharing one domain model, and a TypeScript review app. One person builds it, with frequent small changes that cross components (a schema change touches core, worker, evals and UI).

## Decision

One repository:

```
apps/web        Next.js (pnpm workspace)
apps/api        FastAPI          \
apps/worker     pipeline          |  uv workspace, one lockfile,
apps/mcp        MCP server        |  all depend on packages/core
packages/core   shared domain    /
evals/          dataset, runner, reports (uv workspace member)
infra/          compose, docker, scripts, terraform (P2)
docs/           all documentation and ADRs
```

- Python packages use the `src/` layout and are named `faxfhir-*` (import `faxfhir_*`).
- `packages/core` has no I/O and is type checked with `mypy --strict`.
- A root `justfile` is the single entry point for every common task. `just` was chosen over GNU make because it runs natively on Windows, macOS, Linux and CI with identical behavior.

## Alternatives considered

- **Polyrepo**: version skew between core and apps; too much ceremony for one developer.
- **Single Python package**: blurs the boundary between pure domain and adapters; heavier images.
- **Makefile**: needs GNU make and a POSIX shell on Windows.

## Consequences

- One PR can change the schema and every consumer atomically.
- CI runs everything on every PR; acceptable at this size.
- Docker images install only the package they need (`uv sync --package`).
