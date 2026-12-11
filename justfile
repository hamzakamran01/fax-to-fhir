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

# Create the local Medplum project, worker and staff sign-in clients (idempotent), restart users
medplum-bootstrap:
    uv run faxfhir-medplum-bootstrap
    {{compose}} up -d --wait worker api web

# Demo staff (coordinator and supervisor) with roles; password from FAXFHIR_DEMO_PASSWORD in your shell
demo-staff:
    {{compose}} exec -e FAXFHIR_DEMO_PASSWORD -e MEDPLUM_ADMIN_PASSWORD api faxfhir-demo staff

# Replace Medplum's default super admin password (MEDPLUM_ADMIN_NEW_PASSWORD in your shell)
demo-secure-admin:
    {{compose}} exec -e MEDPLUM_ADMIN_PASSWORD -e MEDPLUM_ADMIN_NEW_PASSWORD api faxfhir-demo secure-admin

# Staff roles: `just staff grant <practitioner-id> coordinator|supervisor|admin`, `revoke <id>`, `list`
staff *args:
    {{compose}} exec api faxfhir-staff {{args}}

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

# Crash tests (PLAN.md 3.7): 50 hard worker kills mid-write, zero duplicates (needs FAXFHIR_TEST_DATABASE_URL)
crash-test:
    uv run pytest -m integration apps/worker/tests/test_crash_writes.py -s -q

# The same 50 kills against the local Medplum (client credentials from infra/.env.medplum)
crash-test-live:
    uv run --env-file infra/.env.medplum pytest -m integration "apps/worker/tests/test_crash_writes.py::test_fifty_worker_kills_mid_write_leave_zero_duplicates[medplum]" -s -q

# Everything CI runs, in order
check: lint typecheck test

# Run every pre-commit hook on all files (includes the secret scan)
precommit:
    uv run pre-commit run --all-files

# ---------------------------------------------------------------- evals and data

# CI gate: 40-document smoke set with recorded responses (no network, no cost)
eval-smoke:
    uv run faxfhir-eval run --split smoke --replay

# Eval image: the evals package plus Tesseract, so recordings are made on Linux like CI
eval-image:
    docker build -f infra/docker/python-app.Dockerfile --build-arg PACKAGE=faxfhir-evals --build-arg "SYSTEM_PACKAGES=tesseract-ocr tesseract-ocr-eng" -t faxfhir/eval:dev .

# Record a split with live OCR and model (costs money; OPENAI_API_KEY and FAXFHIR_OPENAI_MODEL in infra/.env)
eval-record split="smoke" *args: eval-image
    docker run --rm --env-file infra/.env -e FAXFHIR_LLM_PROVIDER=openai -e FAXFHIR_OCR_PROVIDER=local -v "{{justfile_directory()}}/data:/app/data" -v "{{justfile_directory()}}/evals:/app/evals" faxfhir/eval:dev faxfhir-eval run --split {{split}} --mode record {{args}}

# Full held-out run for a release (live providers, costs money, never used for tuning)
eval-full *args: eval-image
    docker run --rm --env-file infra/.env -e FAXFHIR_LLM_PROVIDER=openai -e FAXFHIR_OCR_PROVIDER=local -v "{{justfile_directory()}}/data:/app/data" -v "{{justfile_directory()}}/evals:/app/evals" faxfhir/eval:dev faxfhir-eval run --split held_out --release --mode live --out evals/reports/out/held_out {{args}}

# Generate referral cases and ground truth from Synthea (host, needs Java)
data-gen:
    uv run faxfhir-eval generate

# Build the generator image (WeasyPrint with Pango and fonts)
generator-image:
    docker build -f infra/docker/generator.Dockerfile -t faxfhir/generator:dev .

# Render the 340-document dataset, ground truth, owner kits and manifest in the generator image
data-build *args: generator-image
    docker run --rm -v "{{justfile_directory()}}/data:/work/data" faxfhir/generator:dev dataset {{args}}

# Download the CMS ICD-10-CM order file (public domain) into data/reference/; set FAXFHIR_ICD10_ORDER_FILE to the printed path
icd10-download year="2027":
    uv run python infra/scripts/fetch_icd10.py {{year}}

# Register an owner scan or photo for a pending document (task 1.11): just data-attach doc-42-handwritten-0030 scan.pdf
data-attach document_id file:
    uv run faxfhir-eval attach {{document_id}} {{file}}

# ---------------------------------------------------------------- cleanup

# Remove caches and build output (keeps .venv, node_modules and docker volumes)
clean:
    uv run python infra/scripts/clean.py

# DESTRUCTIVE: stop the stack and delete all docker volumes (app DB, S3, Medplum)
nuke:
    {{compose}} down -v
