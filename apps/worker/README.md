# apps/worker

Pipeline workers. One module per stage, each an idempotent job (see the package docstring and docs/ARCHITECTURE.md). Phase 0: process shell and `/healthz` on port 8001.

```bash
uv run faxfhir-worker
uv run pytest apps/worker
```
