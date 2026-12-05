# Contributing

Thanks for your interest. FaxToFHIR is maintained by one person; issues and focused pull requests are welcome.

## Ground rules

- **Synthetic data only.** Never attach, paste or commit real patient data, real faxes or screenshots containing them. Issues or PRs containing PHI will be deleted.
- **No secrets.** Pre-commit runs gitleaks; CI runs it again.
- **Writing style:** no em dashes in docs, comments, commit messages or UI text (the repo guard hook enforces this).

## Setup

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), Node 22.12+ (24 LTS recommended), pnpm 11, Docker, and [just](https://just.systems).

```bash
just setup     # install deps, create infra/.env, install git hooks
just up        # start the stack and wait for health
just check     # lint + typecheck + tests (what CI runs)
```

## Branching

Trunk-based:

- `main` is protected and always releasable. No direct pushes (a pre-commit hook blocks commits on `main`).
- Work on short-lived branches named `<type>/<short-description>`, for example `feat/ingest-dedupe`, `fix/npi-check-digit`, `docs/eval-report`, `chore/deps`.
- Open a pull request early; push often. Merge with **squash merge** once CI is green.
- Releases are tags `vMAJOR.MINOR.PATCH`; each phase ends with a minor release.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/), enforced by the commit-msg hook:

```
<type>(<optional scope>): <imperative summary, max ~100 chars>

<optional body: what and why>
```

Types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`. Scopes: `api`, `worker`, `web`, `mcp`, `core`, `evals`, `infra`, `docs`, `deps`.

## Pull request checklist

- [ ] One logical change; linked to a PLAN.md task or an issue
- [ ] `just check` passes locally
- [ ] Tests added or updated for every behavior change
- [ ] No PHI, no secrets, no real provider data in code, fixtures or screenshots
- [ ] No field values or OCR text in logs
- [ ] Prompt or schema change: version bumped and eval delta on the dev split included
- [ ] FHIR write change: idempotency and Provenance covered by tests
- [ ] Docs updated (PLAN.md checkbox, DECISIONS.md, ADR if significant)

## Definition of done

A task is done when:

1. Code, tests and docs are merged to `main` through a green PR.
2. Lint, type check, unit tests and the eval smoke gate pass in CI.
3. Acceptance criteria in [docs/PLAN.md](docs/PLAN.md) are met and the checkbox is ticked.
4. Any significant decision has an ADR and a line in [docs/DECISIONS.md](docs/DECISIONS.md).
5. [docs/PROGRESS.md](docs/PROGRESS.md) has an entry for the session.
