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
    {{compose}} up -d --wait worker api web mcp

# Scripted demo walkthrough (PLAN 6.6): screenshots and a silent video of the demo path.
# Needs the stack running and demo staff; FAXFHIR_DEMO_PASSWORD in your shell. Optional document id.
demo-walkthrough *args:
    pnpm --filter @faxfhir/demo walkthrough {{args}}

# Demo staff (coordinator and supervisor) with roles; password from FAXFHIR_DEMO_PASSWORD in your shell
demo-staff:
    {{compose}} exec -e FAXFHIR_DEMO_PASSWORD -e MEDPLUM_ADMIN_PASSWORD api faxfhir-demo staff

# Make MEDPLUM_ADMIN_PASSWORD (in your shell) the Medplum super admin password, from the default
demo-secure-admin:
    {{compose}} exec -e MEDPLUM_ADMIN_PASSWORD api faxfhir-demo secure-admin

# ---------------------------------------------------------------- public demo (Linux VM, docs/DEPLOY.md)

demo_compose := "docker compose -f infra/docker-compose.yml -f infra/docker-compose.demo.yml --env-file infra/.env"

# First start or update of the public demo (idempotent). Caddy, the only public port,
# starts last: after the Medplum admin password is replaced, the project and sign-in
# clients exist, and Medplum runs again with self-registration off.
[unix]
demo-init:
    {{demo_compose}} build
    MEDPLUM_REGISTER_ENABLED=true {{demo_compose}} up -d --wait --scale caddy=0
    {{demo_compose}} run --rm --no-deps demo-admin faxfhir-demo secure-admin
    {{demo_compose}} run --rm --no-deps demo-admin faxfhir-medplum-bootstrap --base-url http://medplum-server:8103/ --output /infra/.env.medplum
    {{demo_compose}} up -d --wait --force-recreate medplum-server medplum-app api worker web
    {{demo_compose}} run --rm --no-deps demo-admin faxfhir-demo staff
    {{demo_compose}} up -d --wait caddy
    {{demo_compose}} ps

# Send every synthetic PDF or TIFF in data/demo/ through the signed fax webhook
[unix]
demo-seed:
    {{demo_compose}} run --rm --no-deps demo-admin sh -c 'find /seed -maxdepth 1 -type f \( -name "*.pdf" -o -name "*.tif" -o -name "*.tiff" \) -exec faxfhir-fax-sim --url http://api:8000 {} +'

# Status of the public demo
[unix]
demo-ps:
    {{demo_compose}} ps

# Stop the public demo (volumes and certificates are kept)
[unix]
demo-down:
    {{demo_compose}} down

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

# Backup and restore drill with several workers, in throwaway containers (RUNBOOK section 7; needs `just data-build`)
drill *args:
    docker build -q -f infra/docker/python-app.Dockerfile --build-arg PACKAGE=faxfhir-worker --build-arg "SYSTEM_PACKAGES=tesseract-ocr tesseract-ocr-eng" -t faxfhir/worker:drill .
    uv run python infra/scripts/drill.py --image faxfhir/worker:drill {{args}}

# Accessibility check: axe on every screen, light and dark (needs Chrome and `pnpm --filter @faxfhir/web build`)
a11y:
    pnpm --filter @faxfhir/web a11y

# HAPI FHIR, the second write target (ADR 0020): start it and wait until it answers
hapi-up:
    {{compose}} --profile hapi up -d hapi
    uv run python infra/scripts/wait_for.py http://127.0.0.1:8090/fhir/metadata 300

# Stop HAPI FHIR (in-memory: its data is gone on the next start)
hapi-down:
    {{compose}} --profile hapi stop hapi

# Contract tests against the local HAPI FHIR (replays, racing writes, matching, outreach)
test-hapi $FAXFHIR_HAPI_BASE_URL="http://127.0.0.1:8090/fhir/":
    uv run pytest -m integration packages/platform/tests/test_fhir_hapi_live.py -q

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

# The key is passed to docker by name only (-e OPENAI_API_KEY), read from an untracked env file.
live_env := if path_exists(".env") == "true" { ".env" } else { "infra/.env" }
eval_docker := "docker run --rm -e OPENAI_API_KEY -e FAXFHIR_OPENAI_MODEL -e FAXFHIR_OPENAI_REASONING_EFFORT -e FAXFHIR_OPENAI_IMAGE_DETAIL -e FAXFHIR_SECOND_READ -e FAXFHIR_OCR_PROVIDER=local"
eval_mounts := "-v \"" + justfile_directory() + "/data:/app/data\" -v \"" + justfile_directory() + "/evals:/app/evals\""

# Record a split with live OCR and model (costs money, stops at --max-cost USD; default 1)
eval-record split="smoke" *args: eval-image
    uv run --env-file {{live_env}} {{eval_docker}} -e FAXFHIR_LLM_PROVIDER=openai {{eval_mounts}} faxfhir/eval:dev faxfhir-eval run --split {{split}} --mode record --workers 4 {{args}}

# Full held-out run for a release (live providers, costs money, never used for tuning)
eval-full *args: eval-image
    uv run --env-file {{live_env}} {{eval_docker}} -e FAXFHIR_LLM_PROVIDER=openai {{eval_mounts}} faxfhir/eval:dev faxfhir-eval run --split held_out --release --mode live --workers 4 --out evals/reports/out/held_out {{args}}

# The offline rules baseline on a split: no key, no cost
eval-baseline split="dev" *args: eval-image
    {{eval_docker}} -e FAXFHIR_LLM_PROVIDER=rules {{eval_mounts}} faxfhir/eval:dev faxfhir-eval run --split {{split}} --mode live --workers 4 {{args}}

# Headline and per-field deltas between two report folders
eval-compare run_a run_b:
    uv run faxfhir-eval compare {{run_a}} {{run_b}}

# Generate referral cases and ground truth from Synthea (host, needs Java)
data-gen:
    uv run faxfhir-eval generate

# Build the generator image (WeasyPrint with Pango and fonts)
generator-image:
    docker build -f infra/docker/generator.Dockerfile -t faxfhir/generator:dev .

# Render the 340-document dataset, ground truth and manifest in the generator image
data-build *args: generator-image
    docker run --rm -v "{{justfile_directory()}}/data:/work/data" faxfhir/generator:dev dataset {{args}}

# Download the CMS ICD-10-CM order file (public domain) into data/reference/; set FAXFHIR_ICD10_ORDER_FILE to the printed path
icd10-download year="2027":
    uv run python infra/scripts/fetch_icd10.py {{year}}

# ---------------------------------------------------------------- cleanup

# Remove caches and build output (keeps .venv, node_modules and docker volumes)
clean:
    uv run python infra/scripts/clean.py

# DESTRUCTIVE: stop the stack and delete all docker volumes (app DB, S3, Medplum)
nuke:
    {{compose}} down -v
