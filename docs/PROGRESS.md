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

- `just lint`, `just typecheck`, `just test` green locally (see the commit for counts).
- Stack status recorded in the foundation commit message and README.

Next:

- Phase 1, task 1.1 (database layer and migrations).
