# Progress log

One entry per working session, newest first. What changed, what was verified, what is next. The plan and its checkboxes live in [PLAN.md](PLAN.md).

Template:

```
## YYYY-MM-DD: <short title> (Phase N, tasks x.y)
Done:
Verified:
Not done / blocked:
Next:
```

---

## 2026-12-05: Project foundation (Phase 0, tasks 0.1 to 0.9)

Done:

- Public PRD edition, architecture, data model, AI design, evals, security, plan, decisions, ADRs 0001 to 0008.
- uv workspace (`packages/core`, `apps/api`, `apps/worker`, `apps/mcp`, `evals`) and pnpm workspace (`apps/web`).
- Core stubs: extraction schema (Appendix A), `DocumentState` with transition table, provider Protocols.
- Docker Compose stack with healthchecks; justfile; pre-commit with gitleaks and repo guard; CI workflow; issue and PR templates; Dependabot.

Verified:

- `just check` green locally: ruff, mypy (16 files), ESLint, Prettier, tsc, 20 pytest tests, 3 Vitest tests.
- All pre-commit hooks pass on every file (gitleaks, repo guard, commit-msg guard).
- Pushed tree scanned: no private files, business content or personal email.

Not done / blocked:

- `just up` not verified: the Docker Desktop Linux engine returned HTTP 500 and then hung on this machine. Compose file, Dockerfiles and healthchecks are written but have not run yet. Fix: restart Docker Desktop (or `wsl --shutdown`, then start Docker Desktop), then `just up` and `just health`.
- Medplum admin UI reachability (http://localhost:3000) not yet confirmed, same cause.

Next:

- Phase 1, task 1.1 (database layer and migrations).
