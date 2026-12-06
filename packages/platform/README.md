# faxfhir-platform

Shared infrastructure used by `apps/api` and `apps/worker`:

- `db/`: SQLAlchemy 2 models, engine and session helpers, Alembic migrations
- `audit.py`: append-only, hash-chained audit log (`record_event`, `verify_chain`)
- `queue.py`: Postgres job queue (`SKIP LOCKED` claim, leases, retries, dead letter)
- `documents.py`: document state transitions with optimistic locking and audit
- `storage.py`: S3-compatible object store adapter (SeaweedFS locally, S3 in AWS)
- `logging.py`: structured JSON logging with allow-list redaction

Pure domain logic (hashing rules, backoff, state machine) lives in `packages/core`.

Migrations: `uv run alembic -c packages/platform/alembic.ini upgrade head`
(reads `FAXFHIR_DATABASE_URL`).
