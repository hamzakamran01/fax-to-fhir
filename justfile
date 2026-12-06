# FaxToFHIR task runner. `just` lists every recipe.
# Install just: `winget install Casey.Just` or `uv tool install rust-just`.

set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]
set dotenv-load := false

compose := "docker compose -f infra/docker-compose.yml --env-file infra/.env"
py_src := "packages/core/src packages/platform/src apps/api/src apps/worker/src apps/mcp/src evals/src"

# List recipes
default:
    @just --list --unsorted

# ---------------------------------------------------------------- setup

# Install all dependencies, create infra/.env if missing, install git hooks
setup:
    uv sync --all-packages
    pnpm install --frozen-lockfile
    uv run python infra/scripts/ensure_env.py
    uv run pre-commit install --install-hooks

# ---------------------------------------------------------------- stack

# Build and start the full stack, wait until every service is healthy
up:
    {{compose}} up -d --build --wait

# Stop the stack (data volumes are kept)
down:
    {{compose}} down

# Follow logs (optionally for one service: just logs api)
logs service="":
    {{compose}} logs -f --tail=200 {{service}}

# Show service status and health
ps:
    {{compose}} ps

# Probe every health endpoint from the host
health:
    uv run python infra/scripts/check_health.py

# ---------------------------------------------------------------- quality

# Lint Python (ruff) and web (eslint), check formatting
lint:
    uv run ruff check .
    uv run ruff format --check .
    pnpm -r lint
    pnpm format:check

# Auto-format everything
fmt:
    uv run ruff check --fix .
    uv run ruff format .
    pnpm format

# Type check Python (mypy, strict for packages/core) and web (tsc)
typecheck:
    uv run mypy {{py_src}}
    pnpm -r typecheck

# Run unit tests (Python and web)
test:
    uv run pytest -m "not integration"
    pnpm -r test

# Run only integration tests (needs Postgres: `just up`, then set FAXFHIR_TEST_DATABASE_URL)
test-integration:
    uv run pytest -m integration

# Everything CI runs, in order
check: lint typecheck test

# Run every pre-commit hook on all files (includes the secret scan)
precommit:
    uv run pre-commit run --all-files

# ---------------------------------------------------------------- evals and data

# CI gate: 40-document smoke set with recorded responses (no network, no cost)
eval-smoke:
    uv run faxfhir-eval run --split smoke --replay

# Full held-out run for a release (live providers, costs money)
eval-full:
    uv run faxfhir-eval run --split held_out --release

# Generate the synthetic dataset and ground truth (runs in Docker from Phase 1)
data-gen:
    uv run faxfhir-eval generate

# ---------------------------------------------------------------- cleanup

# Remove caches and build output (keeps .venv, node_modules and docker volumes)
clean:
    uv run python infra/scripts/clean.py

# DESTRUCTIVE: stop the stack and delete all docker volumes (app DB, S3, Medplum)
nuke:
    {{compose}} down -v
